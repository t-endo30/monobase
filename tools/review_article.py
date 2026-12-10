#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""書き上がった記事をレビューし、問題があれば直してから公開する。

`tools/write_article.py` が本文を書いた **あと** に走らせる。
検査の基準は `docs/review-rules.md`（既存の禁止表現＋ダークパターン）。

  $ python3 tools/review_article.py --new              # 未公開の記事を全部
  $ python3 tools/review_article.py zojirushi-ck-ax08-kettle-review
  $ python3 tools/review_article.py --new --publish    # 直して公開まで
  $ python3 tools/review_article.py --new --check-only # 機械検査だけ（Claude を呼ばない）

やること
  ① 機械検査   禁止語・煽り表現・形の崩れを正規表現で拾う（tools/check_*.py と同じ基準）
  ② Claude     docs/review-rules.md と記事JSONを渡し、指摘と修正後の値を返させる
  ③ 適用       返ってきた値を articles.json に書き戻し、①をやり直す
  ④ 仕上げ     build.py と check_*.py を回す。--publish なら published を立てる

認証は write_article.py と同じ。Claude Code のログイン（サブスク）を使うので、
APIの従量課金は発生しない。--check-only なら `claude` コマンド自体が要らない。
"""
import json, io, os, re, sys, time, argparse, subprocess, hashlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from article_evidence import stamp_evidence
from site_dates import today_jst

# 本文の生成・修正に任せる項目。slug・published・販売先URLは触らせない。
from write_article import (GEN_FIELDS, NG_WORDS, MIN_CHARS, MAX_CHARS,
                           run_claude, parse_json, body_chars, load,
                           kind_of, KIND_FRAMES, PUBLISH_SCORE,
                           MIN_CHARS_UNBACKED,
                           FAKE_EXPERIENCE, FAKE_REVIEW_NUM, AMAZON_MISLEAD,
                           VAGUE_RIVAL, CARE_CLAIM, AI_PHRASE, AI_PHRASE_LIMIT,
                           NEGATION, save_article, delete_article, TRANSIENT)
from pick_products import model_codes             # 同一商品（型番）の判定

# ---------------------------------------------------------------- 機械検査
# 断定・保証の表現。tools/check_text.py と同じ基準。
NG_CONTEXT = [
    r"最安値(?:です|でした|保証|を保証|！|。)",
    r"業界最安", r"日本最[安大高]",
]

# ダークパターン。docs/review-rules.md の分類に対応させる。
# 「見つけたら必ず直す」ものだけを入れる。判断が要るものは Claude に回す。
DARK = [
    # 「在庫が少ない・急げ」と読者を追い立てるもの
    ("緊急性",     r"在庫僅少|残りわずか|売り切れ間近|お早めに|今すぐ買|買い逃"),
    ("緊急性",     r"今だけ|本日限り|期間限定|まもなく終了|間もなく終了|タイムセール中"),
    # 閲覧者数・売れ行きの演出
    ("社会的証明", r"\d+\s*人が(?:見て|検討して|購入して)いま|話題沸騰|爆売れ|バカ売れ"),
    # 読者を貶して買わせるもの
    ("恥の植え付け", r"知らないと損|まだ.{0,6}使っていないん|情弱|買わない理由がな"),
    # 参考価格からの割引に見せる表示（価格そのものを書かない方針とも重なる）
    ("誤解を招く価格表示", r"\d+\s*%\s*OFF|割引価格|最安値(?:です|保証|！)"),
    ("隠れたコスト", r"送料無料(?:です|！)"),
    ("偽造広告",   r"広告では(?:あり)?ません"),
]

# 本文が自分で「メーカー名・型番を特定できない」と認めている表現。
# discard の判定は校閲LLMに任せているが、見落としたときの保険として
# 機械的にも拾う（2026-09-16、bluetooth5-enc-bluetooth-ipx7-iphone-android
# で discard が出ないまま公開されたことがある。詳細は
# docs/review-rules.md 5-1「題名に型番もメーカー名も無い」）。
ADMIT_UNIDENTIFIABLE = re.compile(
    r"型番(?:が|は)?(?:確認|特定)できな"
    r"|型番不明"
    r"|型番(?:が|も)?(?:明示|記載)されな"
    r"|メーカー名(?:や|も)型番(?:が|も)?(?:確認|特定|明示)できな"
)

# 使ってよいHTMLタグ以外が混ざっていないか
OK_TAG = re.compile(r'</?(?:strong|em)>|<span class="mark-[ox]">|</span>')
ANY_TAG = re.compile(r"</?[a-zA-Z][^>]*>")

# {title, text} の形でなければならない項目
DICT_ITEMS = [("summary", None), ("not_for", "items"),
              ("highlights", "items"), ("next_problem", "items")]


def texts(v, path=""):
    """記事の中の文字列を、どこにあるかと一緒に取り出す。"""
    if isinstance(v, str):
        yield path, v
    elif isinstance(v, list):
        for i, x in enumerate(v):
            yield from texts(x, f"{path}[{i}]")
    elif isinstance(v, dict):
        for k, x in v.items():
            yield from texts(x, f"{path}.{k}" if path else k)


SKIP = ("review_stats", "article_type", "reviewed",
        "slug", "thumb", "amazon_url", "rakuten_url", "yahoo_url", "asin",
        "jan", "date", "updated", "category", "sub", "image_prompt", "facts")


def scan(a):
    """記事1本を機械検査する。返すのは指摘の一覧。"""
    hits = []
    for path, s in texts({k: v for k, v in a.items() if k not in SKIP}):
        plain = ANY_TAG.sub("", s)
        for w in NG_WORDS:
            if w in plain:
                hits.append(("禁止表現", path, f"「{w}」"))
        for pat in NG_CONTEXT:
            for m in re.finditer(pat, plain):
                hits.append(("断定・保証", path, f"「{m.group(0)}」"))
        for label, pat in DARK:
            for m in re.finditer(pat, plain):
                hits.append((f"ダークパターン／{label}", path, f"「{m.group(0)}」"))
        for t in ANY_TAG.finditer(s):
            if not OK_TAG.fullmatch(t.group(0)) and not t.group(0).startswith("<br"):
                hits.append(("使えないタグ", path, t.group(0)))

    # 形の崩れ。辞書なのに title も text も無いと、記事の側で
    # 空の行になったり、辞書の表記がそのまま出たりする。
    # （文字列だけの項目は昔からある書き方なので、そのままでよい）
    for key, sub in DICT_ITEMS:
        items = a.get(key) or []
        if sub:
            items = (items or {}).get(sub, []) if isinstance(items, dict) else []
        for i, x in enumerate(items):
            if isinstance(x, str):
                continue
            if not isinstance(x, dict) or not (x.get("title") or x.get("text")):
                hits.append(("形の崩れ", f"{key}[{i}]",
                             '文字列か {"title":…, "text":…} にする'))

    # 本文の無い節。build.py の公開前検査（validate_articles）と同じ条件で、
    # レビュー段階で止める。2026-12-10、レビューで fixed の sections が
    # paras を空にした記事が合格・published になり、build で止まって
    # push ごと失敗したため。
    for i, sec in enumerate(a.get("sections") or []):
        body = [p for p in (sec.get("paras") or [])
                if isinstance(p, str) and p.strip()]
        junk = [p for p in (sec.get("paras") or []) if not isinstance(p, str)]
        head = (sec.get("heading") or "").strip()
        if junk:
            hits.append(("形の崩れ", f"sections[{i}]「{head}」",
                         "paras に文字列でない値が入っています"))
        elif not body and not sec.get("aside") and not sec.get("point"):
            hits.append(("本文が空", f"sections[{i}]「{head or '(見出しなし)'}」",
                         "本文・補足・ポイントがすべて空です"))
        if not head and body:
            hits.append(("見出しなし", f"sections[{i}]",
                         "本文があるのに見出しがありません"))

    # ---- 2026-09-03 に統合した品質ルール --------------------------------
    # 打ち消し・疑問の文脈は拾わない（「実測したわけではありません」
    # 「購入前に実測してください」「治りますか？」は問題ない）。
    def find(pat, plain_text):
        for m in pat.finditer(plain_text):
            if NEGATION.match(plain_text[m.end():m.end() + 40]):
                continue
            yield m.group(0)

    ai_hits = 0
    for path, s_ in texts({k: v for k, v in a.items() if k not in SKIP}):
        pl = ANY_TAG.sub("", s_)
        for label, pat in (("実体験の捏造", FAKE_EXPERIENCE),
                           ("確認できない口コミ数値", FAKE_REVIEW_NUM),
                           ("Amazonとの関係の誤認", AMAZON_MISLEAD),
                           ("実在しない比較対象", VAGUE_RIVAL)):
            for w in find(pat, pl):
                hits.append((label, path, f"「{w}」"))
        if a.get("category") in ("beauty", "health"):
            for w in find(CARE_CLAIM, pl):
                hits.append(("効果の断定（薬機法）", path, f"「{w}」"))
        ai_hits += len(list(find(AI_PHRASE, pl)))

    if ai_hits > AI_PHRASE_LIMIT:
        hits.append(("AIらしい定型表現", "本文全体",
                     f"{ai_hits}回（上限 {AI_PHRASE_LIMIT}）"))

    # 記事タイプに合わない枠。セール記事にレビュー用の見出しを入れない等。
    kind = kind_of(a)
    allowed = {x.strip() for x in KIND_FRAMES[kind][1].replace("/", " ").split()}
    for key in ("rating", "highlights", "scenes", "voices", "good_for", "not_for"):
        v = a.get(key)
        has = bool(v.get("items")) if isinstance(v, dict) else bool(v)
        if has and key not in allowed and not (kind == "review" and key == "scenes"):
            hits.append(("記事タイプに合わない枠", key,
                         f"{kind} 記事では使わない枠"))

    # 評価の根拠。数字だけが独り歩きしないよう、内訳を必ず書かせる。
    rating = a.get("rating") or {}
    if rating.get("score"):
        bd = ANY_TAG.sub("", str(rating.get("breakdown") or ""))
        if len(bd) < 20:
            hits.append(("評価の根拠不足", "rating.breakdown",
                         f"内訳が {len(bd)}字。何を評価し何を減点したかを書く"))

    # 口コミの要約に星の数が付いていないか。
    for i, v in enumerate(a.get("voices") or []):
        if isinstance(v, dict) and v.get("stars"):
            hits.append(("口コミの星評価", f"voices[{i}]",
                         f"星 {v['stars']}。傾向の要約に評価点は付けない"))

    # 裏づけが無いのに rating / spec を出していないか。
    # 公式情報が無いこと自体は問題ではない。無いのに数字を出すのが問題。
    facts = a.get("facts") or []
    if isinstance(facts, str):
        facts = [facts]
    backed = bool(facts) or bool((a.get("official_url") or "").strip())
    if not backed:
        if rating.get("score"):
            hits.append(("裏づけのない rating", "rating",
                         "公式仕様も official_url も無い。キーごと省く"))
        if (a.get("spec") or {}).get("rows"):
            hits.append(("裏づけのない spec", "spec",
                         "公式仕様も official_url も無い。キーごと省く"))

    # まとめの情報源と最終確認日
    concl = a.get("conclusion")
    concl = "".join(concl) if isinstance(concl, list) else (concl or "")
    if concl and "最終確認日" not in ANY_TAG.sub("", concl):
        hits.append(("情報源の明示不足", "conclusion",
                     "最終確認日（YYYY年MM月DD日）が無い"))

    # 分量。tools/check_articles.py と同じ数え方にそろえる。
    n = body_chars({k: v for k, v in a.items() if k not in SKIP})
    # rating・spec を省いたぶん短くなるのは正しい。裏づけの無い記事は下限を下げる。
    floor = MIN_CHARS if backed else MIN_CHARS_UNBACKED
    if n < floor:
        hits.append(("分量", "本文", f"{n:,}字（下限 {floor:,}）"))
    if n > MAX_CHARS:
        hits.append(("分量", "本文", f"{n:,}字（上限 {MAX_CHARS:,}）"))

    # ---- 2026-12-10 構成改訂の機械チェック -------------------------------
    # 結論ボックス（verdict_title / summary）が空だと冒頭で判断できない。
    if not (a.get("verdict_title") or "").strip():
        hits.append(("結論ボックス不足", "verdict_title",
                     "一言結論が空です"))
    if not a.get("summary"):
        hits.append(("結論ボックス不足", "summary",
                     "3行でわかる結論が空です"))
    # FAQの二重表示。よくある質問は faq から自動で出るので、本文側に
    # FAQ見出しを重ねない（英語見出し含む）。
    for i, sec in enumerate(a.get("sections") or []):
        head = (sec.get("heading") or "").strip()
        if head in ("FAQ", "よくある質問") or "Frequently Asked" in head:
            hits.append(("FAQの二重表示", f"sections[{i}]「{head}」",
                         "よくある質問は faq から自動表示されます。"
                         "本文に見出しを重ねない"))
    for path, s in texts({k: a.get(k) for k in
                          ("sections", "conclusion", "voices_after")}):
        if "Frequently Asked Questions" in s:
            hits.append(("FAQの二重表示", path,
                         "英語のFAQ見出しが本文に入っています"))
    # 口コミの良い声・悪い声の分離と、見出しと中身の一致。
    voices = [v for v in (a.get("voices") or []) if isinstance(v, dict)]
    if len(voices) >= 2 and not any(v.get("negative") for v in voices):
        note = (a.get("voices_after") or "") + (a.get("voices_intro") or "")
        if "確認できなかった" not in note:
            hits.append(("口コミの偏り", "voices",
                         "良い声だけです。不満の声が確認できない場合は"
                         " voices_after にその旨を明記する（作らない）"))
    for i, v in enumerate(voices):
        head = v.get("heading") or ""
        if not v.get("negative") and any(
                w in head for w in ("気になる", "不満", "デメリット", "残念")):
            hits.append(("見出しと中身のずれ", f"voices[{i}]「{head}」",
                         "肯定的な声に否定的な見出しが付いています"))
        if v.get("negative") and any(
                w in head for w in ("評価する", "評価され", "満足", "好評")):
            hits.append(("見出しと中身のずれ", f"voices[{i}]「{head}」",
                         "気になる声に肯定的な見出しが付いています"))
    # タイトルに「デメリット」を入れたら、本文に独立セクションが要る。
    if "デメリット" in (a.get("title") or ""):
        heads = [(s.get("heading") or "") for s in a.get("sections") or []]
        if not any(any(w in h for w in ("デメリット", "注意点", "不満"))
                   for h in heads):
            hits.append(("デメリット節の不足", "sections",
                         "タイトルに「デメリット」があるのに、"
                         "デメリット・注意点を扱う見出しがありません"))

    # 同じ指摘は1回だけ
    return list(dict.fromkeys(hits))


# 採点の項目。docs/review-rules.md の「6. 採点と公開基準」と同じ並び。
SCORE_KEYS = [
    ("fact_accuracy", "事実の正確性"),
    ("source_reliability", "情報源の信頼性"),
    ("original_analysis", "独自分析"),
    ("editorial_quality", "編集品質"),
    ("template_avoidance", "テンプレート量産感の少なさ"),
    ("purchase_helpfulness", "購入判断への有用性"),
    ("legal_safety", "法令・表現上の安全性"),
    ("amazon_compliance", "Amazon関連ルールへの配慮"),
]


# ---------------------------------------------------------------- Claude
SYSTEM = ("あなたは日本語の商品記事の校閲者です。"
          "返事はJSONオブジェクトそのものだけにしてください。"
          "前置き・あとがき・説明・コードフェンスは一切付けません。"
          "最初の文字は { で、最後の文字は } です。")

OUT_SHAPE = '''{
  "findings": [{"where": "どの項目か", "rule": "違反したルール", "problem": "何が問題か"}],
  "fixed": { "直した項目だけを、記事JSONと同じキー・同じ形で入れる" },
  "removed": ["削除すべき項目のキー名。裏づけの無い spec や rating など。無ければ空配列"],
  "score": {"fact_accuracy": 0, "source_reliability": 0, "original_analysis": 0,
            "editorial_quality": 0, "template_avoidance": 0,
            "purchase_helpfulness": 0, "legal_safety": 0,
            "amazon_compliance": 0, "total": 0, "notes": "低い項目の理由を1〜2文"},
  "blockers": ["85点以上でも公開できない理由があれば書く。無ければ空配列"],
  "discard": "題名・本文のどこにもメーカー名・型番が無く、リンク先の製品を特定できないときだけ理由を書く。特定できるなら空文字",
  "category": "記事の内容と現在のカテゴリー指定が明らかに食い違うときだけ、正しいカテゴリーのキーを書く。合っていれば空文字"
}'''


# サイトのカテゴリー一覧。記事の内容と指定カテゴリーが食い違うとき、
# 校閲側で正しいキーに直せるようにする（pick_products は取得元ジャンルで
# 決め打ちするだけで、書き上がった記事とは突き合わせない）。
def _category_map():
    try:
        s = json.load(io.open(os.path.join(ROOT, "content", "site.json"),
                              encoding="utf-8"))
    except Exception:                                        # noqa: BLE001
        return {}
    out = {}
    for c in s.get("categories", []):
        key = c.get("key")
        if not key:
            continue
        subs = c.get("subs") or c.get("sub") or []
        sub_keys = [x.get("key") if isinstance(x, dict) else x for x in subs]
        out[key] = {"label": c.get("label", ""), "subs": [k for k in sub_keys if k]}
    return out


CATEGORY_MAP = _category_map()


def _compact_prompt_value(value):
    """レビュー本文から空の入れ物だけを除く（事実・0・Falseは保持）。"""
    if value is None:
        return None
    if isinstance(value, dict):
        compact = {k: _compact_prompt_value(v) for k, v in value.items()}
        return {k: v for k, v in compact.items()
                if v is not None and v != "" and v != [] and v != {}}
    if isinstance(value, list):
        compact = [_compact_prompt_value(v) for v in value]
        return [v for v in compact
                if v is not None and v != "" and v != [] and v != {}]
    return value


def build_prompt(a, rules, hits, arts=()):
    """レビュー用のプロンプト。記事の全文と、機械検査の結果を渡す。"""
    found = "\n".join(f"・[{k}] {p}：{d}" for k, p, d in hits) or "（機械検査での指摘はありません）"
    # 空欄のスキャフォールドだけを省き、記事本文・数値・真偽値はそのまま渡す。
    body = _compact_prompt_value({k: a[k] for k in GEN_FIELDS if k in a})
    evidence = {
        "official_url": a.get("official_url", ""),
        "facts": a.get("facts", []),
        # 個別商品記事の公開条件。本文GEN_FIELDSからは画像URLを除外して
        # いるため、GPTが「サムネイルなし」と誤判定しないよう根拠ブロック
        # に表示用URLとモール画像の有無を明示する。
        # 特集は個別商品画像ではなく、build.py がカテゴリー画像を使う。
        # GPTにもこの公開ルールを明示し、特集をサムネイル不足で誤って
        # 不合格にしない。
        "thumbnail_present": bool(a.get("thumb")) or a.get("category") == "feature",
        "thumbnail_url": a.get("thumb", ""),
        "thumbnail_policy": ("category_image" if a.get("category") == "feature"
                              else "product_image"),
        "shop_images": a.get("shop_images", {}),
        "product_urls": {k: a.get(k, "") for k in
                          ("amazon_url", "rakuten_url", "yahoo_url") if a.get(k)},
        "asin": a.get("asin", ""),
        "jan": a.get("jan", ""),
        "review_stats": a.get("review_stats", {}),
        "review_texts_present": bool(a.get("voices") or a.get("review_texts")),
        # レビュー本文の有無だけでなく、編集者が照合できる要約も根拠として渡す。
        # 本文JSONと分離した根拠ブロックに置き、本文側の混入情報と区別する。
        "review_evidence": a.get("voices") or a.get("review_texts") or [],
    }
    # 特集記事は、本文で扱う掲載元記事の根拠をレビュー側にも渡す。
    # 特集自身に単一商品の公式URLやレビュー本文がないことを理由に、
    # 掲載元の根拠まで見えないまま不合格にしないための補助情報。
    if a.get("category") == "feature":
        covered = set(a.get("feature_covers") or [])
        evidence["feature_sources"] = [{
            "slug": x.get("slug"),
            "title": x.get("title", ""),
            "official_url": x.get("official_url", ""),
            "facts": x.get("facts", []),
            "product_urls": {k: x.get(k, "") for k in
                             ("amazon_url", "rakuten_url", "yahoo_url") if x.get(k)},
            "thumbnail_url": x.get("thumb", ""),
            "shop_images": x.get("shop_images", {}),
            "asin": x.get("asin", ""),
            "jan": x.get("jan", ""),
            "review_texts": x.get("voices") or x.get("review_texts") or [],
        } for x in arts if x.get("slug") in covered]
    siblings = [x.get("title", "") for x in arts
                if x.get("slug") != a.get("slug") and x.get("published")
                and (x.get("category") or "") == (a.get("category") or "")]
    return "\n".join([
        "次の記事を、下のレビュー基準に照らして点検し、問題があれば直してください。",
        "",
        "================ レビュー基準 ================",
        rules,
        "",
        "================ 機械検査で先に見つかった問題 ================",
        found,
        "上の指摘はすべて直してください。ほかにも基準に反する箇所があれば、あわせて直します。",
        "Amazonの検索結果URLは商品同定用の個別商品URLとして扱わない。ただし、楽天またはYahoo!など別モールの個別商品URLで同一商品を照合できている場合、既存のAmazonアフィリエイト導線として検索URLを残してよい。検索URLだけを根拠に商品一致を主張したり、検索URLがあることだけを理由に公開ブロックしたりしない。",
        "",
        "================ カテゴリー ================",
        f"現在の指定：{a.get('category','')}",
        "選べるキー（記事内容と食い違うときだけ category に正しいキーを書く）：",
        "\n".join(f"・{k}（{v['label']}）"
                  for k, v in CATEGORY_MAP.items()),
        "※ヘアアイロン・ドライヤー・シェーバー・電動歯ブラシ・美顔器は beauty。"
        "クレンジング・美容液・シャンプー・パックなどのコスメも beauty。"
        "衣類スチーマー・アイロン（衣類用）は appliance。"
        "調理家電・鍋・食器は kitchen。",
        "",
        "================ 同じカテゴリーの公開済み記事の題名 ================",
        ("\n".join(f"・{t}" for t in siblings) if siblings
         else "（このカテゴリーにはまだ他の記事がありません）"),
        "2026-09-18、同じ商品（レコルトRSY-2）が別ショップのURL違いで"
        "6本の別記事として公開されていた事故があった。上の一覧はすべて"
        "公開済みで、この記事より先に世に出ている。この記事と同じ"
        "ブランド・同じ型番（表記ゆれや欄外の型番も含めて実質同一の製品）"
        "を扱っている題名が上の一覧に無いか必ず確認する。あれば、文章が"
        "違っていても discard に理由を書いてこの記事を破棄する（先に"
        "公開されている側を残す）。型番が無い商品名（「1億円座椅子」の"
        "ような通称のみの商品）でも、通称と特徴的な仕様（容量・段数・"
        "サイズ等）が一致するなら同一商品とみなす。",
        "",
        "================ 記事（JSON） ================",
        json.dumps(body, ensure_ascii=False, indent=1),
        "",
        "================ 根拠データ（本文とは別） ================",
        "以下だけを確認済みの根拠として扱う。ここに無い仕様・レビュー・体験を補わない。",
        json.dumps(evidence, ensure_ascii=False, indent=1),
        "",
        "================ 出力の決まり ================",
        "・JSONだけを返す。前置きも、コードフェンスも付けない。",
        "・次の形に従う。",
        OUT_SHAPE,
        "・fixed には**直した項目だけ**を入れる。直していない項目は入れない。",
        "・項目をまるごと削るべきときは、fixed に空の値を入れるのではなく "
        "removed にキー名を並べる（fixed で空にしても消えない）。"
        "裏づけの無い spec や rating を落とすときはこちらを使う。",
        "・項目の形（配列か辞書か、キー名）は元の記事と同じにする。",
        "・直すところが無ければ findings も fixed も空にする。",
        "・score は**直したあとの記事**に対する採点。甘く付けない。",
        f"・blockers には、総合 {PUBLISH_SCORE} 点以上でも公開できない理由"
        "（架空情報・架空レビュー・架空体験・未確認スペック・誤った商品情報・"
        "医療的効果の断定・Amazonとの関係を誤認させる表現・根拠のない評価・"
        "商品名を入れ替えれば他の記事にも使える文章）があれば書く。",
        "・category は、記事が扱う製品の分野が現在の指定と明らかに違うときだけ"
        "正しいキーに直す。合っているか、迷う程度なら空文字にする。",
        "・discard は、題名・本文のどこにもメーカー名も型番も出てこず、"
        "リンク先の製品を特定できないときだけ理由を書く。校閲では製品名を"
        "補えない（捏造になる）ため、その記事は下書きにも残さず破棄する。"
        "製品を特定できるなら、たとえ題名が弱くても空文字にする。"
        "本文が「型番不明」「メーカー名や型番が確認できない」と自分で"
        "書いているのに discard を空にしてはいけない（それ自体が特定"
        "できない証拠）。2026-09-16、Bluetoothイヤホンの記事で"
        "この判断を誤り、型番不明のまま公開してしまったことがある。",
        f"・本文の合計は {MIN_CHARS}〜{MAX_CHARS - 500} 文字の範囲を保つ。"
        f"ただし公式仕様が確認できず rating と spec を省いている記事は、"
        f"{MIN_CHARS_UNBACKED} 文字まで短くてよい。水増しで伸ばさない。",
        "・公式仕様（facts）も official_url も無いことは、それ自体では問題ではない。"
        "公式サイトを持たない商品もある。減点せず、rating と spec が"
        "キーごと省かれているかだけを確かめる。省かれていなければ、その2つを削る。",
        "・==この語== はこのサイトの記法で、テンプレートが蛍光ペンに変換する。"
        "装飾タグではないので消さない。1段落に1か所を超えているときだけ減らす。",
        "・HTMLは <strong> と <em> だけ。表の丸印は "
        '<span class="mark-o">◎</span> / <span class="mark-x">×</span> のみ可。',
        "・価格は書かない。変動するため。",
    ])


def apply_fixed(a, fixed, keep_updated=False, removed=None):
    """返ってきた修正を書き戻す。触らせない項目は弾く。

       fixed は上書きしかできない。「この項目はまるごと消すべき」という
       判断（裏づけの無い比較表など）は removed で受け取る。
       空の値を fixed に入れても消えないので、指摘だけが残ってしまう。"""
    changed = []
    for k in (removed or []):
        if k in GEN_FIELDS and k in a:
            a.pop(k)
            changed.append(f"{k}（削除）")
    for k, v in (fixed or {}).items():
        if k not in GEN_FIELDS:
            continue
        if v in (None, "", [], {}) or a.get(k) == v:
            continue
        a[k] = v
        changed.append(k)
    # 既存記事の手直しでは、更新日を動かさないことがある。
    # 日付が動くと sitemap と feed の並びが、中身の刷新とは別の理由で変わる。
    if changed and not keep_updated:
        a["updated"] = time.strftime("%Y-%m-%d")
    return changed


# レビューの呼び出しは、記事を書いた直後だと立て続けに空振りすることがある。
# 1回きりのやり直しでは足りないので、間隔を広げながら数回試す。
RETRIES = 4
BACKOFF = (20, 60, 150)


def content_rev(a):
    """本文の指紋。レビューを通したときの中身と同じかどうかを見るために使う。
       販売先URLや画像の差し替えでは変わらないよう、本文の項目だけを見る。"""
    body = {k: a[k] for k in GEN_FIELDS if k in a}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def already_reviewed(a):
    """この本文のまま、すでにレビューを通っているか。

       記事作成の流れでは、write_article.py が書いた直後にレビューを
       済ませ、そのあと「レビューして公開する」でもう一度 --new で
       同じ記事を見ていた。同じ本文を同じ基準で2回opusに掛けるだけで、
       1回の実行で使う量がおよそ1.5倍になり、その分レビューの途中で
       使用量の上限に当たって、書けた記事が下書きのまま残っていた。
       通ったときの指紋を残しておき、本文が変わっていなければ
       2回目の呼び出しを省く。機械検査は省かずに毎回やり直す。"""
    st = a.get("reviewed")
    if not isinstance(st, dict):
        return None
    return st if st.get("rev") == content_rev(a) else None


def looks_unidentifiable(a):
    """discard 判定の保険。校閲LLMが見落としても、本文自身が
       「メーカー名・型番を特定できない」と書いているなら機械的に拾う。
       ADMIT_UNIDENTIFIABLE 参照。"""
    parts = [str(a.get(k) or "") for k in
             ("title", "list_title", "description", "excerpt")]
    lead = a.get("lead")
    if isinstance(lead, list):
        parts.extend(str(x) for x in lead)
    elif isinstance(lead, str):
        parts.append(lead)
    for sect in ("summary",):
        for it in a.get(sect) or []:
            if isinstance(it, dict):
                parts.append(str(it.get("text") or ""))
    return bool(ADMIT_UNIDENTIFIABLE.search(" ".join(parts)))


def lacks_shop_photo(a):
    """discard 判定の保険その2。楽天・Yahoo!の商品ページURLがあるのに、
       検索APIでは商品コード・JANのどちらでも一意に特定できず、実物の
       商品写真が1枚も入らなかった記事。誤って別商品の写真を出す事故を
       避けるための保守的な設計（tools/fetch_shop_images.py）が理由なので、
       あとから待っても直らない。一覧に汎用アイコンのまま出すのは質が
       低いため、破棄する。

       Amazonしかリンクが無い記事は対象外（Amazonの商品画像はライセンス上
       ビルド時に焼き込めず、記事を開いたときにJSが取りに行く方式なので、
       shop_images が空なのが正常）。楽天・Yahoo!の両方にリンクがあり、
       片方だけ写真が入っている記事も対象外（そちらの写真を一覧に出せる
       ため、汎用アイコンにはならない）。

       2026-09-18、この理由で表示できない記事が3本、汎用アイコンのまま
       公開されているのに気づかず、手動で見つけて削除した。以後は
       公開前にここで止める。"""
    if a.get("thumb") or a.get("category") == "feature":
        return False
    imgs = a.get("shop_images") or {}
    return not any(str(imgs.get(shop) or "").strip().startswith("http")
                   for shop in ("rakuten", "yahoo"))


def has_publishable_thumbnail(a):
    """公開一覧に出せる実物画像があるかをレビュー段階でも判定する。

    build.pyだけで弾くと、記事JSONの published フラグだけが先にtrueになり、
    公開数と実際の公開ページがずれる。特集はカテゴリ画像を許可し、個別商品は
    取得元が確認済みの公式・楽天・Yahoo!画像だけを許可する。
    """
    if a.get("category") == "feature":
        return True
    official = str(a.get("official_product_image") or "").strip()
    if official.startswith("http"):
        return True
    images = a.get("shop_images") or {}
    verified = a.get("shop_images_verified") or {}
    return any(str(images.get(shop) or "").strip().startswith("http")
               and verified.get(shop) is not False
               for shop in ("rakuten", "yahoo"))


def duplicate_of(a, arts):
    """同じ型番をすでに扱っている公開済み記事があれば、そのslugを返す。
       discard 判定と同じ「保険」の考え方。校閲LLMに重複の判断を任せると
       見落とすことがあり、実際に2026-09-18、レコルトRSY-2が別ショップの
       URL違いをすり抜けて6本の別記事になっていた（候補選び・下書き作りの
       各段でも同種のチェックを入れたが、ここでも念のため機械的に見る）。
       型番だけでの一致は他分野との偶然の衝突を避けるため category も
       合わせて絞る（tools/maintain_articles.py の dup_keys と同じ考え方）。"""
    codes = model_codes(a.get("title", ""))
    if not codes:
        return ""
    cat = a.get("category") or ""
    for x in arts:
        if x.get("slug") == a.get("slug") or not x.get("published"):
            continue
        if (x.get("category") or "") != cat:
            continue
        if model_codes(x.get("title", "")) & codes:
            return x["slug"]
    return ""


# ---------------------------------------------------------------- 仕上げ
def run(cmd):
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    out = (p.stdout or "") + (p.stderr or "")
    return p.returncode, out.strip()


def finish(publish_slugs, do_push, discarded=None):
    """サイトを生成し、CIと同じ検査を通す。通ったら公開・push まで。"""
    discarded = discarded or []
    print("\nサイトを生成して検査します …")
    for cmd in (["python3", "build.py"],
                ["python3", "tools/check_articles.py"],
                ["python3", "tools/check_text.py"],
                ["python3", "tools/check_images.py"]):
        code, out = run(cmd)
        name = cmd[-1]
        if code != 0:
            print(f"  ✗ {name}\n{out}")
            return 1
        print(f"  ✓ {name}")

    if not do_push:
        return 0

    parts = []
    if publish_slugs:
        parts.append("公開 " + "、".join(publish_slugs))
    if discarded:
        parts.append("破棄 " + "、".join(discarded))
    msg = "記事をレビューして" + "／".join(parts) if parts else "記事をレビュー"
    # 入れるのは記事のデータと、そこから生成したページだけ。
    # git add -A だと、たまたま手元にある別の作業まで巻き込む。
    # category-*.html を入れるのは、記事を公開した拍子に build.py が
    # 新しいサブカテゴリーのページを作ることがあるため。git add -u は
    # 追跡済みのファイルしか拾わないので、これが無いと一覧やサイト
    # マップからリンクだけ張られて、ページ自体が配信されない
    # （実際 category-pet-dog.html がその状態で取り残された）。
    for cmd in (["git", "add", "content/articles.json", "articles",
                 "assets/img/auto", "assets/img/gen", "category-*.html"],
                ["git", "add", "-u"],
                ["git", "commit", "-m", msg]):
        code, out = run(cmd)
        if code != 0 and "nothing to commit" not in out:
            print(f"  ✗ {' '.join(cmd)}\n{out}")
            return 1

    # push は弾かれることがある。この実行の最中に、別の作業が main へ
    # 入っていると「remote contains work that you do not have」になる。
    # 実際にそれで、書き上げた3本が誰にも push されないまま消えた。
    # 取り込んでから出し直す。
    for attempt in (1, 2, 3):
        code, out = run(["git", "push"])
        if code == 0:
            print("  ✓ コミットして push しました")
            return 0
        print(f"  … push が弾かれました（{attempt}回目）。取り込んで出し直します")
        # 途中で止まった取り込みが残っていると、次の試行が必ず失敗する
        run(["git", "rebase", "--abort"])
        run(["git", "fetch", "-q", "origin", "main"])
        # 衝突するのは生成したHTMLだけなので、こちらの側を採る
        code, out = run(["git", "rebase", "-X", "theirs", "origin/main"])
        if code != 0:
            run(["git", "rebase", "--abort"])
            print(f"  ✗ git rebase\n{out}")
            return 1
    print("  ✗ git push（3回とも弾かれました）")
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("slugs", nargs="*", help="対象の記事slug")
    ap.add_argument("--new", action="store_true",
                    help="未公開（published:false）の記事をすべて対象にする")
    ap.add_argument("--all", action="store_true", help="公開中の記事も含めて全部")
    ap.add_argument("--model", default="sonnet", help="opus / sonnet")
    ap.add_argument("--rounds", type=int, default=2,
                    help="直してから見直す回数の上限")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--check-only", action="store_true",
                    help="機械検査だけ。Claude を呼ばず、書き換えもしない")
    ap.add_argument("--publish", action="store_true",
                    help="指摘が残らなければ published:true にする")
    ap.add_argument("--push", action="store_true",
                    help="コミットして push まで行う（--publish と併用）")
    ap.add_argument("--dry-run", action="store_true", help="書き込まない")
    ap.add_argument("--force", action="store_true",
                    help="レビュー済みの印を無視して、もう一度見直す")
    ap.add_argument("--keep-updated", action="store_true",
                    help="更新日（updated）を元のまま動かさない。既存記事の手直し用")
    args = ap.parse_args()

    arts = load("content/articles.json")
    rules = io.open(os.path.join(ROOT, "docs", "review-rules.md"),
                    encoding="utf-8").read()

    if args.all:
        targets = list(arts)
    elif args.new:
        # 人が意図して下げた記事は対象にしない。
        # unpublished_reason は「なぜ下げたか」を書いた印で、これが
        # 付いている記事を「まだ公開していない新しい記事」と見なすと、
        # 下げたそばから公開に戻してしまう。実際、出どころが確認
        # できないとして下げた3本が、記事作成の実行で再公開された。
        held = [a for a in arts
                if not a.get("published") and a.get("unpublished_reason")]
        for a in held:
            print(f"・{a.get('slug')}：下げた記事なので対象にしません"
                  f"（{a.get('unpublished_reason')}）")
        targets = [a for a in arts
                   if not a.get("published") and not a.get("unpublished_reason")]
    else:
        want = set(args.slugs)
        targets = [a for a in arts if a.get("slug") in want]
        for m in want - {a.get("slug") for a in targets}:
            print(f"::warning::{m} という記事がありません", file=sys.stderr)

    if not targets:
        print("対象の記事がありません。--new か --all、または slug を指定してください。")
        return 0

    print(f"{len(targets)} 本をレビューします\n")
    cost = 0.0
    ok, ng, discarded = [], [], []
    empty = 0        # 中身の無い失敗が続いた回数
    dead = False     # 呼び出しそのものが通らない状態

    for i, a in enumerate(targets, 1):
        slug = a.get("slug", "?")
        print(f"[{i}/{len(targets)}] {slug}")
        score, blockers = {}, []
        reviewed = False        # Claude のレビューが実際に走ったか
        hits = scan(a)
        for k, p, d in hits:
            print(f"    △ [{k}] {p}：{d}")

        if args.check_only:
            (ng if hits else ok).append(slug)
            if not hits:
                print("    ✓ 指摘なし")
            continue

        # 同じ本文ですでにレビューを通っていれば、呼び直さない。
        # 機械検査（hits）は上でやり直しているので、そこは省かない。
        done = None if args.force else already_reviewed(a)
        if done and not hits:
            reviewed = True
            score = done.get("score") or {}
            print(f"    ✓ レビュー済み（{done.get('at','')}）。"
                  "本文が変わっていないので呼び直しません")

        # レビュー済みなら見直しの回は0回（機械検査と公開判定だけ通す）
        for r in range(1, (0 if reviewed else args.rounds) + 1):
            # 中身のない失敗（出力0トークン）は通信やレートの問題。
            # ここで諦めると、その記事はレビューを受けないまま要確認として
            # 残るので、間を空けて数回やり直す。記事を書いた直後に続けて
            # 呼ぶと、この失敗がまとまって出ることがあった。
            res = None
            # 認証をすべて使い切ったあとは、残りの記事も同じように
            # 落ちる。1本あたり230秒の待ちを積み上げても通らないので、
            # 待たずに「レビューできていない」として次へ送る。
            if dead:
                print("    ✗ レビューを呼び出せない状態が続いています。"
                      "この実行では見送ります")
                break
            for attempt in range(1, RETRIES + 1):
                try:
                    out, c = run_claude(build_prompt(a, rules, hits, arts),
                                        args.model, args.timeout)
                    cost += c
                    res = parse_json(out)
                    empty = 0
                    break
                except RuntimeError as ex:
                    if attempt < RETRIES and TRANSIENT.search(str(ex)):
                        wait = BACKOFF[attempt - 1]
                        print(f"    … 一時的な失敗（{attempt}回目）。"
                              f"{wait}秒おいてやり直します")
                        time.sleep(wait)
                        continue
                    print(f"    ✗ レビューできませんでした：{ex}")
                    # 中身の無い失敗だけを数える。記事ごとの事情
                    # （JSONが読めない等）は、次の記事には関係しない。
                    if TRANSIENT.search(str(ex)):
                        empty += 1
                        if empty >= 2:
                            dead = True
                    else:
                        empty = 0
                    break
            if res is None:
                break

            # ここまで来た回だけ「レビューが走った」と数える。
            # 機械検査に引っかからない問題（架空の星評価、比較表の未確認値、
            # テンプレートの使い回し）は Claude 側でしか見つからないので、
            # 呼び出しが失敗した記事を合格にしてはいけない。
            reviewed = True

            for f in res.get("findings") or []:
                print(f"    ● {f.get('where','')}：{f.get('problem','')}"
                      f"（{f.get('rule','')}）")
            score, blockers = res.get("score") or {}, res.get("blockers") or []

            discard = (res.get("discard") or "").strip()
            if not discard and looks_unidentifiable(a):
                discard = ("本文が自分で「メーカー名・型番を特定できない」と"
                           "認めている（機械検査。校閲の discard 判定への保険）")
            if not discard and lacks_shop_photo(a):
                discard = ("楽天・Yahoo!のURLはあるが、商品写真を一意に"
                           "特定できず取得できていない（機械検査。誤って"
                           "別商品の写真を出す事故を避けるため、あとから"
                           "待っても直らない）")
            if not discard:
                dup = duplicate_of(a, arts)
                if dup:
                    discard = (f"同じ型番を扱っている公開済み記事（{dup}）が"
                               "すでにあるため、重複記事として破棄（機械検査）")
            if discard:
                print(f"    ✗ 破棄：{discard}")
                if not args.dry_run:
                    discarded.append(slug)
                break

            newcat = (res.get("category") or "").strip()
            if (newcat and newcat in CATEGORY_MAP
                    and newcat != a.get("category")):
                print(f"    ✎ カテゴリー：{a.get('category')} → {newcat}")
                a["category"] = newcat
                if a.get("sub") and a["sub"] not in CATEGORY_MAP[newcat]["subs"]:
                    a["sub"] = ""

            if args.dry_run:
                break

            changed = apply_fixed(a, res.get("fixed"), args.keep_updated,
                                  res.get("removed"))
            if not changed:
                print("    ✓ 直すところはありませんでした" if r == 1
                      else "    ✓ これ以上の修正はありません")
                break
            print(f"    ✎ 直した項目：{'、'.join(changed)}")

            hits = scan(a)
            if not hits:
                break
            if r == args.rounds:
                print("    △ 指摘が残ったまま上限に達しました")

        if slug not in discarded and looks_unidentifiable(a):
            discard = ("本文が自分で「メーカー名・型番を特定できない」と"
                       "認めている（機械検査。既存のレビュー結果を再利用した"
                       "ときも含めて毎回かける保険）")
            print(f"    ✗ 破棄：{discard}")
            if not args.dry_run:
                discarded.append(slug)

        if slug not in discarded and lacks_shop_photo(a):
            discard = ("楽天・Yahoo!のURLはあるが、商品写真を一意に"
                       "特定できず取得できていない（機械検査。既存の"
                       "レビュー結果を再利用したときも含めて毎回かける保険）")
            print(f"    ✗ 破棄：{discard}")
            if not args.dry_run:
                discarded.append(slug)

        if slug not in discarded:
            dup = duplicate_of(a, arts)
            if dup:
                discard = (f"同じ型番を扱っている公開済み記事（{dup}）が"
                           "すでにあるため、重複記事として破棄（機械検査。"
                           "既存のレビュー結果を再利用したときも含めて"
                           "毎回かける保険）")
                print(f"    ✗ 破棄：{discard}")
                if not args.dry_run:
                    discarded.append(slug)

        if slug in discarded:
            continue

        hits = scan(a)
        # 機械検査が通っても、採点と公開不可の理由が残っていれば公開しない。
        total = score.get("total") if isinstance(score, dict) else None
        if isinstance(total, (int, float)):
            low = [f"{k} {score[k]}" for k, _ in SCORE_KEYS
                   if isinstance(score.get(k), (int, float))
                   and score[k] < PUBLISH_SCORE]
            print(f"    ◇ 採点 総合 {total}"
                  + ("（低い項目：" + "、".join(low) + "）" if low else ""))
            if score.get("notes"):
                print(f"      {score['notes']}")
        for b in blockers:
            print(f"    ✗ 公開できない理由：{b}")

        if args.publish:
            evidence_blockers = stamp_evidence(a)
            blockers.extend(evidence_blockers)
            for b in evidence_blockers:
                print(f"    ✗ 証拠ゲート：{b}")

        under = isinstance(total, (int, float)) and total < PUBLISH_SCORE
        # レビューが走らなかった記事は「指摘なし」ではなく「未確認」。
        not_reviewed = not (args.check_only or args.dry_run) and not reviewed

        if hits or blockers or under or not_reviewed:
            ng.append(slug)
            for k, p, d in hits:
                print(f"    ✗ 残った指摘 [{k}] {p}：{d}")
            if under:
                print(f"    ✗ 総合 {total} 点。{PUBLISH_SCORE} 点未満は公開しません")
            if not_reviewed:
                print("    ✗ レビューが実行できていません。"
                      "機械検査だけでは判断できないので、やり直してください")
            if args.publish and not args.dry_run and not_reviewed is False:
                a["published"] = False
                a["unpublished_reason"] = "レビュー不合格：根拠・独自性・安全性の再確認が必要"
                print("    → published: false（レビュー不合格）")
        else:
            ok.append(slug)
            print("    ✓ 基準を満たしました")
            if not (args.check_only or args.dry_run):
                # 次の手順（--new での見直し）が同じ本文を
                # もう一度opusに掛けないよう、通った印を残す。
                a["reviewed"] = {"at": today_jst(),
                                 "rev": content_rev(a),
                                 "score": score if isinstance(score, dict) else {}}
            if args.publish and not args.dry_run:
                first_publication = not a.get("published")
                a["published"] = True
                if first_publication:
                    a["date"] = today_jst()
                    a["updated"] = a["date"]
                print("    → published: true")

    if not args.dry_run and not args.check_only:
        # 丸ごと書き戻すと、実行中に別の場所が入れた変更を消す。
        # write_article.py と同じく、対象の記事だけを差し替える。
        for a in targets:
            if a.get("slug") in discarded:
                continue
            save_article(a)
        for s in discarded:
            delete_article(s)
        print("\ncontent/articles.json を更新しました。")

    print(f"\n合格 {len(ok)} 本 / 要確認 {len(ng)} 本 / 破棄 {len(discarded)} 本"
          + (f" / 参考コスト ${cost:.2f}" if cost else ""))
    if ng:
        print("要確認：" + "、".join(ng))
    if discarded:
        print("破棄（製品を特定できず）：" + "、".join(discarded))

    code = 0
    if args.publish and (ok or discarded) and not args.dry_run:
        code = finish(ok, args.push, discarded)
    return 1 if (ng or code) else 0


if __name__ == "__main__":
    sys.exit(main())
