#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""記事作成プロンプトを Claude に渡して、下書きの本文を書かせる。

Anthropic の API キー（従量課金）ではなく、**Claude Code のログイン**を使う。
`claude` コマンドはサブスクの認証をそのまま持っているので、
このツールから呼べば、追加の課金なしで書かせられる。

管理画面（ブラウザ）からは同じことができない。ブラウザから使える認証は
APIキーだけで、サブスクの認証は取り出せないため。そのため本文を
Claude で書くときは、この手元のツールを使う。

  $ python3 tools/write_article.py --drafts          # 本文が空の下書きを全部
  $ python3 tools/write_article.py mx-master-3s-review
  $ python3 tools/write_article.py --drafts --model sonnet --dry-run

書き終えたら content/articles.json を更新し、build.py を回すところまでやる。
コミットはしない（内容を読んでから、いつもの手順で公開する）。
"""
import json, io, os, re, sys, time, argparse, subprocess, html
import urllib.request, urllib.error, urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 検査の基準は管理画面・CIと揃える。ここだけ緩いと、
# 書き上げてから公開できないと分かることになる。
NG_WORDS = ["絶対", "必ず", "確実に", "保証します", "間違いなく", "100%",
            "誰でも", "永久に", "完治", "業界No.1", "日本一"]
MIN_CHARS = 6000
# 公式仕様も official_url も無い記事は、rating と spec をキーごと省くぶん短くなる。
# それは正しい振る舞いなので、下限を下げて水増しを促さない。
MIN_CHARS_UNBACKED = 5000
MAX_CHARS = 12000   # FAQ・情報源明記・比較基準まで入れると1万字前後になる。余白を持たせる

# 生成に任せる項目。slug や published、販売先URLは触らせない。
GEN_FIELDS = ["lead", "verdict_title", "summary", "rating", "good_for",
              "highlights", "not_for", "scenes", "pros", "cons", "spec", "sections",
              "voices_intro", "voices", "voices_after", "personal_note",
              "next_problem", "faq", "conclusion_title", "conclusion",
              "description", "excerpt", "list_title", "title", "tags", "sub"]

SHAPE = '''{
  "lead": ["段落", "段落"],
  "verdict_title": "結論：…",
  "summary": [{"title":"見出し","text":"本文"}],
  "rating": {"score": 4.2, "breakdown": "評価の内訳を1文で"},
  "good_for": {"intro":"", "items":[{"title":"読者像・使い方","text":"なぜ合うか"}]},
  "highlights": {"intro":"", "items":[{"title":"","text":""}]},
  "not_for": {"intro":"", "items":[{"title":"","text":""}]},
  "scenes": [{"title":"場面","text":"説明"}],
  "pros": ["良い点"], "cons": ["注意点"],
  "spec": {"intro":"", "headers":["項目","本機","比較A","比較B"],
           "rows":[["行名","値","値","値"]], "read":"表の読み方"},
  "sections": [{"heading":"見出し","paras":["段落"],
                "point":"青いポイント枠に入れる1〜2文（任意）",
                "warn":"黄色い注意枠に入れる1〜2文（任意）",
                "aside":"補足","aside_label":"レビューを読み込んで見えたこと"}],
  "voices_intro": "",
  "voices": [{"heading":"","who":"","text":"","negative":false,
              "fix_title":"","fix":""}],
  "voices_after": "",
  "personal_note": "",
  "next_problem": {"intro":"", "items":[{"title":"","text":""}]},
  "faq": [{"q":"購入前に迷いやすい質問","a":"仕様と口コミから導いた回答（1〜3文）"}],
  "conclusion_title": "まとめ", "conclusion": ["段落"],
  "description": "メタディスクリプション（120字以内）",
  "excerpt": "カード用の抜粋（60字以内）",
  "list_title": "一覧用の短いタイトル（22字以内・メーカー名＋商品名を含める）",
  "title": "記事タイトル（メーカー名＋型番＋レビュー/口コミ/評判/デメリット等の検索語｜判断軸、全角30字前後・末尾に「 - モノベース」は付けない）",
  "tags": ["タグ"],
  "sub": "サブカテゴリーのkey（分からなければ空文字）",
  "data_gaps": ["確認できなかったこと。無ければ空配列"],
  "self_check": {"fact_accuracy": 0, "source_reliability": 0,
                 "original_analysis": 0, "editorial_quality": 0,
                 "template_avoidance": 0, "purchase_helpfulness": 0,
                 "legal_safety": 0, "amazon_compliance": 0,
                 "total": 0, "notes": "低い項目の理由を1〜2文"}
}'''


ARTICLES = "content/articles.json"


def load(path):
    return json.load(io.open(os.path.join(ROOT, path), encoding="utf-8"))


def save_article(a):
    """書き上げた1本だけを articles.json へ書き戻す。

       起動時に読んだ配列をそのまま書き戻すと、実行中に別の場所
       （管理画面・手作業・別のツール）が同じファイルへ入れた変更を
       消してしまう。実際、生成中に足した official_url と facts が
       生成の完了時に消えた。だから保存のたびに読み直し、
       対象の記事だけを差し替える。"""
    path = os.path.join(ROOT, ARTICLES)
    latest = json.load(io.open(path, encoding="utf-8"))
    slug = a.get("slug")
    for i, x in enumerate(latest):
        if x.get("slug") == slug:
            latest[i] = a
            break
    else:
        latest.append(a)
    with io.open(path, "w", encoding="utf-8") as f:
        json.dump(latest, f, ensure_ascii=False, indent=1)


REJECTED_PATH = "content/candidates.rejected.json"


def record_rejected(a):
    """製品を特定できず破棄した商品を record する。

       1回の実行の中で tools/make_drafts.py がこれを読み、同じ候補を
       下書きに選び直さないようにする（目標本数まで再試行するとき、
       さっき破棄したばかりの商品をまた選んでは意味が無い）。
       日をまたいだ除外はしない。実行のたびに checkout し直すCIでは
       ファイル自体が残らないので、勝手に消える。

       ここで見るタイトルは、この時点までに write_article.py が
       生成した記事タイトルへ書き換わっており、pick_products.py が
       付けた元の商品名とはもう一致しない。メーカー名・型番を特定
       できず破棄される商品はJANも無いことが多いため、jan/titleの
       一致だけでは make_drafts.py が同じ商品を弾けない（実際に
       2026-09-16、同じ2商品を3ラウンド選び直し続けて0本のまま
       終わった）。楽天・Yahoo!の商品URLは書き換わらないので、
       これも記録して照合に使う。"""
    jan = str(a.get("jan") or "").strip()
    title = str(a.get("title") or a.get("list_title") or "")
    urls = [a[k] for k in ("rakuten_url", "yahoo_url", "amazon_url") if a.get(k)]
    if not jan and not title and not urls:
        return
    path = os.path.join(ROOT, REJECTED_PATH)
    try:
        items = json.load(io.open(path, encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        items = []
    items.append({"jan": jan, "title": title, "urls": urls})
    with io.open(path, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False)


def delete_article(slug):
    """記事を articles.json から丸ごと消す。
       題名・本文のどこにもメーカー名・型番が無く、リンク先の製品を
       特定できない下書きは、直しようがない（製品名を補うと捏造になる）。
       要確認として残すと毎回レビューに掛かるだけなので、破棄する。
       save_article と同じく、保存のたびに読み直してから消す。"""
    path = os.path.join(ROOT, ARTICLES)
    latest = json.load(io.open(path, encoding="utf-8"))
    removed = next((x for x in latest if x.get("slug") == slug), None)
    kept = [x for x in latest if x.get("slug") != slug]
    if len(kept) == len(latest):
        return False
    if removed is not None:
        record_rejected(removed)
    with io.open(path, "w", encoding="utf-8") as f:
        json.dump(kept, f, ensure_ascii=False, indent=1)
    return True


# 記事タイプごとに「使ってよい枠」。docs/article-prompt.md の【1.】と同じ内容を、
# その記事ぶんだけ抜き出して渡す。全部の型を毎回読ませるより取り違えが減る。
KIND_FRAMES = {
    "review": ("単一商品レビュー",
               "summary / rating / good_for / not_for / highlights / pros / cons / "
               "spec / sections / voices / faq / conclusion",
               "scenes は「想定される利用場面」として書ける場合だけ。書けないなら出さない。"),
    "roundup": ("商品比較・ランキング特集",
                "summary / good_for / not_for / spec / sections / faq / conclusion",
                "highlights・scenes は使わない（単一商品レビュー用の枠のため）。"),
    "guide": ("商品の選び方・商品解説",
              "summary / good_for / not_for / spec / sections / faq / conclusion",
              "rating・highlights・scenes・voices は使わない。"),
    "sale": ("セール情報",
             "summary / sections / faq / conclusion",
             "rating・highlights・scenes・good_for・not_for・voices・pros/cons は使わない。"
             "中身は「開催時期／セールの特徴／狙い目のカテゴリー／値下げされやすい商品の傾向／"
             "買うタイミング／注意点／価格を見るときの見方」にする。"
             "商品レビュー用の見出しを持ち込まない。"),
    "howto": ("ハウツー",
              "summary / sections / faq / conclusion",
              "rating・highlights・scenes・voices は使わない。"),
}

# 美容・ヘルスケアは表現の risk が別格なので、そのカテゴリーのときだけ追加で渡す。
CARE_NOTE = {
    "beauty": (
        "・この記事は美容・コスメです。効果の断定を書かない"
        "（シミを改善する／ニキビを治す／肌を再生する／肌の内部まで浸透する／"
        "毛穴が消える／シワが改善する／老化を防ぐ／メイク崩れを防ぐ）。"
        "使用感・テクスチャ・香り・保湿感・べたつき・成分表示・使用方法を中心にする。"
        "メーカーの説明は「メーカーは〇〇を特徴として説明しています」と出どころを明示する。"),
    "health": (
        "・この記事はヘルスケアです。「病気を診断できる」「治療できる」「予防できる」"
        "と書かない。測定値は「健康管理の参考値」として扱い、"
        "医療行為・診断と誤認される書き方をしない。"),
}


def kind_of(a):
    """記事の種類。build.py の kind_of と同じ判定にそろえる。

       `article_type` は、記事の実態が `kind` では表せないときの上書き。
       管理画面の種類の選択肢は レビュー／特集／選び方 の3つで、
       セール記事・ハウツーを選べない。そこに sale と書いても、
       次に管理画面で保存した時点で消える。
       一方 `article_type` は管理画面が触らないので残る。
       build.py はこのキーを見ないので、記事の見た目（種類バッジ）は
       `kind` のまま変わらない。変えるのは本文の作り方だけ。"""
    k = a.get("article_type") or a.get("kind")
    if k in KIND_FRAMES:
        return k
    return "roundup" if a.get("category") == "feature" else "review"


def kind_block(a):
    kind = kind_of(a)
    label, frames, note = KIND_FRAMES[kind]
    out = ["\n【この記事の種類】" + f"{kind}（{label}）",
           "・使ってよい枠：" + frames,
           "・" + note,
           "・ここに挙がっていないキーは出力しない。空で出すと空の見出しができる。",
           "・挙がっている枠でも、書くことが無ければ出さない。枠を埋めるために"
           "内容を作らない（テンプレートの量産になる）。"]
    care = CARE_NOTE.get(a.get("category"))
    if care:
        out.append(care)
    return "\n".join(out)


def feature_covers_block(a):
    """まとめ記事（roundup）が束ねている個別レビューの要点を渡す。

       tools/feature_plan.py が feature_covers（対象記事のslug配列）を
       付けて下書きを作る。ここで元記事の結論・向いている人・向いて
       いない人を渡さないと、生成AIが中身を知らないまま一般論で
       比較表を書いてしまう（実際そうなりかけた）。"""
    covers = a.get("feature_covers") or []
    if not covers:
        return ""
    try:
        all_arts = load(ARTICLES)
    except (OSError, ValueError):
        return ""
    by_slug = {x.get("slug"): x for x in all_arts}
    out = ["\n【比較する個別レビューの要点（このサイト内の既存記事）】",
           "・この記事は、下の各商品についてすでに書いた個別レビューをもとに、"
           "比較・使い分けとしてまとめる特集記事です。",
           "・下の情報だけを根拠にする。ここに無い数値・仕様を作らない。",
           "・spec の各行は、この商品一覧の順に対応させる。"]
    for slug in covers:
        src = by_slug.get(slug)
        if not src:
            continue
        title = src.get("list_title") or src.get("title") or slug
        verdict = (src.get("verdict_title") or "").replace("結論：", "")
        good_for = [x.get("title") for x in (src.get("good_for") or {}).get("items", [])
                    if x.get("title")]
        not_for = [x.get("title") for x in (src.get("not_for") or {}).get("items", [])
                   if x.get("title")]
        lines = [f"・{title}（{slug}.html）", f"  結論：{verdict or '不明'}"]
        if good_for:
            lines.append("  向いている人：" + "／".join(good_for[:2]))
        if not_for:
            lines.append("  向いていない人：" + "／".join(not_for[:2]))
        out.extend(lines)
    return "\n".join(out)


def build_prompt(a, site, prompt_md, fetch_official=True):
    cat = next((c for c in site.get("categories", [])
                if c.get("key") == a.get("category")), {})
    subs = "、".join(f'{x["key"]}（{x["label"]}）'
                    for x in cat.get("sub", [])) or "なし"
    shops = []
    if a.get("asin") or a.get("amazon_url"):
        shops.append("Amazon")
    if a.get("rakuten_url"):
        shops.append("楽天市場")
    if a.get("yahoo_url"):
        shops.append("Yahoo!ショッピング")

    return "\n".join([
        prompt_md,
        "",
        "---------------- ここから今回の商品 ----------------",
        f'商品名：{a.get("title", "")}',
        f'カテゴリー：{cat.get("label") or a.get("category")}',
        f"選べるサブカテゴリーのkey：{subs}",
        f'JANコード：{a.get("jan") or "不明"}',
        f'買えるモール：{"、".join(shops) or "不明"}',
        kind_block(a),
        feature_covers_block(a),
        facts_block(a),
        reviews_block(a),
        review_evidence_block(a),
        official_block(a, do_fetch=fetch_official),
        "",
        "---------------- 出力の決まり ----------------",
        "・JSONだけを返す。前置きも、コードフェンスも付けない。",
        "・次の形に従う。項目を増やさない、減らさない。",
        SHAPE,
        f"・本文の合計は {MIN_CHARS}〜{MAX_CHARS - 500} 文字。"
        f"ただし公式仕様が確認できず rating と spec を省いた記事は、"
        f"{MIN_CHARS_UNBACKED} 文字まで短くてよい。"
        "書くことが十分にある商品では上限側（1万字前後）に寄せてよい。"
        "薄い内容を水増しして字数を稼がない。うち4割以上は"
        "表や箇条書きではなく地の文（段落）にする。",
        # build.py の indexable() は sections の paras の合計が1,300字未満の
        # レビューを noindex にする（AdSense「有用性の低いコンテンツ」対策）。
        # 全体の字数は足りていても、見出しの下の段落が1,000〜1,200字で
        # 落ちる記事が多かった（2026-10-01）。余裕を見て1,600字を求める。
        "・sections（見出しの下の段落 paras）だけで合計1,600字以上にする。"
        "要約・箇条書き・FAQ の字数はここに数えない。",
        "・HTMLは <strong> と <em> だけ。それ以外のタグは書かない。",
        "　ただしスペック表の丸印だけは "
        '<span class="mark-o">◎</span> / <span class="mark-x">×</span> を使ってよい。',
        "・「" + "」「".join(NG_WORDS) + "」は使わない。",
        "・「〜と考えられます」「〜と言えるでしょう」「〜が期待できます」"
        "「非常に魅力的です」「バランスの取れた商品です」のような"
        "AIらしい定型のヘッジ表現を連発しない。原則「事実 → 判断」の順で簡潔に書く。",
        "・実際に使った体験として書かない（「実際に使ってみると」「手にとってみると」"
        "「〇日間使用した」は禁止）。「メーカー仕様から見ると」「利用者の声では」"
        "「公開情報から判断すると」「モノベースでは〜と評価します」に置き換える。",
        "・実機を確認していないので、タイトルや本文で「実機レビュー」と書かない。"
        "「口コミ・評判」「仕様・口コミレビュー」「メーカー仕様と口コミから分析」と表記する。",
        "・耐久性・防水/防塵性・内部構造・冷却性能・バッテリー性能など、メーカーが"
        "明示していない事項を事実として断定しない。触れる場合は"
        "「公開情報から判断すると〜と考えられます」と、推測であることを明記する。",
        "・voices に stars（星の数）を入れない。voices は利用者の声の"
        "傾向の要約であって、特定の投稿の引用ではない。"
        "平均評価も個別の評価点も確認できていないので、星を付ける根拠が無い。"
        "who も「30代・会社員」のような属性までにとどめ、実在の投稿者に見せない。",
        "・口コミの件数や割合（「100件を分析した」など）を、確認できていないのに書かない。"
        "数字がなければ「利用者の声では」「一部の利用者の声では」とする。"
        "口コミは並べるだけでなく、評価が分かれる背景・理由まで説明する。",
        "・情報の優先順位は ①メーカー公式サイト・仕様表・マニュアル（一次情報）"
        "→ ②Amazon等の販売ページ（価格・在庫の確認）→ ③利用者の声"
        "→ ④メディア記事・比較ブログ・SNS。一次情報と第三者情報が食い違うときは"
        "一次情報を優先し、食い違い自体も本文に明記する。",
        "・「メーカー公表の事実」「購入者の評価」「モノベースの独自判断」を"
        "読者が区別できる書き方にする。",
        "・spec（比較表）と、その read には、何を基準に比較したのか"
        "（用途・価格帯・同クラスなど）を必ず書く。",
        "・conclusion の最後の段落に、使った主要な情報源"
        "（メーカー公式サイト・販売ページなど）と「最終確認日：YYYY年MM月DD日」を書く。"
        "「価格・在庫は変動するため最新情報はリンク先でご確認ください。」も入れる。",
        "・faq は3〜6問。購入前に実際に迷う点を、仕様と口コミから答える。"
        "各回答は1〜3文。答えられない質問は載せない。",
        "・最も重要な結論・キーフレーズは ==この語== と == で挟む"
        "（テンプレートが蛍光ペンに変換する）。1段落に1か所まで、"
        "記事全体で4〜10か所。0〜2か所しか無いと流し読みで要点を拾えない。",
        "・next_problem の項目にリンクURLを入れない。",
        "・価格は書かない。変動するため。",
        "・比較対象は実在する商品にする。「一般的な商品」「同クラス製品」"
        "「平均的なモデル」のような実在しない相手と比べない。"
        "実在の比較対象を挙げられないなら spec を出さない。"
        "比較表が無い記事は、それで完成。埋めるために架空の比較対象を作らない。",
        "・rating は、商品ジャンルに合う評価軸で採点し、何を評価し何を減点したかを"
        "breakdown に書く。公式仕様を確認できていない商品では rating を出さない"
        "（0.1刻みの数字だけが独り歩きするため）。"
        "rating が無い記事は、それで完成。無理に点数をひねり出さない。",
        "・pros / cons は商品固有の内容にする。「高性能」「使いやすい」「高い」"
        "のような、どの商品にも書ける言葉を書かない。"
        "「仕様・事実 → 読者への影響」まで書く。",
        "・good_for / not_for は、どんな人・用途・環境・予算・重視点かまで書く。"
        "おすすめしない側は理由も書く。",
        "・scenes は「実際の生活シーン」として書かない。架空の人物・体験談を作らない。"
        "「想定される利用場面」「この環境でメリットが出やすい」として書く。",
        "・口コミは、何が評価されているかだけでなく、"
        "なぜ評価が分かれるのかを仕様と結びつけて書く。"
        "口コミを取得できていないなら voices ごと出さない。",
        "・各記事に最低1つ、このサイトだから書ける分析を入れる"
        "（口コミと公式仕様の食い違い／評価が分かれる理由／"
        "スペックから分かる用途上の制約／購入前に見落としやすい点）。"
        "ただし独自性を作るために事実を作らない。",
        "・Amazon公式・Amazonの推薦や提携だと誤認させる書き方をしない。"
        "アソシエイトの開示文はサイト側が全ページに出しているので本文に重ねて書かない。",
        "・確認できないことは data_gaps に列挙する。本文で推測で埋めない。"
        "書けない枠はキーごと省く。",
        "・書き終えたら self_check を自分で採点する。甘く付けない。",
        "",
        "---------------- 記事の構成（標準）----------------",
        "・冒頭の結論ボックスだけで買う・買わないが決められるようにする。"
        "verdict_title は「結論：〇〇な人には買い。△△を求めるなら別を」の一文、"
        "summary は3項目で、向いている人・向いていない人・判断の決め手を"
        "1項目ずつ書く。",
        "・sections のうち1本はデメリット・注意点の独立セクションにする"
        "（見出しに「デメリット」か「注意点」を含める）。仕様上の制約と"
        "口コミの不満を厚く扱い、cons の焼き直しにしない。"
        "タイトルに「デメリット」を入れた記事では必須。",
        "・voices は良い声（negative: false）と気になる声（negative: true）を"
        "分ける。出典（楽天市場／Yahoo!ショッピング等）を voices_intro と"
        " who に明記する。heading は中身と一致させる"
        "（肯定的な声に「気になる点」系の見出しを付けない）。"
        "不満の声が確認できない場合は作らず、voices_after に"
        "「不満の声は確認できなかった」と明記する。",
        "・同カテゴリの既存記事や実在の競合がある場合は、根拠のある範囲で"
        "簡易比較を入れる（spec の比較列か sections の地の文）。"
        "比較材料がなければ無理に作らない。比較相手の商品名は正確に書き、"
        "内部リンクはサイト側が自動で張る。",
        "・conclusion は「買うべき人／やめた方がいい人」で締める。"
        "1段落目に買うべき人、2段落目にやめた方がいい人と導入後の変化、"
        "3段落目に情報源と最終確認日を書く。",
        "・faq の見出しを sections や conclusion に重ねない。"
        "「よくある質問」「Frequently Asked Questions」という見出しを"
        "本文に書かない（faq から自動で表示される）。",
        "",
        "---------------- タイトルの付け方（title）----------------",
        "・全角30字前後。検索結果で末尾が切れるため35字を超えない。",
        "・メーカー名（分かれば）＋商品名・型番を必ず含める。",
        "・個別商品記事は「メーカー名＋型番（商品名）＋検索語｜判断軸」の形にする。"
        "検索語は「レビュー／口コミ／評判／デメリット／メリット」から本文で実際に扱うものを"
        "1つ（多くて2つ）選び、商品名の直後に置く。良い点と不満点の両方を扱う記事では"
        "「レビュー」か「口コミ・評判」、不満点・注意点を厚く扱う記事では「デメリット」。"
        "「○○の確認点」のような検索されない言い回しをタイトルの主軸にしない。"
        "本文に無い内容の語は付けない（釣りタイトルにしない）。"
        "特集・選び方記事はカテゴリ名・用途名＋「選び方」「比較」等にする。",
        "・「〜は買う価値があるか」「〜で何が変わるか」のような"
        "問いかけ・あおり型にしない。何の記事か一目で分かる名詞句にする。",
        "・良い例：「MX Master 3s レビュー｜静音化と接続、合う人・合わない人」",
        "・良い例：「山善 AHX-FGD30 口コミ・評判｜電気代と静音性、注意点」",
        "・悪い例：「MX Master 3s の確認点｜静音化と接続方法」（「確認点」は検索されない）",
        "・悪い例：「ロジクール MX MASTER 3s は静音化で何が変わったか」",
        # build.py の link_product_names() は、題名の「｜」より前から
        # 「レビュー」「口コミ」等を除いた部分を本文で探してリンクにする。
        # 本文が「本製品」「このデスク」などの言い換えだけだと1つも付かない。
        "・タイトルの「｜」より前の商品名部分（「レビュー」「口コミ」などは除く）を、"
        "本文の地の文（lead・各節の段落・まとめ）で、表記を変えずに最低1回そのまま使う。"
        "空白の位置・英字の大文字小文字・記号までタイトルと同じにする。"
        "リード文の1段落目に入れるのがよい。"
        "例：タイトルが「山善 MRPE-1260 口コミ｜…」なら本文に「山善 MRPE-1260」と書く。",
        "・本文の商品名・型番には、Amazon→楽天→Yahoo!の順で利用できる販売先を選べるよう、商品名をそのまま使う。",
        "・特集記事は紹介する全商品を掲載元記事と対応づけ、各商品に実物画像付きリンクを表示できる情報を保持する。",
        "",
        # 長いプロンプトでは、途中の禁止事項ほど守られなくなる。
        # 実際、統合後の試し書きで「必ず」「絶対」「使ってみた」が混入した。
        # いちばん後ろにもう一度置いて、書き終える直前に読ませる。
        "---------------- 書き出す前に、もう一度確認する ----------------",
        "次の3つは、ほかのどの指示よりも優先して守る。",
        "1. 「" + "」「".join(NG_WORDS) + "」を、どの項目にも1回も書かない。"
        "　「必ず確認してください」も不可。「事前に確認してください」と書く。",
        "2. 実機を使ったと読める書き方をしない。"
        "「使ってみた」「使ってみると」「実際に感じた」「実測した（自分が測った意味で）」"
        "「装着してみた」「開封した」は書かない。"
        "　読者への助言としての「購入前に実測してください」は書いてよい。",
        "3. 実在しない比較対象（「一般的な製品」「同クラス製品」「平均的なモデル」）"
        "と比べない。実在の商品名を挙げられないなら、比較そのものを書かない。",
        "書き終えたら、この3点で出力を読み返してから返すこと。",
    ])


def facts_block(a):
    """メーカー公式で裏を取った仕様を渡す。
       ここを渡さないと、無い機能を「ある」と書いてしまう。
       実際、温度調節のない電気ケトルに温度調節の節が付いた。

       公式仕様が無いこと自体は異常ではない。公式サイトを持たない商品もあるし、
       管理画面から手で入れる運用も取らない。だから「書けない」ではなく
       「rating と spec を省いて書く」を正しい動きとして指示する。"""
    facts = a.get("facts") or []
    if isinstance(facts, str):
        facts = [facts]
    if not facts:
        return ("\n【仕様について】メーカー公式で裏を取った仕様は渡されていません。"
                "これは異常ではなく、通常の状態です。次のとおりに書いてください。\n"
                "・rating を出さない（キーごと省く）\n"
                "・spec（比較表）を出さない（キーごと省く）\n"
                "・数値・機能の有無を断定しない\n"
                "・そのうえで、記事は書き上げる\n"
                "公式仕様が無くても書けることを書きます。利用者の声から読み取れる傾向と"
                "評価が分かれる理由、購入前に確認しておくべきこと、向く用途と向かない用途、"
                "販売ページで自分の目で確かめるべき項目（サイズ・付属品・保証・対応機種など）。"
                "読者には「仕様は販売ページで確認してください」と促します。\n"
                "公式仕様が無いことを self_check の減点理由にしないでください。"
                "確認できないものを省き、data_gaps に挙げ、書けることを書けていれば、"
                "source_reliability は下げなくて構いません。"
                "逆に、確認できていないのに rating や spec を出したら大きく減点します。")
    return ("\n【メーカー公式で確認済みの仕様】\n"
            + "\n".join(f"・{f}" for f in facts)
            + "\nここに無い機能を「ある」と書かないでください。"
            "スペック表もこの範囲で作ります。")


def reviews_block(a):
    """販売APIから取った価格・口コミの件数・平均評価を渡す。

       これがあるときだけ、記事は件数と平均を数字で書ける。
       無いときに数字を書かせないのは今までどおり。

       中身は tools/make_drafts.py（候補集めの時点の値）か
       tools/fetch_reviews.py（既存記事の拾い直し）が入れる。
       モールによって価格だけ・口コミだけのことがあるので、
       どの項目も「あれば出す」で組み立てる。"""
    st = a.get("review_stats") or {}
    lines = []
    has_price = False
    for shop, ja in (("rakuten", "楽天市場"), ("yahoo", "Yahoo!ショッピング")):
        v = st.get(shop)
        if not isinstance(v, dict):
            continue
        bits = []
        if v.get("price"):
            ship = "送料込" if v.get("postage_included") else "送料別"
            bits.append(f"価格 {int(v['price']):,}円（{ship}）")
            has_price = True
        if v.get("count") and v.get("count_scope") == "single_listing" and v.get("shops") == 1:
            bits.append(f"レビュー {int(v['count']):,}件、"
                        f"平均 {v.get('average', '?')}／5.0"
                        "（対象商品ページの表示件数）")
        if bits:
            lines.append(f"・{ja}：" + "、".join(bits))
    if not lines:
        return ("\n【価格・口コミの件数・平均評価】取得できていません。"
                "価格・件数・割合・平均の星を数字で書かないでください。"
                "「利用者の声では」「一部の利用者の声では」として、"
                "傾向の記述にとどめます。")
    note = ("\nこの数字は書いてよい（出どころを『楽天市場の利用者の声』"
            "のように明示する）。ここに無いモールの価格・件数・平均は書かない。"
            "これは販売情報であって、メーカー公式の仕様ではない。"
            "レビュー本文は取得していないので、特定の投稿を引用しない。")
    if has_price:
        # 価格は毎日変わる。記事は何か月も残るので、本文に金額を
        # 書き込むと必ず古くなる。金額そのものは商品カード（build.py が
        # 確認日つきで出す）に任せ、本文では価格帯の話にとどめる。
        note += ("\n価格は変動するため、本文に具体的な金額を書かない。"
                 "『1万円前後の価格帯』のような幅のある言い方にとどめる"
                 "（金額そのものは商品カードが確認日つきで出す）。")
    return ("\n【価格・口コミの件数・平均評価（販売APIで取得済み。"
            f"確認日 {st.get('checked', '不明')}）】\n"
            + "\n".join(lines) + note)


def review_evidence_block(a):
    """人手で確認した個別投稿と出典を生成モデルへ明示する。"""
    notes = a.get("source_notes") or []
    reviews = a.get("review_texts") or []
    lines = []
    for item in notes:
        if isinstance(item, dict):
            lines.append(f"・{item.get('title') or item.get('type', '出典')} {item.get('url', '')}（確認日 {item.get('checked_at', '不明')}）")
        elif isinstance(item, str):
            lines.append(f"・{item}")
    for item in reviews:
        if isinstance(item, dict):
            source = item.get('source') or item.get('url') or '出典不明'
            lines.append(f"・利用者の声（{source}）: {item.get('text', '')}")
    if not lines:
        return ""
    return ("\n【確認済みの出典・個別投稿】\n" + "\n".join(lines)
            + "\n個別投稿を全体の傾向・件数・平均評価として扱わない。"
              "情報が確認済みなら未取得と書かない。")


def fetch_html(url):
    """URLの生HTMLを取る。取れなければ空文字。"""
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) "
                           "Chrome/126.0 Safari/537.36")})
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read(2_000_000)
            enc = r.headers.get_content_charset() or "utf-8"
        # 一部の日本語サイトは sjis-win を返す。Python標準の別名に
        # 正規化して、公式ページ取得全体を落とさない。
        enc = {"sjis-win": "cp932", "shift-jis": "cp932"}.get(enc.lower(), enc)
        return raw.decode(enc, "replace")
    except (urllib.error.URLError, ValueError, LookupError, TimeoutError, OSError) as ex:
        print(f"（公式ページを取得できませんでした: {ex}）", end="", flush=True)
        return ""


def html_to_text(htmltext, limit=6000):
    """HTMLから本文テキストをざっくり抜く。
       自動取得なので、数値は「参考」。断定の根拠にはしない。"""
    if not htmltext:
        return ""
    htmltext = re.sub(r"(?is)<(script|style|noscript|svg|header|footer|nav)[^>]*>.*?</\1>",
                      " ", htmltext)
    text = re.sub(r"(?s)<[^>]+>", " ", htmltext)
    text = re.sub(r"&nbsp;|&#160;", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text).strip()
    return text[:limit]


def fetch_text(url, limit=6000):
    """互換用。fetch_html + html_to_text をまとめて呼ぶだけ。"""
    return html_to_text(fetch_html(url), limit)


_OGP_RE = re.compile(
    r'(?is)<meta\s+[^>]*property=["\']og:(title|image|description)["\']'
    r'[^>]*content=["\']([^"\']*)["\']')
_OGP_RE_REV = re.compile(
    r'(?is)<meta\s+[^>]*content=["\']([^"\']*)["\']'
    r'[^>]*property=["\']og:(title|image|description)["\']')


def extract_ogp(htmltext, base_url):
    """公式ページのHTMLから og:title / og:image を拾う。
       LINEやSlackのリンクプレビューと同じ仕組みで、サイト側が
       他サイトからの引用・共有を想定して公開している値。
       取れなければ空dict（呼び出し側はカードにせずテキストリンクへ戻す）。"""
    if not htmltext:
        return {}
    found = {}
    for m in _OGP_RE.finditer(htmltext):
        found.setdefault(m.group(1), html.unescape(m.group(2)).strip())
    for m in _OGP_RE_REV.finditer(htmltext):
        found.setdefault(m.group(2), html.unescape(m.group(1)).strip())
    out = {}
    title = found.get("title") or ""
    # リンク切れ・404ページのタイトルをカードにしない
    if title and not re.search(r"(?i)404|not\s*found|ページが見つかりません|エラーが発生", title):
        out["title"] = title[:120]
    img = found.get("image")
    if img:
        try:
            out["image"] = urllib.parse.urljoin(base_url, img)
        except ValueError:
            pass
    return out


def official_block(a, do_fetch=True):
    """メーカー公式ページのURLと、（任意で）自動取得した本文。
       ついでに og:title / og:image が拾えれば a に書き込む
       （build.py 側でOGPカードとして出す）。"""
    url = (a.get("official_url") or "").strip()
    if not re.match(r"https?://", url):
        return ""
    out = [f"\n【メーカー公式ページ】{url}",
           "・この製品の一次情報。仕様・スペック表は公式の公表値を優先する。",
           "・記事にはこのURLを本文へ書かない（サイト側が参照リンクとして表示する）。"]
    if do_fetch:
        htmltext = fetch_html(url)
        ogp = extract_ogp(htmltext, url)
        if ogp.get("title"):
            a["official_ogp_title"] = ogp["title"]
        if ogp.get("image"):
            a["official_ogp_image"] = ogp["image"]
        body = html_to_text(htmltext)
        if body:
            out.append("\n― 公式ページから自動抽出（参考。文字化け・古い情報を含むことがある。"
                       "数値はここだけを根拠に断定せず、facts と突き合わせる）―\n"
                       + body + "\n― 抽出ここまで ―")
    return "\n".join(out)


# 中身のない失敗の見分け方。出力が0トークンで、コストも0のもの。
# プロンプトの問題ではないので、同じ内容でやり直せば通ることが多い。
TRANSIENT = re.compile(
    r'"output_tokens"\s*:\s*0|"total_cost_usd"\s*:\s*0[,}]|'
    r'stop_sequence|rate.?limit|429|50[0-9] |timed out|'
    r'秒で応答がありませんでした', re.I)


SYSTEM = ("あなたは日本語の商品レビュー記事を書くライターです。"
          "返事はJSONオブジェクトそのものだけにしてください。"
          "前置き・あとがき・説明・コードフェンスは一切付けません。"
          "最初の文字は { で、最後の文字は } です。")


# 認証の予備。1本目が期限切れや上限に当たっても、記事の作成を止めない。
#   CLAUDE_CODE_OAUTH_TOKEN     … これまでどおりの1本目
#   CLAUDE_CODE_OAUTH_TOKEN_2〜5 … 予備
#   CLAUDE_CODE_OAUTH_TOKENS    … まとめて書く場合（改行かカンマ区切り）
# 認証が理由の失敗と、中身の無い失敗のときだけ次へ移る。
# 書き方が悪くて落ちているときに移っても、同じところで落ちるだけなので移らない。
AUTH_FAIL = re.compile(
    r"oauth|unauthor|authentication|invalid.{0,12}token|expired|"
    r"credit|quota|usage limit|weekly limit|session limit|40[13]", re.I)


def oauth_tokens():
    """使える認証を、書いてある順に並べて返す。重複は落とす。"""
    out, seen = [], set()
    for raw in [os.environ.get("CLAUDE_CODE_OAUTH_TOKENS", "")]:
        for t in re.split(r"[,\s]+", raw):
            if t and t not in seen:
                seen.add(t); out.append(t)
    names = ["CLAUDE_CODE_OAUTH_TOKEN"] + \
            [f"CLAUDE_CODE_OAUTH_TOKEN_{i}" for i in range(2, 6)]
    for n in names:
        t = os.environ.get(n, "").strip()
        if t and t not in seen:
            seen.add(t); out.append(t)
    return out


TOKENS = oauth_tokens()
TOKEN_AT = 0


def run_claude(prompt, model, timeout):
    """`claude -p` に渡して、返ってきたJSONを読む。
       認証を複数もらっているときは、駄目なものを飛ばして次を試す。"""
    global TOKEN_AT
    while True:
        try:
            return call_claude(prompt, model, timeout,
                               TOKENS[TOKEN_AT] if TOKENS else "")
        except RuntimeError as ex:
            nxt = TOKEN_AT + 1
            msg = str(ex)
            if nxt >= len(TOKENS) or not (AUTH_FAIL.search(msg)
                                          or TRANSIENT.search(msg)):
                raise
            TOKEN_AT = nxt
            print(f"認証を{nxt + 1}本目に切り替え … ", end="", flush=True)


def cli_error(p):
    """`claude` が異常終了したときの、人が読める理由。

       異常終了でも標準出力にはJSONの封筒が出ることがある。
       そのまま先頭400字を出すと usage・session_id だけが並び、
       肝心の理由（上限に達した／認証が切れた）が切り落とされる。
       実際それで、原因の分からない失敗が何日も続いた。
       封筒が読めるなら、理由に当たるキーだけを取り出す。"""
    out = (p.stdout or "").strip()
    err = (p.stderr or "").strip()
    try:
        env = json.loads(out)
    except (json.JSONDecodeError, TypeError):
        return (err or out)[:400] or f"claude が異常終了しました（終了コード {p.returncode}）"
    if not isinstance(env, dict):
        return (err or out)[:400]
    bits = []
    for k in ("result", "error", "subtype", "api_error_status",
              "stop_reason", "terminal_reason"):
        v = env.get(k)
        if v not in (None, "", "success"):
            bits.append(f"{k}={str(v)[:300]}")
    if err:
        bits.append("stderr=" + err[:200])
    return (f"終了コード {p.returncode}｜" + "｜".join(bits))[:900]


def call_claude(prompt, model, timeout, token=""):
    """1本の認証で1回だけ呼ぶ。
       プロンプトが長いので、引数ではなく標準入力から渡す。"""
    cmd = ["claude", "-p", "--output-format", "json", "--model", model,
           "--append-system-prompt", SYSTEM]
    env = os.environ.copy()
    if token:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = token
    try:
        p = subprocess.run(cmd, input=prompt, capture_output=True,
                           text=True, timeout=timeout, env=env)
    except FileNotFoundError:
        raise RuntimeError(
            "claude コマンドが見つかりません。Claude Code をインストールして、"
            "`claude` でログインしてください。")
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{timeout} 秒で応答がありませんでした")

    if p.returncode != 0:
        raise RuntimeError(cli_error(p))

    try:
        env = json.loads(p.stdout)
    except json.JSONDecodeError:
        raise RuntimeError("claude の応答を読み取れませんでした：" + p.stdout[:200])

    if env.get("is_error"):
        raise RuntimeError(str(env.get("result"))[:400])
    return env.get("result", ""), env.get("total_cost_usd") or 0


def parse_json(out):
    """前置きやコードフェンスが付くことがあるので取り除いてから読む。
       生成AIは末尾カンマ（ ,} や ,] ）を付けがちなので、それも落とす。"""
    out = re.sub(r"^\s*```(?:json)?\s*", "", out)
    out = re.sub(r"\s*```\s*$", "", out)
    i, k = out.find("{"), out.rfind("}")
    if i >= 0 and k > i:
        out = out[i:k + 1]
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        # 末尾カンマだけが原因のことが多い。文字列の外側の ,}/,] を除いて再挑戦。
        fixed = re.sub(r",(\s*[}\]])", r"\1", out)
        try:
            return json.loads(fixed)
        except json.JSONDecodeError:
            pass
    try:
        return json.loads(out)
    except json.JSONDecodeError as ex:
        # 何が返ってきたのか分からないままだと直せない。中身を残す。
        path = os.path.join(ROOT, "content", "_last_generation.txt")
        try:
            io.open(path, "w", encoding="utf-8").write(out)
        except OSError:
            path = "(保存できず)"
        head = out[:160].replace("\n", " ")
        raise RuntimeError(
            f"JSONとして読めませんでした（{len(out):,}字）: {ex}\n"
            f"    応答の先頭：{head}\n"
            f"    全文：{path}")


# build.py の indexable() と同じ基準。レビュー記事はこれを下回ると noindex に
# なり、AdSense の審査では「有用性の低いページ」に数えられる。
INDEX_MIN_REVIEWS = 15
INDEX_MIN_SECTION_CHARS = 1300


def section_chars(gen):
    """見出しの下の段落（sections[].paras）だけの字数。indexable() が見る量。"""
    return sum(body_chars(p) for s in (gen.get("sections") or [])
               for p in (s.get("paras") or []))


def review_count(a):
    """下書きに入っている口コミ件数の最大値。取れていなければ None。"""
    st = a.get("review_stats") or {}
    counts = [v.get("count") for v in st.values()
              if isinstance(v, dict)
              and v.get("count") is not None
              and v.get("count_scope") == "single_listing"
              and v.get("shops") == 1]
    return max(counts) if counts else None


def expand_note(gen, now):
    return ("\n\n---------------- 書き足し ----------------\n"
            f"前回の出力の sections（見出しの下の段落）は合計 {now} 字しかありません。"
            f"{INDEX_MIN_SECTION_CHARS} 字未満の記事は検索に出せないため、sections だけを"
            "書き直して合計1,600字以上にしてください。上の材料に書かれていることだけを"
            "根拠にし、新しい数字や事実を足さないこと。同じ内容の言い換えで水増ししないこと。"
            "返すのは {\"sections\": [...]} の形のJSONだけ。前回の sections は次のとおり：\n"
            + json.dumps(gen.get("sections") or [], ensure_ascii=False))


def body_chars(v):
    if isinstance(v, str):
        return len(re.sub(r"<[^>]+>", "", v))
    if isinstance(v, list):
        return sum(body_chars(x) for x in v)
    if isinstance(v, dict):
        return sum(body_chars(x) for x in v.values())
    return 0


# 実機を使ったと読める言い回し。読者への助言（「購入前に実測してください」）とは
# 区別したいので、書き手が自分で確かめたと読める形だけを集める。
FAKE_EXPERIENCE = re.compile(
    r"実際に使って(?:み|感じ|分かっ|わかっ)|使ってみ(?:た|ると|たら)|"
    r"(?:私|筆者|編集部)(?:が|は)[^。]{0,8}?(?:使っ|試し|触っ|装着し|測っ)|"
    r"使用して(?:分かっ|わかっ|感じ)|実際に感じ(?:た|られ)|"
    r"実測(?:した|して[みま]|の結果)|撮影して確認|装着してみ|"
    r"手に?とってみ|試してみたところ|開封(?:した|してみ)|実機レビュー")

# 確認できない口コミの件数・割合・平均星
FAKE_REVIEW_NUM = re.compile(
    r"\d+\s*件(?:の|を)?(?:レビュー|口コミ|評価)|"
    r"(?:レビュー|口コミ|評価)(?:を)?\s*\d+\s*件|"
    r"\d+\s*人(?:の|が)(?:購入者|レビュー|口コミ)|"
    r"(?:平均|口コミ|レビュー)(?:評価|星)[^。]{0,6}?\d\.\d|星\s*\d\.\d")

# Amazon との関係を誤認させる書き方
AMAZON_MISLEAD = re.compile(
    r"Amazon(?:の)?公式(?:サイト|ストア|見解|推奨)|Amazonが(?:推薦|認定|保証|おすすめ)|"
    r"Amazon(?:から)?(?:認定|推薦|公認)|Amazonと(?:の)?(?:提携|パートナー)")

# 実在しない比較対象
VAGUE_RIVAL = re.compile(
    r"一般的な(?:商品|製品|モデル|美容液|クリーム|タイプ|もの)|"
    r"同クラス(?:の)?(?:製品|商品)|平均的な(?:商品|製品|モデル)|"
    r"標準的な(?:商品|製品|モデル)|"
    # 比較表の見出しに出る「〜タイプ（一般）」「〜（一般的なもの）」
    r"[（(]一般(?:的)?[）)]|一般タイプ|他社(?:の)?一般")

# 薬機法のリスクになる断定（美容・ヘルスケア）
CARE_CLAIM = re.compile(
    r"シミが(?:消え|なくな)|シワが(?:消え|なくな|改善)|毛穴が(?:消え|なくな)|"
    r"ニキビが治|肌が再生|老化を防|アンチエイジング効果|"
    r"肌の(?:内側|奥|内部)(?:まで|から)(?:浸透|届|作用)|"
    r"病気を(?:治|予防|発見)|診断でき|美白|痩せ(?:る|られ|ます)")

# AI が量産する定型のヘッジ表現。1〜2回は自然な範囲なので回数で見る。
AI_PHRASE = re.compile(
    r"と言えるでしょう|と言えます|と考えられます|が期待できます|"
    r"最大の魅力(?:です|は)|総合的に判断すると|非常に(?:優れ|魅力的|便利)|"
    r"大きな(?:ポイント|メリット)です|バランスの取れた|ということが分かります")
AI_PHRASE_LIMIT = 6      # 1万字の記事での上限。これを超えたら書き直させる

# 打ち消し・仮定・疑問の文脈は拾わない
NEGATION = re.compile(
    r"[^。]{0,30}?(?:ませ[んぬ]|ないでください|わけでは|とは限|ような|"
    r"か[？?]|かどうか|ものではあり|と(?:は)?書き)|"
    # 出どころを明示した数値は断定ではない（「〜とメーカーが公表」など）
    r"[^。]{0,40}?(?:と(?:メーカーが)?公表|(?:という|の)?公表値|と(?:メーカーは)?説明|"
    r"と表示され)")


def _find(pat, text):
    """打ち消し文脈をのぞいた一致だけを返す。"""
    out = []
    for m in pat.finditer(text):
        if NEGATION.match(text[m.end():m.end() + 40]):
            continue
        out.append(m.group(0))
    return out


def audit(a):
    """管理画面と同じ検査。書き上げてから公開できないと分かるのを防ぐ。"""
    warns = []
    blob = json.dumps(a, ensure_ascii=False)
    # 読者が読む文だけを、タグを外して1本につなぐ
    body = {k: v for k, v in a.items() if k in GEN_FIELDS}
    text = re.sub(r"<[^>]+>", "", json.dumps(body, ensure_ascii=False))

    for label, pat in (("実体験の捏造", FAKE_EXPERIENCE),
                       ("確認できない口コミ数値", FAKE_REVIEW_NUM),
                       ("Amazonとの関係の誤認", AMAZON_MISLEAD),
                       ("実在しない比較対象", VAGUE_RIVAL)):
        for w in dict.fromkeys(_find(pat, text)):
            warns.append(f"{label}「{w}」")

    if a.get("category") in ("beauty", "health"):
        for w in dict.fromkeys(_find(CARE_CLAIM, text)):
            warns.append(f"効果の断定（薬機法）「{w}」")

    n_ai = len(_find(AI_PHRASE, text))
    if n_ai > AI_PHRASE_LIMIT:
        warns.append(f"AIらしい定型表現が {n_ai} 回（上限 {AI_PHRASE_LIMIT}）")

    # 蛍光ペン（==…==）が少なすぎないか。
    # 流し読みで要点を拾わせるための仕掛けなので、
    # 0〜2か所しか無いと記事が平坦になる。
    marks = len(re.findall(r"==[^=]+==", text))
    if marks < 4:
        warns.append(f"蛍光ペン（==…==）が {marks} か所"
                     "。記事全体で4〜10か所は入れる")
    elif marks > 10:
        # 全段落に付けると、強調しているつもりで何も強調できない。
        warns.append(f"蛍光ペン（==…==）が {marks} か所"
                     "。多すぎる。python3 tools/add_marks.py --trim で減らせる")

    # 口コミの要約に星の数が付いていないか。
    # voices は傾向の要約であって特定の投稿の引用ではないので、
    # 星を付けると、確認していない評価点を載せたことになる。
    for i, v in enumerate(a.get("voices") or []):
        if isinstance(v, dict) and v.get("stars"):
            warns.append(f"voices[{i}] に星の数（{v['stars']}）が付いている"
                         "。口コミの要約に評価点は付けない")

    # 裏づけが無いのに rating / spec を出していないか。
    # 公式情報が無いこと自体は問題ではない。無いのに数字を出すのが問題。
    facts = a.get("facts") or []
    if isinstance(facts, str):
        facts = [facts]
    backed = bool(facts) or bool((a.get("official_url") or "").strip())
    if not backed:
        if (a.get("rating") or {}).get("score"):
            warns.append("公式仕様の裏づけが無いのに rating がある"
                         "（キーごと省くのが正しい）")
        if (a.get("spec") or {}).get("rows"):
            warns.append("公式仕様の裏づけが無いのに spec がある"
                         "（キーごと省くのが正しい）")

    # 記事タイプに合わない枠を使っていないか
    kind = kind_of(a)
    allowed = {x.strip() for x in KIND_FRAMES[kind][1].replace("/", " ").split()}
    for key in ("rating", "highlights", "scenes", "voices", "good_for", "not_for"):
        v = a.get(key)
        has = bool(v.get("items")) if isinstance(v, dict) else bool(v)
        if has and key not in allowed and not (kind == "review" and key == "scenes"):
            warns.append(f"{kind} 記事に {key} が入っている（この型では使わない枠）")

    for w in NG_WORDS:
        if w in blob:
            warns.append(f"禁止表現「{w}」")
    for t in re.findall(r"</?[a-z]+[^>]*>", blob, re.I):
        if re.match(r"</?(strong|em)\b", t, re.I):
            continue
        if re.match(r'<span class=\\?"mark-[ox]\\?">$|</span>$', t, re.I):
            continue
        warns.append(f"使えないタグ {t}")
    n = body_chars({k: a[k] for k in GEN_FIELDS if k in a})
    # rating・spec を省いたぶん短くなるのは正しい振る舞い。
    # 水増しを促さないよう、裏づけの無い記事では下限を下げる。
    floor = MIN_CHARS if backed else MIN_CHARS_UNBACKED
    if n < floor:
        warns.append(f"本文が {n:,} 字（下限 {floor:,}）"
                     "。水増しで埋めない。書けることが尽きているなら短いままでよい")
    if n > MAX_CHARS:
        warns.append(f"本文が {n:,} 字（上限 {MAX_CHARS:,}）")
    # 同じ指摘は1回だけ
    return list(dict.fromkeys(warns))


def apply_generated(a, gen, keep_updated=False):
    before = a.get("updated")
    for k in GEN_FIELDS:
        v = gen.get(k)
        if v not in (None, "", [], {}):
            a[k] = v

    # 個別商品記事の根拠ゲートでサムネイルを必須にするため、生成JSONが
    # thumbを空で返しても、取得済みの楽天/Yahoo画像を明示的に引き継ぐ。
    # 画像の到達性は収集時に検証済みで、未検証URLはfetch側で保存しない。
    if not a.get("thumb") and a.get("category") != "feature":
        imgs = a.get("shop_images") or {}
        for shop in ("rakuten", "yahoo"):
            url = str(imgs.get(shop) or "").strip()
            if url.startswith("http"):
                a["thumb"] = url
                break

    # 書き直しでは、上書きだけでは足りない。
    # 生成AIが rating と spec を「根拠が無いので出さない」と判断して省いても、
    # 上書きしかしないと前の版の値が残り、根拠のない点数と比較表が生き続ける。
    # 実際、書き直した記事に「（一般）」を比較対象にした古い表が残っていた。
    # 省かれた＝出さないという判断なので、こちらでも落とす。
    #
    # ただし特集記事（roundup）の spec は例外。tools/feature_plan.py が
    # 束ねる商品ごとに個別レビューへのリンクを埋めて作った比較表であり、
    # 生成AIの根拠ではなく機械的に作った導線。生成AIがここを省いても、
    # 消すと特集記事から商品への導線がゼロになる（実際その事故が起きた）。
    is_roundup = kind_of(a) == "roundup"
    for k in ("rating", "spec"):
        if k == "spec" and is_roundup:
            continue
        if gen.get(k) in (None, "", [], {}) and k in a:
            a.pop(k)

    # 公式仕様の裏づけが無いなら、生成AIが出していても落とす。
    # （roundup の spec は上と同じ理由で対象外）
    facts = a.get("facts") or []
    if isinstance(facts, str):
        facts = [facts]
    if not (facts or (a.get("official_url") or "").strip()):
        for k in ("rating", "spec"):
            if k == "spec" and is_roundup:
                continue
            a.pop(k, None)

    # 記事タイプで使わない枠も、前の版の値が残ることがある。
    # 選び方の記事に「この商品の強み」「生活シーン」が残っていた。
    # 生成AIが正しく省いても、上書きしかしないと消えないため落とす。
    allowed = {x.strip() for x in KIND_FRAMES[kind_of(a)][1].replace("/", " ").split()}
    for k in ("rating", "highlights", "scenes", "voices", "good_for", "not_for",
              "spec", "pros", "cons"):
        if k in allowed or (kind_of(a) == "review" and k == "scenes"):
            continue
        a.pop(k, None)
        # 枠に付く前後の地の文も、見出しごと消えるので一緒に落とす
        for extra in (f"{k}_intro", f"{k}_after", f"{k}_note"):
            a.pop(extra, None)

    # リンク切れ検査で止まるので、作り話のリンクは落とす
    for it in (a.get("next_problem") or {}).get("items", []):
        it.pop("link_url", None)
        it.pop("link_label", None)
    if keep_updated:
        # 既存記事の書き直しでは、更新日を動かさないことがある。
        # 日付が動くと sitemap と feed の並びが変わり、
        # 中身の刷新とは別の理由で全記事が「更新された」ように見えるため。
        if before is None:
            a.pop("updated", None)
        else:
            a["updated"] = before
    else:
        a["updated"] = time.strftime("%Y-%m-%d")
    return a


# 自己採点の8項目。docs/article-prompt.md の【自己申告】と同じ並び。
SELF_CHECK_KEYS = [
    ("fact_accuracy", "事実の正確性"),
    ("source_reliability", "情報源の信頼性"),
    ("original_analysis", "独自分析"),
    ("editorial_quality", "編集品質"),
    ("template_avoidance", "テンプレート量産感の少なさ"),
    ("purchase_helpfulness", "購入判断への有用性"),
    ("legal_safety", "法令・表現上の安全性"),
    ("amazon_compliance", "Amazon関連ルールへの配慮"),
]
PUBLISH_SCORE = 90      # GPT経路は90点以上かつ証拠ゲート通過のみ公開する


def report_self_check(gen):
    """生成AIの自己申告を表示する。articles.json には保存しない
       （記事の中身ではなく、編集部が読むための申し送りのため）。"""
    gaps = gen.get("data_gaps") or []
    if isinstance(gaps, str):
        gaps = [gaps]
    for g in gaps:
        print(f"    ? 確認できていない：{g}")

    sc = gen.get("self_check") or {}
    if not sc:
        print("    △ self_check が返っていません（自己採点なし）")
        return
    low = [f"{ja} {sc.get(k)}" for k, ja in SELF_CHECK_KEYS
           if isinstance(sc.get(k), (int, float)) and sc[k] < PUBLISH_SCORE]
    total = sc.get("total")
    mark = "✓" if isinstance(total, (int, float)) and total >= PUBLISH_SCORE else "△"
    print(f"    {mark} 自己採点 総合 {total}"
          + (f"（{PUBLISH_SCORE}点未満は公開しない）" if mark == "△" else ""))
    if low:
        print("      低い項目：" + "、".join(low))
    if sc.get("notes"):
        print(f"      {sc['notes']}")


def is_empty(a):
    """本文がまだ入っていない下書きか。"""
    n = sum(len(a.get(k) or []) for k in ("summary", "pros", "cons",
                                          "scenes", "sections", "voices"))
    return n == 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("slugs", nargs="*", help="対象の記事slug")
    ap.add_argument("--drafts", action="store_true",
                    help="本文が空の下書きをすべて対象にする")
    ap.add_argument("--model", default="sonnet",
                    help="opus / sonnet（既定は sonnet。session limitに早く"
                         "当たるopusより枠を長く保てる）")
    ap.add_argument("--timeout", type=int, default=900,
                    help="1本あたりの待ち時間（秒）")
    ap.add_argument("--dry-run", action="store_true",
                    help="書き込まず、結果だけ表示する")
    ap.add_argument("--no-fetch", action="store_true",
                    help="official_url のページを自動取得しない")
    ap.add_argument("--keep-updated", action="store_true",
                    help="更新日（updated）を元のまま動かさない。既存記事の書き直し用")
    ap.add_argument("--no-review", action="store_true",
                    help="書いたあとのレビューを行わない（既定では続けて実行する）")
    args = ap.parse_args()

    arts = load("content/articles.json")
    site = load("content/site.json")
    prompt_md = io.open(os.path.join(ROOT, "docs", "article-prompt.md"),
                        encoding="utf-8").read()

    if args.drafts:
        targets = [a for a in arts if not a.get("published") and is_empty(a)]
    else:
        want = set(args.slugs)
        targets = [a for a in arts if a.get("slug") in want]
        missing = want - {a.get("slug") for a in targets}
        for m in missing:
            print(f"::warning::{m} という記事がありません", file=sys.stderr)

    if not targets:
        print("対象の記事がありません。--drafts を付けるか、slugを指定してください。")
        return 0

    print(f"{len(targets)} 本を {args.model} で書きます"
          f"（Claude Code のログインを使用。1本あたり数分かかります）\n")

    cost = 0.0
    done, failed = 0, 0
    empty = 0        # 中身の無い失敗が続いた回数
    dead = False     # 呼び出しそのものが通らない状態（認証切れ・利用上限）
    written = []            # 書けた記事。このあとレビューに回す
    for i, a in enumerate(targets, 1):
        slug = a.get("slug", "?")
        if dead:
            print(f"[{i}/{len(targets)}] {slug} … 呼び出せない状態が続いているので見送ります")
            failed += 1
            continue
        print(f"[{i}/{len(targets)}] {slug} … ", end="", flush=True)
        t0 = time.time()
        # 直前に読み直す。前の1本を書いている間に足された
        # official_url や facts を、取りこぼさずプロンプトへ渡すため。
        fresh = next((x for x in load(ARTICLES) if x.get("slug") == slug), None)
        if fresh is not None:
            a.clear()
            a.update(fresh)
        # 書く前に弾く。口コミが15件に満たないレビューは、
        # いくら書いても noindex になり1日の本数にも入らない。本文を
        # 書かせてから分かるより、ここで捨てるほうがサブスクの枠を使わない。
        # 件数が取れていない（None）ときは判断できないので通す。
        rc = review_count(a)
        if kind_of(a) == "review" and not a.get("spec") and rc is not None \
                and rc < INDEX_MIN_REVIEWS:
            print(f"口コミ {rc} 件（{INDEX_MIN_REVIEWS} 件未満）なので書かずに外します")
            if not args.dry_run:
                delete_article(slug)
            continue

        prompt = build_prompt(a, site, prompt_md, fetch_official=not args.no_fetch)
        gen = None
        for attempt in (1, 2, 3):
            try:
                out, c = run_claude(prompt, args.model, args.timeout)
                cost += c
                gen = parse_json(out)
                break
            except RuntimeError as ex:
                msg = str(ex)
                # 文章で返してくることがある。1度だけ言い直して頼む。
                if attempt < 3 and "JSONとして読めません" in msg:
                    print("形が違ったのでやり直し … ", end="", flush=True)
                    prompt = (prompt + "\n\n【重要】前回はJSON以外が返ってきました。"
                              "説明や前置きを書かず、JSONオブジェクトだけを返してください。")
                    continue
                # 中身のない失敗（出力0トークン・コスト0）は、その場の
                # 通信やレートの問題であることが多い。同じ内容で書き直すと通る。
                # 実際、4本まとめて落ちた直後に1本ずつ流すと全部通った。
                if attempt < 3 and TRANSIENT.search(msg):
                    wait = 20 * attempt
                    print(f"一時的な失敗。{wait}秒おいてやり直し … ",
                          end="", flush=True)
                    time.sleep(wait)
                    continue
                print(f"失敗\n    {ex}")
                failed += 1
                # 認証をすべて使い切ったあとは、残りの候補も同じように
                # 落ちる。1本あたり数十秒〜数分の待ちを候補の数だけ
                # 積み上げても通らないので、続けて2本落ちたらそこで
                # 諦める（tools/review_article.py と同じ考え方）。
                if TRANSIENT.search(msg):
                    empty += 1
                    if empty >= 2:
                        dead = True
                else:
                    empty = 0
                break
        if gen is None:
            continue

        # 見出しの下の段落が足りないときは、1本書き直すのではなく
        # sections だけを書き足させる（出力が短いぶん安い）。それでも
        # 足りなければ公開しない。校閲・公開まで進めると、その分の枠を
        # 使ったうえで noindex の記事が1本増えるだけになる（2026-10-01）。
        if kind_of(a) == "review":
            sc = section_chars(gen)
            if sc < INDEX_MIN_SECTION_CHARS:
                print(f"段落 {sc} 字。段落だけ書き足させる … ", end="", flush=True)
                try:
                    out, c = run_claude(prompt + expand_note(gen, sc),
                                        args.model, args.timeout)
                    cost += c
                    more = parse_json(out)
                    if isinstance(more, dict) and section_chars(more) > sc:
                        gen["sections"] = more["sections"]
                except RuntimeError as ex:
                    print(f"書き足しに失敗（{ex}） … ", end="", flush=True)
                sc = section_chars(gen)
                if sc < INDEX_MIN_SECTION_CHARS:
                    print(f"段落 {sc} 字のままなので公開しません")
                    failed += 1
                    if not args.dry_run:
                        delete_article(slug)
                    continue

        if args.dry_run:
            tmp = dict(a)
            apply_generated(tmp, gen, keep_updated=args.keep_updated)
            warns = audit(tmp)
        else:
            apply_generated(a, gen, keep_updated=args.keep_updated)
            warns = audit(a)

        done += 1
        empty = 0
        if not args.dry_run:
            written.append(slug)
        print(f"完了（{time.time() - t0:.0f}秒 / {body_chars(gen):,}字）")
        report_self_check(gen)
        for w in warns:
            print(f"    △ {w}")

        # 1本ごとに保存する。長時間のまとめ書き換えが途中で止まっても
        # そこまでの成果を失わないため。
        if not args.dry_run:
            save_article(a)

    if not args.dry_run and done:
        print("\ncontent/articles.json を更新しました。")

    print(f"\n完了 {done} 本 / 失敗 {failed} 本 / 参考コスト ${cost:.2f}")

    # 書いたら、そのままレビューまで通す。
    # 禁止表現・架空の星評価・比較表の未確認値は、書かせた直後の出力に
    # 高い割合で混ざる。33本を書き直したときは10本で禁止表現が出た。
    # 生成だけで公開する経路を残すと、そこから漏れる。
    if written and not args.dry_run and not args.no_review:
        print("\n続けてレビューします（tools/review_article.py と同じ基準）…\n")
        cmd = ["python3", os.path.join(ROOT, "tools", "review_article.py"),
               *written, "--model", args.model, "--timeout", str(args.timeout)]
        if args.keep_updated:
            cmd.append("--keep-updated")
        rc = subprocess.run(cmd, cwd=ROOT).returncode
        if rc != 0:
            # 指摘が残っていても、ここでは止めない。
            # 直して公開するのは次の手順（review_article.py --publish）の
            # 役目で、そちらがもう一度見て、通らなければ下書きのまま残す。
            # ここで異常終了すると、書けた記事ごと捨てられる（実際、
            # 2本書けていたのに禁止表現の指摘1件で全部消えた）。
            print("\n△ レビューで指摘が残りました。"
                  "次の手順で直してから公開します。")

    if not args.dry_run and done:
        print("\n次にやること：")
        print("  1. 内容を読む（スペック表の数値はメーカー公式で裏を取る）")
        print("  2. python3 build.py && python3 tools/check_articles.py")
        print("  3. 問題なければコミットして push")
    if dead:
        # 呼び出しそのものが通らない状態（認証切れ・利用上限）。
        # 終了コード2で返し、呼び出し側（write.ymlのwhileループ）が
        # 候補を替えて何度も呼び直さないようにする。同じ状態なので
        # 呼び直しても通らず、90分のタイムアウトまで無駄に待つだけになる。
        return 2
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
