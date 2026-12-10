#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""記事構成改訂（2026-12-10）のパッチ適用。

標準構成（結論ボックス／良い声・悪い声の分離／デメリット独立セクション／
簡易比較／「買うべき人／やめた方がいい人」の締め）を、生成プロンプト・
レビュー基準・機械チェック・描画（build.py）に入れる。

冪等: 適用済みの置換はスキップする。アンカーが一意に特定できない置換が
1つでもあれば、どのファイルも変更せずに中止する（全件検証→全件書き込み）。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (ファイル, 置換前, 置換後, 適用済み判定マーカー)
PATCHES = [
    # ---- build.py: 結論ボックスに向いている人／向いていない人を出す ----
    (
        "build.py",
        """        cta = shop_buttons(a, price_note(a))
        add(f'''        <section class="summary-box">
""",
        """        # 結論ボックス内に「向いている人／向いていない人」も出す（2026-12-10
        # 構成改訂）。good_for / not_for の見出しだけを要約し、無い記事では
        # 出さない（後方互換）。
        def _fit_titles(key):
            items = (a.get(key) or {}).get("items") or []
            titles = [x.get("title", "") if isinstance(x, dict) else str(x)
                      for x in items]
            return "、".join([t for t in titles if t][:3])
        fit_lines = []
        if _fit_titles("good_for"):
            fit_lines.append(
                f"<li><strong>向いている人：</strong>{e(_fit_titles('good_for'))}</li>")
        if _fit_titles("not_for"):
            fit_lines.append(
                f"<li><strong>向いていない人：</strong>{e(_fit_titles('not_for'))}</li>")
        fit = ""
        if fit_lines:
            fit = ('          <div class="summary-body">\\n'
                   '            <div class="summary-3lines">向いている人／向いていない人</div>\\n'
                   '            <ul class="summary-list">\\n'
                   + "".join(f"              {li}\\n" for li in fit_lines)
                   + "            </ul>\\n          </div>\\n")
        cta = shop_buttons(a, price_note(a))
        add(f'''        <section class="summary-box">
""",
        "_fit_titles",
    ),
    (
        "build.py",
        "{gb}{cta}        </section>",
        "{fit}{gb}{cta}        </section>",
        "{fit}{gb}{cta}",
    ),
    # ---- build.py: 目次の voices ラベル ----
    (
        "build.py",
        'toc.append(("sec-voice", "共通の不満点と対処法"))',
        'toc.append(("sec-voice", "利用者の声"))',
        'toc.append(("sec-voice", "利用者の声"))',
    ),
    # ---- build.py: voices を良い声／気になる声に分けて描画 ----
    (
        "build.py",
        """    # 口コミ・対策
    if a.get("voices"):
        add(f'          <h2 id="sec-voice">気になる点と、その対策</h2>\\n')
        if a.get("voices_intro"):
            add(f'          <p>{a["voices_intro"]}</p>\\n')
        for v in a["voices"]:
""",
        """    # 口コミ・対策。良い声と気になる声を分けて出す（2026-12-10 構成改訂）。
    # 以前は肯定的な声も「気になる点と、その対策」の見出しの下に並び、
    # 見出しと中身がずれていた。
    if a.get("voices"):
        _pos = [v for v in a["voices"] if not v.get("negative")]
        _neg = [v for v in a["voices"] if v.get("negative")]
        if _pos and _neg:
            _vhead = "利用者の声（良い声と気になる声）"
        elif _neg:
            _vhead = "気になる点と、その対策"
        else:
            _vhead = "利用者の声（良い声）"
        add(f'          <h2 id="sec-voice">{_vhead}</h2>\\n')
        if a.get("voices_intro"):
            add(f'          <p>{a["voices_intro"]}</p>\\n')
        _prev_neg = None
        for v in _pos + _neg:
            if _pos and _neg and bool(v.get("negative")) != _prev_neg:
                _prev_neg = bool(v.get("negative"))
                _glabel = "気になる声と、その対策" if _prev_neg else "良い声"
                add(f'          <p><strong>{_glabel}</strong></p>\\n')
""",
        "_vhead",
    ),
    # ---- tools/review_article.py: 構成の機械チェック ----
    (
        "tools/review_article.py",
        """    # 同じ指摘は1回だけ
    return list(dict.fromkeys(hits))
""",
        """    # ---- 2026-12-10 構成改訂の機械チェック -------------------------------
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
""",
        "構成改訂の機械チェック",
    ),
    # ---- tools/write_article.py: 生成プロンプトの構成指示 ----
    (
        "tools/write_article.py",
        """        "---------------- タイトルの付け方（title）----------------",
""",
        """        "---------------- 記事の構成（標準）----------------",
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
""",
        "記事の構成（標準）",
    ),
    # ---- tools/gpt_write_article.py: 構成指示 ----
    (
        "tools/gpt_write_article.py",
        """INSTRUCTIONS += "\\n比較対象が1商品しかない個別商品記事では、specを確認済み仕様として整理し、『スペック比較表』という見出しや比較表現を使わないでください。"
""",
        """INSTRUCTIONS += "\\n比較対象が1商品しかない個別商品記事では、specを確認済み仕様として整理し、『スペック比較表』という見出しや比較表現を使わないでください。"

INSTRUCTIONS += "\\n記事の構成は標準構成に従ってください。冒頭の結論ボックス（verdict_title の一言結論、summary 3項目で向いている人・向いていない人・判断の決め手）だけで買う・買わないが決められる形にし、sections のうち1本はデメリット・注意点の独立セクション（見出しに「デメリット」か「注意点」を含め、仕様上の制約と口コミの不満を厚く扱う。タイトルに「デメリット」を入れた記事では必須）にしてください。voices は良い声（negative: false）と気になる声（negative: true）を分け、出典（楽天市場／Yahoo!ショッピング等）を voices_intro と who に明記し、heading は中身と一致させてください。不満の声が確認できない場合は作らず、voices_after に「不満の声は確認できなかった」と明記してください。同カテゴリの既存記事や実在の競合がある場合は根拠のある範囲で簡易比較を入れ、無ければ無理に作らないでください。conclusion は「買うべき人／やめた方がいい人」で締め、faq の見出し（「よくある質問」「Frequently Asked Questions」）を本文に重ねないでください。"
""",
        "記事の構成は標準構成に従ってください",
    ),
    # ---- tools/gpt_review_article.py: 構成チェック ----
    (
        "tools/gpt_review_article.py",
        "JSON Schemaに厳密に従うJSONだけを返してください。",
        "記事の構成も確認してください。verdict_title / summary（結論ボックス）が空、voices があるのに良い声・悪い声の区別がない（不満の声が確認できない旨の明記もない）、見出しと中身がずれている（肯定的な声に「気になる点」系の見出し等）、タイトルに「デメリット」があるのにデメリット・注意点の独立セクションがない、faq の見出しが本文に重なっている場合は、fixed で直すか減点してください。口コミや不満を新たに作らないでください。JSON Schemaに厳密に従うJSONだけを返してください。",
        "記事の構成も確認してください",
    ),
    # ---- docs/article-prompt.md: summary の内訳 ----
    (
        "docs/article-prompt.md",
        """   - `summary`：<strong>3行でわかる結論</strong>。3項目。各項目 title＝ベネフィットの言い切り、
     text＝その根拠を1〜2文。1項目めで「どんな人に買いか」を明言する。
""",
        """   - `summary`：<strong>3行でわかる結論</strong>。3項目で、向いている人・向いていない人・
     判断の決め手を1項目ずつ書く。各項目 title＝言い切り、text＝その根拠を1〜2文。
     結論ボックス（verdict_title＋summary＋向いている人／向いていない人）だけで
     買う・買わないが決められる形にする。
""",
        "判断の決め手を1項目ずつ書く",
    ),
    # ---- docs/article-prompt.md: デメリット独立セクション ----
    (
        "docs/article-prompt.md",
        """   - うち1本は「この商品の良さがどこから来るのか」を掘り下げる。
""",
        """   - うち1本は「この商品の良さがどこから来るのか」を掘り下げる。
   - うち1本はデメリット・注意点の独立セクションにする（見出しに「デメリット」か
     「注意点」を含める）。仕様上の制約と口コミの不満を厚く扱い、`cons` の焼き直しにしない。
     タイトルに「デメリット」を入れた記事では必須。
""",
        "デメリット・注意点の独立セクションにする（見出しに",
    ),
    # ---- docs/article-prompt.md: voices の分離 ----
    (
        "docs/article-prompt.md",
        """9. 共通の不満点と、失敗しないための対処法 … `voices`
   - 不満を挙げっぱなしにしない。必ず fix（対処法）とセットで、「知っていれば起きない」と思える形に。
""",
        """9. 利用者の声（良い声と気になる声）… `voices`
   - 良い声（`negative: false`）と気になる声（`negative: true`）を分けて出す。
     出典（楽天市場／Yahoo!ショッピング等）を `voices_intro` と `who` に明記する。
   - `heading` は中身と一致させる。肯定的な声に「気になる点」系の見出しを付けない。
   - 不満は挙げっぱなしにせず fix（対処法）とセットにする。不満の声が確認できない場合は
     作らず、`voices_after` に「不満の声は確認できなかった」と明記する。
""",
        "利用者の声（良い声と気になる声）… `voices`",
    ),
    # ---- docs/article-prompt.md: FAQ見出しの重複禁止 ----
    (
        "docs/article-prompt.md",
        """   - まとめの焼き直しにしない。「対応機種は？」「サイズは合う？」「〇〇はできる？」など具体を拾う。
""",
        """   - まとめの焼き直しにしない。「対応機種は？」「サイズは合う？」「〇〇はできる？」など具体を拾う。
   - 「よくある質問」「Frequently Asked Questions」という見出しを本文（sections 等）に
     重ねない。FAQは `faq` から自動で表示される。
""",
        "FAQは `faq` から自動で表示される",
    ),
    # ---- docs/article-prompt.md: 締め ----
    (
        "docs/article-prompt.md",
        """13. まとめ（3段落）… `conclusion`
   - 1段落目：どんな人に向くかの再確認
   - 2段落目：導入後の変化を、いちばん強い言葉で（記事の山場）
   - 3段落目：向かない人への短い一言と、確認すべき点。あわせて
""",
        """13. まとめ（3段落）… `conclusion`
   - 1段落目：買うべき人（どんな人に向くかの再確認）
   - 2段落目：やめた方がいい人と、導入後の変化をいちばん強い言葉で（記事の山場）
   - 3段落目：確認すべき点。あわせて
""",
        "1段落目：買うべき人",
    ),
    # ---- docs/article-prompt.md: 簡易比較と内部リンク ----
    (
        "docs/article-prompt.md",
        """  Aが向いている人／Bが向いている人／価格差／機能差／サイズ差／用途差／
  妥協できる点／妥協しないほうがいい点
""",
        """  Aが向いている人／Bが向いている人／価格差／機能差／サイズ差／用途差／
  妥協できる点／妥協しないほうがいい点
同カテゴリの既存記事がある場合は、根拠のある範囲でその商品との簡易比較も入れる。
比較相手の商品名は正確に書く（内部リンクはサイト側が自動で張る）。
比較材料がなければ無理に作らず、関連記事への導線だけに任せる。
""",
        "内部リンクはサイト側が自動で張る",
    ),
    # ---- docs/review-rules.md: 構成チェック ----
    (
        "docs/review-rules.md",
        "特集・選び方記事はカテゴリ名・用途名のまま（個別商品名を入れない）\n",
        """特集・選び方記事はカテゴリ名・用途名のまま（個別商品名を入れない）
- 構成が標準構成になっているか。結論ボックス（`verdict_title`／`summary`）が空なら不合格。`summary` は向いている人・向いていない人・判断の決め手の3点か
- `voices` があるのに良い声・悪い声の区別がない、または見出しと中身がずれている（肯定的な声に「気になる点」系の見出し等）場合は修正対象。不満の声が確認できない場合は、その旨の明記があるか（不満を作らない）
- タイトルに「デメリット」があるのに、デメリット・注意点の独立セクションが無い場合は修正対象
- `faq` の見出し（「よくある質問」「Frequently Asked Questions」）が本文に重なっていないか
- `conclusion` が「買うべき人／やめた方がいい人」で締まっているか
""",
        "構成が標準構成になっているか",
    ),
]


def main():
    # 全件検証してから書き込む（途中失敗で半端に適用しない）
    planned = {}  # path -> new content
    for rel, old, new, marker in PATCHES:
        path = os.path.join(ROOT, rel)
        src = planned.get(rel)
        if src is None:
            with open(path, encoding="utf-8") as f:
                src = f.read()
        if marker in src:
            print(f"{rel}: 適用済み（スキップ）")
            planned[rel] = src
            continue
        count = src.count(old)
        if count != 1:
            print(f"エラー: {rel} の置換箇所が特定できません"
                  f"（{count}件、マーカー: {marker[:30]}）")
            print("どのファイルも変更せずに中止します")
            return 1
        planned[rel] = src.replace(old, new)
        print(f"{rel}: パッチ適用")
    for rel, content in planned.items():
        path = os.path.join(ROOT, rel)
        with open(path, encoding="utf-8") as f:
            if f.read() == content:
                continue
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
    print("構成改訂パッチ完了")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
