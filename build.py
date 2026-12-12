#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Kurashi Pick - 静的サイトジェネレーター

  content/site.json     … サイト全体の設定（GA・GSC・カテゴリ・機能ON/OFF）
  content/articles.json … 記事データ

  $ python3 build.py

生成物: index.html / articles/*.html / category-*.html /
        search.html / about.html / privacy.html / disclaimer.html /
        404.html / search.json / sitemap.xml / robots.txt
"""
import json, io, os, re, html, random, shutil, sys, datetime, hashlib, urllib.parse
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'tools'))
from make_visual import build as make_visual
from site_dates import today_jst

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)

SITE = json.load(io.open("content/site.json", encoding="utf-8"))
ARTICLES = json.load(io.open("content/articles.json", encoding="utf-8"))

NAME     = SITE["site_name"]
TAGLINE  = SITE["tagline"]
BASE_URL = SITE["base_url"].rstrip("/")
CATS     = SITE["categories"]
CAT_IMAGE = {c["key"]: c["image"] for c in CATS if c.get("image")}
SUB_LABEL = {(c["key"], sc["key"]): sc["label"]
             for c in CATS for sc in c.get("sub", [])}
FEAT     = SITE.get("features", {})
GA       = SITE.get("analytics", {}).get("ga_measurement_id", "").strip()
ADS      = SITE.get("ads", {}) or {}
PROMOS   = SITE.get("promos", {}) or {}
# 広告をいくつ並べるか。関連記事と同じ3列に合わせる。
PROMO_COUNT = int(PROMOS.get("count") or 3)
GSC      = SITE.get("analytics", {}).get("gsc_verification", "").strip()
# Bing Webmaster Tools の所有権確認コード（msvalidate.01）。
# Bing側で発行されたら content/site.json の analytics.bing_verification に
# 入れて再ビルドすると全ページの<head>にメタタグが出る。空なら何も出ない。
BING     = SITE.get("analytics", {}).get("bing_verification", "").strip()
def _asset_version():
    """assets の CSS/JS の内容から作る短いハッシュ。
       中身が変わったときだけURLが変わるため、ブラウザに古い
       スタイル・スクリプトが残り続けるのを防ぐ。"""
    h = hashlib.sha1()
    for f in ("style-v2.css", "main.js", "search.js", "contact.js",
              "admin.css", "admin.js"):
        try:
            h.update(io.open(os.path.join(ROOT, "assets", f), "rb").read())
        except FileNotFoundError:
            pass
    return h.hexdigest()[:8]

ASSET_V = _asset_version()

# アクセスランキング用のデータ。
# content/ranking.json に実データ（GA4等）があればそれを使い、
# 無ければ閲覧者自身の端末に記録した閲覧回数で並べる（assets/main.js）。
# views は開設からの累計、views_recent は直近ぶん。並び順・Hot の札・
# タイルに出す VIEW は、いずれも直近ぶん（無ければ累計）でそろえる。
# 累計だけで並べると古い記事が上に張り付き、並びと違う数字を出すと
# ランキングの数字が降順にならず、順位の根拠が読めなくなる。
try:
    _rank_file = json.load(io.open(os.path.join(ROOT, "content", "ranking.json"),
                                   encoding="utf-8"))
    RANKING = _rank_file.get("views") or {}
    RANKING_RECENT = _rank_file.get("views_recent") or {}
    # 日間（1日）・週間（7日）・月間（30日）。ランキングのページはタブで
    # 切り替え、ホームの「よく読まれている記事」は週間を使う。
    _periods = _rank_file.get("periods") or {}
except (FileNotFoundError, ValueError):
    RANKING = {}
    RANKING_RECENT = {}
    _periods = {}

RANKING_DAY = _periods.get("day") or {}
RANKING_WEEK = _periods.get("week") or {}
RANKING_MONTH = _periods.get("month") or {}
# 週間がまだ無い（GA4 の取得前）ときは、これまでどおり直近ぶん→累計に落とす
RANKING_HOME = RANKING_WEEK or RANKING_RECENT or RANKING

# セール告知に使う日程。JSON をそのまま埋め込み、表示の可否は
# 閲覧時点の日付でブラウザ側が判断する（再ビルド不要にするため）。
def rank_item(a, p):
    """ランキングの1件分。assets/main.js が .row-item を組み立てるのに使う。

       写真の出どころ（shop）とAmazonの商品番号（asin）も渡す。
       ランキングだけHTMLではなくJSで組むため、これが無いと
       他の一覧に出ているモールの写真がここにだけ出ない。"""
    src, is_shop, shop = card_visual(a, p)
    return {"slug": a["slug"],
            "title": a.get("list_title") or a["title"],
            # JSでランキング行を組み立てても、正規URL（拡張子なし）を
            # 使う。ここだけ .html を残すと、一覧を切り替えた瞬間に
            # すべて301を踏み、GSCのリダイレクト除外を増やす。
            "url": f'{p}articles/{a["slug"]}',
            "cat": CAT_LABEL.get(a["category"], ""),
            "catKey": a["category"],
            "thumb": src,
            "shop": shop if is_shop else "",
            "asin": str(a.get("asin") or "").strip(),
            "excerpt": a.get("excerpt", ""),
            # 価格・★。JSが assets/main.js の statsHtml() で組む。
            "st": card_stats_data(a),
            "proof": bool(card_proof(a)),
            "score": a.get("rating", {}).get("score") or 0,
            "cn": 1 if a.get("cons") else 0,
            "au": audience_keys(a),
            "date": a.get("date", "")}


def rank_json(p):
    data = {
        "views": RANKING,
        "recent": RANKING_RECENT,
        # 日間・週間・月間。ランキングのページのタブが使う。
        # 既定（ホーム・タイルに出す VIEW）は週間。
        "day": RANKING_DAY,
        "week": RANKING_WEEK,
        "month": RANKING_MONTH,
        "items": [rank_item(a, p) for a in PUBLISHED],
    }
    return html.escape(json.dumps(data, ensure_ascii=False), quote=True)


ASSOC_TAG = SITE.get("amazon", {}).get("associate_tag", "").strip()
CAT_LABEL = {c["key"]: c["label"] for c in CATS}
CAT_ICON  = {c["key"]: c["icon"]  for c in CATS}

def approved_product_image(a):
    """商品同定済みのサムネイルだけを返す。

    旧来の thumb は、取得元の商品URLと結び付いていないものが混ざるため、
    thumb が存在するだけでは採用しない。公式画像、または取得成功済みの
    楽天/Yahoo画像をデータ上の出所と一緒に持つ場合だけ採用する。
    """
    official = str(a.get("official_product_image") or "").strip()
    if official.startswith("http"):
        return official
    imgs = a.get("shop_images") or {}
    verified = a.get("shop_images_verified") or {}
    for shop in ("rakuten", "yahoo"):
        url = str(imgs.get(shop) or "").strip()
        if url.startswith("http") and verified.get(shop) is not False:
            if shop == "rakuten":
                return re.sub(r"_ex=\d+x\d+", "_ex=600x600", url)
            return url
    return ""


def has_publishable_thumbnail(a):
    """公開一覧に出せる実物サムネイルがあるか。

    特集記事はカテゴリー画像を使えるため例外とする。個別商品記事は
    手元の画像、または楽天・Yahoo!の商品画像が確認できる場合だけ表示し、
    Amazonだけの記事や取得できないモール画像は一覧・サイトマップから外す。
    """
    if a.get("category") == "feature":
        return True
    return bool(approved_product_image(a))


def has_publishable_review(a):
    """証拠ゲートとGPTレビューを通過した記事だけを生成対象にする。"""
    evidence = a.get("evidence_audit") or {}
    score = (a.get("reviewed") or {}).get("score") or {}
    return (evidence.get("status") == "pass" and
            isinstance(score.get("total"), (int, float)) and
            score["total"] >= 85)


def is_feature_article(a):
    """FEATURE欄で扱う特集・選び方記事かどうか。"""
    return (a.get("category") == "feature" or
            kind_of(a) in ("guide", "roundup"))


# worker.template.js で旧URLから統合先へ301転送する記事。転送元を
# 一覧・検索・内部リンクに残すと、リンク先がリダイレクトになる
# （2026-12-12、gunze-agw112 が一覧に残っていた）。公開対象から外す。
REDIRECT_SLUGS = {
    "gunze-agw112",
    "iris-panel-light-ceiling-review",
    "o-neil-of-dublin-w",
    "salonia-hk-slall",
    "rsy-2-recolte",
    "recolte-rsy-2",
    "recolte-rsy-2-2",
    "rsy-2-recolte-2",
    "rsy-2-recolte-auto-cooking-pot-ok",
    "rcp-7-recolte",
    "recolte-capsule-cutter-bonne-rcp-3",
}

PUBLISHED = sorted([a for a in ARTICLES
                    if a.get("published") and has_publishable_thumbnail(a)
                    and has_publishable_review(a)
                    and a.get("slug") not in REDIRECT_SLUGS],
                   key=lambda a: a.get("date", ""), reverse=True)

# next_problem の内部リンク解決用。公開対象に実在する記事だけを引ける。
PUBLISHED_BY_SLUG = {a["slug"]: a for a in PUBLISHED if a.get("slug")}


def refresh_editorial_titles(items):
    """機械的な「商品名＋口コミ」だけの表示を、本文の論点へ寄せる。

    既存JSONを一括で書き換えず、生成時の公開タイトルだけを安全に整える。
    新規記事にも同じルールが働くため、本文にある最初の判断軸を使う。
    意味のある「口コミ分析」「口コミと選び方」などは変更しない。
    """
    suffix = re.compile(r"\s*(?:口コミ(?:レビュー)?|レビュー|評判)\s*$")
    marker = re.compile(r"\s*(?:口コミ(?:レビュー)?|レビュー|評判)\s*｜")
    for a in items:
        if a.get("category") == "feature":
            continue
        axis = ""
        for sec in a.get("sections") or []:
            axis = str(sec.get("heading") or "").strip()
            if axis:
                break
        if not axis:
            continue
        for key in ("title", "list_title"):
            value = str(a.get(key) or "").strip()
            # 検索語（口コミ/レビュー/評判）は集客のため残す（2026-12-11）。
            # 以前はここで検索語を剥がして35字に切っており、タイトル検索語
            # 寄せが<title>に反映されなかった。判断軸付きの題はそのまま使う。
            if marker.search(value):
                continue
            base = suffix.sub("", value).strip()
            if base == value or not base:
                continue
            # 「商品名＋検索語」だけの題には、検索語を残して判断軸を足す。
            word = value[len(base):].strip()
            a[key] = f"{base} {word}｜{axis[:20]}"


refresh_editorial_titles(PUBLISHED)

# 検索エンジンに見せる記事の線引き（2026-09-29）。
# AdSense の審査が「有用性の低いコンテンツ」で2度落ち、Search Console でも
# sitemap の23%しか登録されていなかった。1か月で200本を超えた自動生成の
# レビューを全部見せると、サイト全体が薄いと判定される。そこで、読者に
# 渡せる材料を持つ記事だけを index し、残りは noindex,follow にして
# sitemap からも外す（ページは残し、一覧・内部リンクからは今までどおり辿れる）。
# 条件を満たせば次のビルドで自動的に index へ戻る。
# 記事ごとに "index": true / false を書けば、この判定より優先する。
INDEX_MIN_VIEWS = 5        # GA4の累計閲覧数。読まれている記事は外さない
INDEX_MIN_REVIEWS = 15     # レビュー件数。数字の裏づけとして読める量
INDEX_MIN_BODY = 1300      # 本文の文字数（見出しの下の段落の合計）

def verified_review_stat(value):
    """単一の商品ページとして再確認できたレビュー件数だけを返す。"""
    if not isinstance(value, dict) or not value.get("count"):
        return None
    if value.get("count_scope") != "single_listing" or value.get("shops") != 1:
        return None
    return int(value["count"])


def indexable(a):
    if isinstance(a.get("index"), bool):
        return a["index"]
    # 本文が薄い記事は、レビュー点数・特集などの免除があっても索引候補にしない。
    # 2026-12-10: AdSense「有用性の低いコンテンツ」対策として下限を免除より前に置いた
    # （それまでは全記事が85点以上で免除され、noindexが0本になっていた）。
    body_chars = sum(len(p) for s in a.get("sections") or [] for p in s.get("paras") or [])
    if body_chars < INDEX_MIN_BODY:
        return False
    # 公開処理で根拠ゲートとGPTレビューを通過した記事は、公開後に
    # 閲覧数・レビュー件数の閾値で noindex へ戻さない。公開記事を
    # Search Console の対象外にするには、明示的に index=false を設定する。
    reviewed = a.get("reviewed") or {}
    score = reviewed.get("score") if isinstance(reviewed, dict) else None
    if a.get("published") and isinstance(score, dict) and (score.get("total") or 0) >= 85:
        return True
    if a.get("category") == "feature" or (a.get("kind") or "review") != "review":
        return True
    if RANKING.get(a["slug"], 0) >= INDEX_MIN_VIEWS:
        return True
    if a.get("spec"):
        return True
    st = a.get("review_stats") or {}
    count = max([verified_review_stat(v) or 0 for v in st.values()],
                default=0)
    body = sum(len(p) for s in a.get("sections") or [] for p in s.get("paras") or [])
    return count >= INDEX_MIN_REVIEWS and body >= INDEX_MIN_BODY

# ブランドマーク：ドット絵の「M」と、その下に沿う開いたダンボール箱。
# 16×16 のマス目を「1マス＝1色」で持つ（(x, y, 幅) のリスト）。
# ここ1か所を直すだけで、ヘッダーのSVG・favicon・OGP画像の見た目が揃う。
#   line … Mの字（白）
#   box  … 箱の面（オレンジ）
#   in   … 箱の開いた口（濃いオレンジ）
#   seam … 箱がダンボールだと分かるように入れた、テープの黒いライン
LOGO_CELLS = {
    "line": [(1,2,2),(13,2,2),(1,3,3),(12,3,3),(1,4,4),(11,4,4),(1,5,2),(4,5,3),
             (9,5,3),(13,5,2),(1,6,2),(5,6,6),(13,6,2),(1,7,2),(6,7,4),(13,7,2),
             (1,8,2),(7,8,2),(13,8,2),(1,9,2),(13,9,2),(1,10,2),(13,10,2),
             (1,11,2),(13,11,2),(1,12,2),(13,12,2),(1,13,2),(13,13,2),
             (1,14,2),(13,14,2)],
    "box":  [(4,9,1),(11,9,1),(4,10,2),(10,10,2),(5,11,1),(10,11,1),
             (5,12,6),(5,13,6),(5,14,6)],
    "in":   [(6,11,4)],
    "seam": [(5,12,6),(7,13,2),(7,14,2)],
    # 箱の一番外側の輪郭線。ここがあることで、直下の「M」と地続きの塊では
    # なく、独立した箱だとひと目で分かるようにする。
    "outline": [(4,11,1),(11,11,1),(4,12,1),(11,12,1),
                (4,13,1),(11,13,1),(4,14,1),(11,14,1)],
}
LOGO_COLOR_VAR = {
    "line": "var(--mk-line,#fff)",
    "box":  "var(--mk-box,#FF9900)",
    "in":   "var(--mk-in,#C25E00)",
    "seam": "var(--mk-seam,#1A1006)",
    "outline": "var(--mk-outline,#9AA0A6)",
}


def _logo_path_d(cells):
    return "".join(f"M{x} {y}h{w}v1h-{w}z" for x, y, w in cells)


def logo_svg(size="100%"):
    """ブランドマーク。ヘッダーとフッターで共用する。
       favicon.svg（assets/img/favicon.svg）と同じ絵柄で、開いた箱を
       等角図で起こしたもの。箱の2面・開口部・4枚のフタという構成は
       トップのヒーロー写真（hero-box.webp）と揃えてある。
       色は CSS 変数で外から差し替える（暗いフッターでは白黒を入れ替える）。"""
    return f'''<svg viewBox="0 0 64 64" width="{size}" height="{size}" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
<g stroke="var(--mk-line,#9a9a9a)" stroke-width="0.9" stroke-linejoin="round">
  <path d="M32 11 L10 23 L3 14 L30 1 Z" fill="var(--mk-flap,#f2f2f2)"/>
  <path d="M32 11 L54 23 L61 14 L34 1 Z" fill="var(--mk-flap,#f2f2f2)"/>
  <path d="M10 23 L32 11 L54 23 L32 35 Z" fill="var(--mk-inner,#c9c9c9)"/>
  <path d="M10 23 L10 49 L32 61 L32 35 Z" fill="var(--mk-body,#3d3d3d)"/>
  <path d="M54 23 L54 49 L32 61 L32 35 Z" fill="var(--mk-body2,#2a2a2a)"/>
  <path d="M10 23 L32 35 L26 40 L4 28 Z" fill="var(--mk-flap2,#f7f7f7)"/>
  <path d="M54 23 L32 35 L38 40 L60 28 Z" fill="var(--mk-flap2,#f7f7f7)"/>
</g>
<g fill="var(--mk-letter,#ffffff)" font-family="Helvetica Neue,Helvetica,Arial,sans-serif"
   font-size="13" font-weight="700" text-anchor="middle" dominant-baseline="central">
  <text x="21" y="34.9" transform="matrix(1,0.6,0,1,0,0)">M</text>
  <text x="43" y="73.3" transform="matrix(1,-0.6,0,1,0,0)">B</text>
</g>
</svg>'''


LOGO_SVG_INNER = logo_svg()

# サイトのサブタイトル。ヘッダーとフッターの社名の上に置くほか、
# 検索結果に出したいので <title>・説明文・構造化データにも回す。
SUBTITLE = SITE.get("subtitle") or "あらゆるモノのデータベース"


def e(s):
    return html.escape(str(s), quote=True)


# 目次だけは、折り返す位置をこちらで決める。iOSのSafariは
# word-break:auto-phrase を解さず、語の途中で改行してしまうため。
# 文節の切れ目に <wbr>（折り返してよい場所）を入れ、CSSの
# word-break:keep-all と組で「ここでしか折らない」形にする。
TOC_PARTICLE = r"(?:から|まで|より|は|が|を|に|へ|と|で|も|や|の)"
TOC_NEXT = r"[一-龥ァ-ヴA-Za-z0-9「（【]"


def e_wbr(text):
    """文節の切れ目に <wbr> を挟んでからエスケープする。"""
    t = str(text)
    marks = set()
    for m in re.finditer(r"[、。・）」]", t):
        marks.add(m.end())
    for m in re.finditer(TOC_PARTICLE + "(?=" + TOC_NEXT + ")", t):
        marks.add(m.end())
    # 1文字だけの断片を作らない。行頭・行末に1字が残ると、かえって読みにくい。
    points = [i for i in sorted(marks) if 2 <= i <= len(t) - 2]
    parts, prev = [], 0
    for i in points:
        parts.append(t[prev:i])
        prev = i
    parts.append(t[prev:])
    return "<wbr>".join(e(s) for s in parts if s)


def amazon_tagged(url):
    """AmazonのURLにアソシエイトIDを付ける。
       商品ページだけでなく、トップやセール会場のURLでも成果は計上されるので、
       Amazonへ送るリンクは1本残らずここを通す。
       すでに tag= が入っているものは触らない（手で貼った別IDを壊さない）。"""
    u = (url or "").strip()
    if not u or not ASSOC_TAG:
        return u
    if "amazon.co.jp" not in u and "amzn.to" not in u:
        return u
    if re.search(r"[?&]tag=", u):
        return u
    sep = "&" if "?" in u else "?"
    frag = ""
    if "#" in u:                       # #以降の前に足す
        u, frag = u.split("#", 1)
        frag = "#" + frag
    return f"{u}{sep}tag={ASSOC_TAG}{frag}"


# セール告知の日程は content/sales.json で管理する（site.json は自動コミット
# 対象外のため）。無ければ旧来の site.json の sales を使う。Amazonのリンク
# だけアソシエイトIDを付け、楽天・Yahoo!は公式ページへの通常リンクにする
# （楽天アフィリエイトの登録状況が未確認のため）。affiliate フラグは
# PR表記の要否をブラウザ側で判断するために付ける。
def _sale_items():
    try:
        data = json.load(io.open(os.path.join(ROOT, "content", "sales.json"),
                                 encoding="utf-8"))
        items = data.get("items", [])
    except (FileNotFoundError, ValueError):
        items = (SITE.get("sales") or {}).get("items", [])
    out = []
    for x in items:
        url = x.get("url", "")
        out.append(dict(x, url=amazon_tagged(url),
                        affiliate=bool(url) and "amazon.co.jp" in url))
    return out


SALES_JSON = html.escape(json.dumps(_sale_items(), ensure_ascii=False),
                         quote=True)


def amazon_link(a):
    """ASIN があればアソシエイトタグ付きリンクを組み立てる。
       無ければ手入力の amazon_url を使う（こちらにもタグを付ける）。

       どちらも無いときは空を返す。以前は Amazon のトップページへ
       送っていたが、商品を特定していないボタンは読者を目的の商品へ
       運べないうえ、記事で扱っている商品と行き先が一致しない。"""
    asin = (a.get("asin") or "").strip().upper()
    if asin:
        return amazon_tagged(f"https://www.amazon.co.jp/dp/{asin}")
    url = (a.get("amazon_url") or "").strip()
    return amazon_tagged(url) if url else ""


# 自動生成の絵の版番号。中身から作る。
# ファイル名は slug のままなので、これが無いと絵を作り直しても
# ブラウザとCDNが古いものを出し続ける（文字を入れたのに、文字の無い
# 絵が出続けていた）。main() が絵を作り直したあとに埋める。
AUTO_V = {}


def auto_svg(a, p=""):
    """自動生成の絵のパス。中身が変わったら版番号も変わる。"""
    slug = a["slug"] if isinstance(a, dict) else str(a)
    v = AUTO_V.get(slug)
    return p + f'assets/img/auto/{slug}.svg' + (f"?v={v}" if v else "")


def thumbnail_fallback(a, p=""):
    """外部商品画像が失敗したときの安全な代替画像。

    個別商品で別商品の自動生成画像を見せないため、まずカテゴリ画像を
    使う。特集記事だけは従来の自動生成画像を許可する。
    """
    slug = a["slug"] if isinstance(a, dict) else str(a)
    cat = a.get("category") if isinstance(a, dict) else ""
    cat_rel = CAT_IMAGE.get(cat, "")
    cat_img = os.path.join(ROOT, cat_rel) if cat_rel else ""
    if cat_img and os.path.exists(cat_img):
        return p + cat_rel
    if isinstance(a, dict) and a.get("category") == "feature" and os.path.exists(os.path.join(ROOT, "assets", "img", "auto", f"{slug}.svg")):
        return auto_svg(a, p)
    return p + "assets/img/og-default.jpg"


def auto_version(slug, path):
    """絵の中身から版番号を作る（8文字）。"""
    try:
        with open(path, "rb") as f:
            AUTO_V[slug] = hashlib.md5(f.read()).hexdigest()[:8]
    except OSError:
        pass


def visual_path(a, p):
    """アイキャッチのパスを返す。実写真が最優先、無ければ自動生成SVG。"""
    approved = approved_product_image(a)
    if approved:
        return approved, False
    return auto_svg(a, p), True


# 一覧タイルに出す写真の優先順。
#
#   Amazon … 一番きれいな公式写真が多いので本来は最優先。ただし
#            ライセンス契約 13(n) が「画像へのリンクの保存は最長24時間」と
#            しているため、HTMLに焼き込めない。ページを開いたときに
#            取りに行って差し替える形でしか出せないので、ここでは扱わない
#            （差し替えの入口だけ card_visual() が data 属性で用意する）。
#   楽天・Yahoo! … 保存期間の制限が無いので、URLをHTMLに焼き込んでよい。
#   自前の画像 … どれも無いときの受け皿。
SHOP_THUMB_ORDER = ("rakuten", "yahoo")


def shop_thumb(a):
    """一覧に出せる、モールの実物写真。無ければ空。"""
    # 特集・選び方・比較記事は個別商品を代表させない。カテゴリ画像を
    # ぼかしてタイトルを重ねた自動生成サムネイルを使う。
    if (a.get("category") == "feature" or a.get("feature_of")
            or kind_of(a) in ("guide", "roundup")):
        return "", ""
    official = str(a.get("official_product_image") or "").strip()
    if official.startswith("http"):
        return official, "official"
    imgs = a.get("shop_images") or {}
    verified = a.get("shop_images_verified") or {}
    for shop in SHOP_THUMB_ORDER:
        url = str(imgs.get(shop) or "").strip()
        # 明示的に取得不能と判定したURLだけを除外する。旧記事には検証記録を
        # 持たない既存の正常な商品画像が多数あるため、記録がないこと自体は
        # 画像なしとは扱わない。
        if url.startswith("http") and verified.get(shop) is not False:
            return shop_image_size(url, shop), shop
    return "", ""


def card_visual(a, p):
    """一覧タイル・一覧の行に出す写真を決める。

       返り値は (URL, モールの写真か, ショップ名)。

       出すのはモールの実物写真だけ。無いときは、記事名を入れた
       自動生成の絵にする。AIで作ったアイキャッチはここでは使わない。
       実物と違う物が並ぶため（「シック 替刃」の記事に、実物とは別の
       カミソリの絵が出ていた）。AIの絵は記事ページとOGPで使う。

       モールの写真は**切り取らない**。規約が改変を認めていないため、
       枠に対して余った部分は地の色で埋める（CSS の .is-shop）。"""
    url, shop = shop_thumb(a)
    if url:
        return url, True, shop
    return auto_svg(a, p), False, ""


def thumb_attrs(a, is_shop, shop):
    """一覧の写真の枠に付ける属性。

       data-shop … 焼き込んだ写真の出どころ（楽天・Yahoo!）。
       data-asin … Amazonの商品番号。assets/main.js がこれを見て、
                   ページを開いたときにAmazonの写真を取りに行き、
                   取れたら差し替える（Amazonを最優先にするため）。
                   Amazonの画像URLはHTMLに焼き込めない——ライセンス契約
                   13(n)が「画像へのリンクの保存は最長24時間」としているので、
                   何日も配信するファイルには書けない。取りに行く形なら
                   保存しないので、この制限に掛からない。"""
    out = ""
    if is_shop:
        out += f' data-shop="{e(shop)}"'
    asin = str(a.get("asin") or "").strip()
    if asin:
        out += f' data-asin="{e(asin)}"'
    return out

_FH_EMPH = re.compile(r"(\d+(?:製品|選|機種|本|点|種類?|台|つ))")


def feature_hero(a, p):
    """特集・まとめの記事ページの冒頭。一覧のサムネイル（tools/make_visual.py）
       と同じ見た目（ぼかしたカテゴリー画像＋紺の膜＋札＋白い題名＋黄色の数）を、
       画像ではなく本物の文字で組む（2026-09-29、ユーザー判断）。題名を画像に
       してしまうと <h1> が無くなり、検索エンジンにページの主題が伝わらない。
       背景の画像・札・分野名の選び方は build() のサムネイル作りとそろえる。"""
    cat, sub = a["category"], a.get("sub", "")
    if a.get("feature_of"):
        cat, _, sub = a["feature_of"].partition("/")
    # 季節特集などは thumb_label / thumb_photo で分野名と背景写真を
    # 記事ごとに指定できる（2026-12-12、ギフト特集）。指定が無ければ従来どおり。
    label = a.get("thumb_label") or SUB_LABEL.get((cat, sub)) or CAT_LABEL.get(cat, "")
    img = a.get("thumb_photo") or CAT_IMAGE.get(cat) or CAT_IMAGE.get("feature", "")
    bg = f' style="--fh-bg:url(\'{p}{e(img)}\')"' if img else ""

    def rich(t):
        return "".join(f'<span class="fh-em">{e(x)}</span>' if _FH_EMPH.fullmatch(x) else e(x)
                       for x in _FH_EMPH.split(t) if x)
    main, _, subt = a["title"].partition("｜")
    title = f'<span class="t-main">{rich(main.strip())}</span>'
    if subt.strip():
        title += f'<span class="t-sub">{rich(subt.strip())}</span>'
    kind = KIND_LABEL.get(kind_of(a), "")
    tag = f'<span class="fh-tag">{e(kind)}</span>' if kind else ""
    return (f'        <header class="feature-hero"{bg}>\n'
            f'          <p class="fh-meta">{tag}<span class="fh-cat">{e(label)}</span></p>\n'
            f'          <h1 class="article-title fh-title">{title}</h1>\n'
            f'          <p class="fh-foot" aria-hidden="true"><span class="fh-bar"></span>'
            f'<span class="fh-brand">MONOBASE</span></p>\n'
            f'        </header>\n')


def title_lines(t):
    """「主題｜補足」形式のタイトルを2段に分けて表示する。
       1行に詰めると読みにくいうえ、区切り記号が目立ちすぎるため。"""
    if "｜" in t:
        main, sub = t.split("｜", 1)
        return (f'<span class="t-main">{e(main.strip())}</span>'
                f'<span class="t-sub">{e(sub.strip())}</span>')
    return f'<span class="t-main">{e(t)}</span>'


def jp_date(iso):
    try:
        y, m, d = iso.split("-")
        return "%s年%s月%s日" % (y, int(m), int(d))
    except Exception:
        return iso


def jp_date_short(iso):
    """記事タイル下段用に、年を省いた「12月12日」を返す。"""
    try:
        _y, m, d = str(iso).split("-")
        return "%s月%s日" % (int(m), int(d))
    except Exception:
        return iso

# ============================================================ 共通パーツ
def public_url(url):
    """検索エンジンに知らせるURL。ホスティング側の作法に合わせて整える。
       Cloudflare Pages は /foo.html を /foo へ307でリダイレクトするため、
       canonical と sitemap にも拡張子なしの形を載せる。
       （サイト内のリンクは .html のままで問題なく開ける）"""
    if not SITE.get("hosting", {}).get("clean_urls", True):
        return url
    if url.endswith("/index.html"):
        return url[: -len("index.html")]
    if url.endswith(".html"):
        return url[: -len(".html")]
    return url


# ============================================================ 広告（AdSense）
# Googleが配るコードは書き換えない（規約）。こちらで決めるのは
#   ・読み込みタグを置く場所（<head>）
#   ・広告ユニットを差し込む位置
# の2つだけ。枠の周りに自前の器やラベルを付けるのは認められている。
def ads_on():
    return bool(ADS.get("enabled") and (ADS.get("client") or "").strip())


def ads_meta():
    """所有確認のメタタグ。審査中や広告を止めているあいだも出しておく。"""
    c = (ADS.get("client") or "").strip()
    return f'<meta name="google-adsense-account" content="{e(c)}">\n' if c else ""


def ads_head():
    """読み込みタグ。運営者の端末（localStorage の mb.notrack=1。head() の
       GA と同じ目印）では読み込まない。自分の表示・クリックは AdSense の
       無効なトラフィックになり、アカウント停止の理由になるため（2026-09-29）。
       所有確認は ads_meta() のメタタグと ads.txt が担うので、タグを
       JS から差し込む形にしても審査には影響しない。"""
    if not ads_on():
        return ""
    src = ("https://pagead2.googlesyndication.com/pagead/js/"
           f'adsbygoogle.js?client={ADS["client"].strip()}')
    return ('<script>(function () {\n'
            "  try { if (/[?&]preview=family(?:&|$)/.test(location.search)) sessionStorage.setItem('mb.family-preview', '1'); if (/[?&]preview=normal(?:&|$)/.test(location.search)) sessionStorage.removeItem('mb.family-preview'); if (localStorage.getItem('mb.notrack') === '1' || /[?&]preview=family(?:&|$)/.test(location.search) || sessionStorage.getItem('mb.family-preview') === '1') return; } catch (err) {}\n"
            "  var s = document.createElement('script');\n"
            f"  s.async = true; s.crossOrigin = 'anonymous'; s.src = {json.dumps(src)};\n"
            '  document.head.appendChild(s);\n'
            '})();</script>\n')


# ASPの広告コードの先頭。ここが出てきたら、次の広告の始まりとみなす。
PROMO_HEADS = re.compile(
    r'(?=<a[^>]+href="https?://(?:px\.a8\.net|ck\.jp\.ap\.valuecommerce\.com'
    r'|af\.moshimo\.com|rpx\.a8\.net))', re.I)


def split_codes(text):
    """広告コードのかたまりを、1件ずつに分ける。

       「---」だけの行があればそこで切る。無ければ、ASPのリンクの
       始まりを見て自動で切る。まとめてコピーしてきたものを、そのまま
       貼れるようにするため（計測用の1×1画像は、直前のコードに付く）。"""
    text = (text or "").strip()
    if not text:
        return []
    parts = [t.strip() for t in re.split(r"(?m)^\s*-{3,}\s*$", text) if t.strip()]
    if len(parts) > 1:
        return parts
    auto = [t.strip() for t in PROMO_HEADS.split(text) if t.strip()]
    return auto or [text]


def promo_ads(item):
    """枠に入っている広告を1件ずつ取り出す。
       新しい形は ads（1件ごとに広告主名と開始日を持つ）。
       古い形（html にコードを --- でつないだもの）も読めるようにしておく。"""
    ads = item.get("ads")
    if isinstance(ads, list) and ads:
        return [a for a in ads if (a.get("html") or "").strip()]
    return [{"html": c, "title": "", "date": ""}
            for c in split_codes(item.get("html") or "")]


def promo_title(ad):
    """広告の案件名を、人が読む見出しの形に整える。

       ASPの管理画面から持ってくる素材名は、そのままだと
         260914_Yahoo!ショッピング(ヤフー ショッピング)_300x250
       のようになっている。頭の登録日、末尾のバナー寸法、素材名の
       重複した読み仮名までホームに並んでいて、サイト全体が素人くさく
       見える一番の箇所になっていた（2026-09-27に指摘を受けて修正）。

       site.json の title を手で直す手もあるが、広告は入れ替わるので
       出すときに整える。元のコード（ad["html"]）には触れない（規約）。"""
    t = str(ad.get("title") or "").strip()
    t = re.sub(r"^\s*\d{6,8}[_\-]\s*", "", t)          # 頭の登録日
    # 末尾の寸法。同じ寸法の2枚目は「_336x280_2」のように番号が付く
    t = re.sub(r"[_\-]\s*\d{2,4}\s*[xX×]\s*\d{2,4}(?:\s*[_\-]\s*\d{1,4})?\s*$", "", t)
    # 「（定額報酬）」のような報酬の形は運営側の覚え書きで、読者に見せない
    t = re.sub(r"\s*[（(]\s*(?:定額|成果)報酬\s*[）)]", "", t)
    t = t.strip(" _-")
    # 末尾の丸括弧が、直前の語の読み仮名を繰り返しているだけのときは落とす。
    # 「Yahoo!ショッピング(ヤフー ショッピング)」→「Yahoo!ショッピング」。
    # 【】や中身のある補足（【フル・カスタマイズ可能】）は案件の説明なので残す。
    m = re.search(r"[（(]([^（()）]*)[）)]\s*$", t)
    if m and re.fullmatch(r"[ぁ-んァ-ヶー\s　・]+", m.group(1) or ""):
        head = t[:m.start()].strip()
        if len(head) >= 4:
            t = head
    return t


def promo_card(ad, label):
    """広告1件ぶんの中身。関連記事のタイルと同じ並びにする。
         写真の位置  … バナー
         日付の位置  … 案件の開始日
         分野の位置  … 「PR」（広告であることを必ず示す）
         見出しの位置… 案件名
       バナーのコードには手を触れず、そのまま写真の位置に入れる。"""
    title = e(promo_title(ad))
    return (f'<span class="card-thumb">{ad["html"]}</span>'
            f'<span class="card-meta">'
            f'<span class="card-cat">{label}</span></span>'
            f'<span class="card-title">{title}</span>'
            # 関連記事のタイルには、この下に一言（.card-note）が2行ぶん入る。
            # 広告には出す文がないので、場所だけ取ってタイルの高さをそろえる。
            f'<span class="card-note" aria-hidden="true"></span>')


def promo_row(ad, label):
    """広告1件ぶんの中身を、横長タイル（.row-item）の並びで作る。
       新着・ランキングの一覧は縦の3列ではなく横長の行なので、
       記事の行と同じ「写真／日付＋PR／見出し」の形にそろえる。

       記事の行にある札（New の .card-flags、順位の .row-no）は入れない。
       広告に「New」や順位が付くと、記事の並びと見分けが付かなくなるため。
       PR の表示は残す（広告であることは必ず示す：規約）。"""
    title = e(promo_title(ad))
    return (f'<span class="thumb">{ad["html"]}</span>'
            f'<span class="row-body">'
            f'<span class="row-meta">'
            f'<span class="row-cat">{label}</span></span>'
            f'<h3>{title}</h3>'
            # 記事の行には見出しの下に一言（<p>）が入る。広告には出す文が
            # 無いので、場所だけ取って行の高さをそろえる。
            f'<p aria-hidden="true"></p></span>')


def promo_row_slot(cls=""):
    """新着・ランキングの一覧の最後に置く広告。記事の行と同じ形で並べる。

       出す広告は「一覧の最後（list_end）」に指定されたものを使う。
       まだ指定が無ければ、タイル用の広告全部から選ぶ（枠が空のまま
       になるより、出せるものを出す。promo_slot と同じ考え方）。

       差し込み・入れ替え・読めなかったときの引っ込めは、記事下のタイルと
       同じ仕組み（assets/main.js）がそのまま働く。そのために
       .promo-group / .promo-slot / template.promo-item の組みは変えない。"""
    tiles = [x for x in (PROMOS.get("items") or [])
             if str(x.get("kind") or "tile") == "tile" and promo_ads(x)]
    items = [x for x in tiles if str(x.get("where") or "") == "list_end"]
    if not items:
        items = tiles
    if not items:
        return ""

    label = e(str(PROMOS.get("label") or "PR"))
    cards = [promo_row(a, label) for x in items for a in promo_ads(x)]
    show = min(PROMO_COUNT, len(cards))
    c = f" {cls}" if cls else ""
    if len(cards) <= show:
        slots = "".join(
            f'          <div class="row-item promo-slot promo-row">'
            f'<div class="promo-body">{t}</div></div>\n'
            for t in cards[:show])
        tpl, rot = "", ""
    else:
        slots = "".join('          <div class="row-item promo-slot promo-row">'
                        '<div class="promo-body"></div></div>\n'
                        for _ in range(show))
        tpl = "".join(f'        <template class="promo-item">{t}</template>\n'
                      for t in cards)
        rot = ' data-rotate="1"'
        # JavaScriptが動かないときは、先頭から順に出す
        tpl += ('        <noscript>' + "".join(
            f'<div class="row-item promo-slot promo-row">'
            f'<div class="promo-body">{t}</div></div>'
            for t in cards[:show]) + '</noscript>\n')
    return (f'      <aside class="promo-group is-rows{c}"{rot} aria-label="広告">\n'
            f'        <div class="row-list">\n{slots}        </div>\n'
            + tpl +
            f'      </aside>\n')


def home_feat_ad(where, n=1, slot="", extra_cls=""):
    """ホームの「新着記事」「ランキング」の横に置くバナー枠。

       幅の広いPC（.home-featwrap が横並びになる幅）でしか出さないので、
       記事タイルの見出し等は持たせず、バナーとPR表記だけの軽い箱にする
       （スマホでは assets/style-v2.css 側で display:none にする）。

       新着・ランキングは記事タイルが3列×2行（2段ぶん）の高さがあるので、
       正方形寄りのバナーを縦に2本（n=2）並べたほうが、1本の縦長
       バナーより高さが揃う。ピックアップ・PRは1行しか無いので1本
       （n=1）のまま。

       割り当てを複数（nより多く）しておけば、ビルドのたびに選び直す。
       それだけだと「同じビルドの間はずっと同じ」ままなので、候補を
       すべてJSONで埋め込んでおき、閲覧時にJS（main.js）が毎回
       ランダムに選び直して差し替える。ここでの出力はJS無効時の
       フォールバック・初期表示用。"""
    items = [x for x in (PROMOS.get("items") or [])
             if str(x.get("where") or "") == where]
    ads = [a for x in items for a in promo_ads(x)]
    if not ads:
        return ""
    label = e(str(PROMOS.get("label") or "PR"))
    random.shuffle(ads)
    picks = ads[:n] if len(ads) >= n else [random.choice(ads) for _ in range(n)]

    def item_html(html_):
        return (f'<span class="home-feat-ad-item">'
                f'<span class="home-feat-ad-item-media">{html_}</span>'
                f'<span class="home-feat-ad-item-label">{label}</span>'
                f'</span>')

    # PR表記は枠の上ではなく、バナー1本ずつの下に付ける
    # （記事タイルと同じく、それぞれが独立した1枚として見えるように）
    banners = "".join(item_html(a["html"]) for a in picks)
    # 2本以上のときは、記事タイルの上端に揃えられるよう、バナーだけを
    # 別の入れ物にまとめる
    cls = "home-feat-ad is-double" if len(picks) >= 2 else "home-feat-ad"
    if extra_cls:
        cls += f" {extra_cls}"
    body = (f'<span class="home-feat-ad-items">{banners}</span>'
            if len(picks) >= 2 else banners)
    uid = f"home-feat-ad-{where}{slot}"
    # 候補をまるごとJSONで埋め込む。</script を含みうるHTMLなので
    # スクリプト終了タグとして解釈されないようにエスケープする
    pool_json = (json.dumps([a["html"] for a in ads], ensure_ascii=False)
                 .replace("</", "<\\/"))
    return (f'<aside class="{cls}" aria-label="広告" id="{uid}" '
            f'data-ad-n="{len(picks)}" data-ad-label="{label}">{body}</aside>'
            f'<script type="application/json" class="home-feat-ad-pool" '
            f'data-for="{uid}">{pool_json}</script>')


def promo_band(where="top"):
    """横長バナーを、1本の帯として出す枠。

       横長は関連記事のタイルに入れると、写真の位置で潰れて読めなくなる。
       横幅を使えるホームの区画に、1本だけ置く。

       PCとスマホで入るバナーの大きさが違うので、両方を候補として持たせ、
       画面の幅に合うものを assets/main.js が1つ選ぶ。選ばれなかったものは
       <template> の中に残るため、画像も計測用の画像も読み込まれない
       （両方を置いて隠す作りにすると、表示回数が2倍に水増しされる）。"""
    items = [x for x in (PROMOS.get("items") or [])
             if str(x.get("where") or "") == where
             and str(x.get("kind") or "") == "wide" and promo_ads(x)]
    if not items:
        return ""
    label = e(str(PROMOS.get("label") or "PR"))
    ads = [a for x in items for a in promo_ads(x)]

    def width(ad):
        m = re.match(r"(\d+)x", str(ad.get("size") or ""))
        return int(m.group(1)) if m else 0

    # 幅400px以上はPC向け（728x90・468x60）。それ未満はスマホ向け（320x50）。
    tpl = ""
    for a in ads:
        w = width(a)
        if not w:
            continue
        for_sp = "sp" if w < 400 else "pc"
        tpl += (f'        <template class="promo-item" data-for="{for_sp}">'
                f'{a["html"]}</template>\n')
    if not tpl:
        return ""
    return ('      <aside class="promo-band-ad" data-rotate="1" aria-label="広告">\n'
            f'        <span class="ad-label">{label}</span>\n'
            '        <div class="promo-body"></div>\n'
            + tpl +
            '      </aside>\n')


def promo_slot(where, cat="", cls="", count=0):
    """ASP（A8.net・バリューコマースなど）で取得した広告リンクを置く枠。
       配られたコードは書き換えず、そのまま流し込む（規約）。
       決めるのは「どこに出すか」と「どのカテゴリーの記事に出すか」だけ。

       関連記事と同じ3列で、3件ならべる。表示のたびに選び直すが、
       同じ広告が2つ並ばないように、重複なしで選ぶ（assets/main.js）。
       選ばれなかったものは <template> の中に置いたままなので、画像も
       計測用の画像も読み込まれない（表示回数が水増しされない）。

       記事のカテゴリーに合う案件があれば、その中から選ぶ。無ければ
       出せるもの全部から選ぶ。関係のない広告になるが、枠が空いたまま
       になるよりはよい（合う案件が増えれば自然にそちらへ寄る）。
       cats が空の案件は、どのカテゴリーの記事にも出る。"""
    def card_ad(ad):
        """カード列では縦長バナーを使わない。"""
        size = str(ad.get("size") or "")
        m = re.match(r"^(\d+)x(\d+)$", size)
        if not m:
            m = re.search(r'width=["\'](\d+)["\'][^>]*height=["\'](\d+)["\']',
                          str(ad.get("html") or ""), re.I)
        if not m:
            return True
        w, h = int(m.group(1)), int(m.group(2))
        return w <= 0 or h / w <= 1.5

    items = [x for x in (PROMOS.get("items") or [])
             if str(x.get("where") or "") == where and promo_ads(x)]
    # 記事下は関連記事と同じタイルの形なので、四角いバナーだけを入れる。
    # 横長バナーは写真の位置に入れるとスマホで文字が読めず、テキストだけの
    # ものは写真の位置が空く。どちらも site.json には取ってあるので、
    # 出す場所が決まったら where を変えれば使える。
    if where == "article_end":
        items = [x for x in items if str(x.get("kind") or "tile") == "tile"]
    if where == "list_end":
        items = [x for x in items if all(card_ad(a) for a in promo_ads(x))]
    if cat:
        fit = [x for x in items
               if not x.get("cats") or cat in (x.get("cats") or [])]
        # 合う案件で3枚そろうならそれだけを使う。足りない（0件を含む）ときは
        # 出せるもの全部から選ぶ。関係のない広告になるが、枠が欠けたまま
        # 並ぶよりはよい
        if sum(len(promo_ads(x)) for x in fit) >= PROMO_COUNT:
            items = fit
    if not items:
        return ""

    # 枠は1つ。合う案件が複数の枠に分かれていても、広告はひとまとめにして
    # そこから3件を選ぶ。枠ごとに3件ずつ並べると、広告だらけになるため。
    label = e(str(PROMOS.get("label") or "PR"))
    cards = [promo_card(a, label) for x in items for a in promo_ads(x)]
    # count を渡すと、その枠だけ並べる数を変えられる（ホームのPR区画は
    # 記事の並びと同じ5列にそろえたいので5枚）。渡さなければ既定の3枚。
    want = count or PROMO_COUNT
    # その場所（where）に割り当てた案件だけでは数がそろわないときは、
    # 割り当ての無いタイルから足す。ホームのPR区画は5枚ぶんの枠がある
    # のに list_end の割り当てが4件しかなく、1枠ぶん短い行になって
    # いた（2026-09-28、ユーザー指摘）。ここまでの絞り込み（where・
    # カテゴリー）と同じ考え方で、枠が欠けたまま並ぶよりはよい。
    if len(cards) < want:
        used = {id(x) for x in items}
        rest = [x for x in (PROMOS.get("items") or [])
                if id(x) not in used and promo_ads(x)
                and str(x.get("kind") or "tile") == "tile"
                and (where != "list_end" or all(card_ad(a) for a in promo_ads(x)))]
        seen = set(cards)
        for x in rest:
            for a in promo_ads(x):
                t = promo_card(a, label)
                if t not in seen:
                    seen.add(t)
                    cards.append(t)
    show = min(want, len(cards))
    c = f" {cls}" if cls else ""
    if len(cards) <= show:
        # 選びようがないので、そのまま並べる
        slots = "".join(
            f'          <div class="card promo-slot">'
            f'<div class="promo-body">{t}</div></div>\n'
            for t in cards[:show])
        tpl, rot = "", ""
    else:
        slots = "".join('          <div class="card promo-slot">'
                        '<div class="promo-body"></div></div>\n'
                        for _ in range(show))
        tpl = "".join(f'        <template class="promo-item">{t}</template>\n'
                      for t in cards)
        rot = ' data-rotate="1"'
        # JavaScriptが動かないときは、先頭から順に出す
        tpl += ('        <noscript>' + "".join(
            f'<div class="card promo-slot"><div class="promo-body">{t}</div></div>'
            for t in cards[:show]) + '</noscript>\n')
    return (f'      <aside class="promo-group{c}"{rot} aria-label="広告">\n'
            f'        <div class="card-grid is-3">\n{slots}        </div>\n'
            + tpl +
            f'      </aside>\n')


def promo_mid(cat):
    """長い記事だけ、口コミ欄のあとに挟む横長バナー1本。
       article_end と同じ「カテゴリーに合えばそちらを優先」だが、
       枠は1つだけなので3件そろわなくても出す。"""
    items = [x for x in (PROMOS.get("items") or [])
             if str(x.get("where") or "") == "article_mid" and promo_ads(x)]
    if cat:
        fit = [x for x in items if not x.get("cats") or cat in (x.get("cats") or [])]
        if fit:
            items = fit
    if not items:
        return ""
    label = e(str(PROMOS.get("label") or "PR"))
    ad = [a for x in items for a in promo_ads(x)][0]
    return (f'          <aside class="promo-mid" aria-label="広告">'
            f'<span class="promo-mid-label">{label}</span>{ad["html"]}</aside>\n')


def promo_mid2(cat):
    """記事の前半（生活シーンの直後）に挟む横長バナー1本。
       promo_mid（口コミ後）と同じ形だが、where を分けて別の案件が出る
       ようにしてある。"""
    items = [x for x in (PROMOS.get("items") or [])
             if str(x.get("where") or "") == "article_mid2" and promo_ads(x)]
    if cat:
        fit = [x for x in items if not x.get("cats") or cat in (x.get("cats") or [])]
        if fit:
            items = fit
    if not items:
        return ""
    label = e(str(PROMOS.get("label") or "PR"))
    ad = [a for x in items for a in promo_ads(x)][0]
    return (f'          <aside class="promo-mid" aria-label="広告">'
            f'<span class="promo-mid-label">{label}</span>{ad["html"]}</aside>\n')


def promo_side(slug):
    """記事ページの、幅の広いPCだけに出る縦長バナー。左右に3本ずつ。

       本文（.article-page）は900px、サイドバーが300px、器は1620pxまで
       広げてあるので、左右に150pxずつの余白が残る。そこへ幅120の
       縦長バナーを縦に3本ずつ積む（2026-09-28にユーザー判断で1本→3本。
       幅が変わると本文・サイドバーの幅の計算がずれるので、
       **幅120の素材だけ**を使う。assets/style-v2.css の 3.9 節と
       CLAUDE.md の「記事ページの横幅」を参照）。

       where=article_side に割り当てた素材が足りないので、幅120の
       縦長素材なら割り当ての無いものからも足す（promo_slot と同じ
       考え方）。記事ごとに開始位置をずらし、左右で同じ広告が並ばない
       よう互い違いに配る。"""
    def tall(a):
        # size は "120x600" の形。幅が違う素材を混ぜると列の幅が変わる。
        try:
            w, h = [int(v) for v in str(a.get("size") or "").split("x")]
        except ValueError:
            return False
        return w <= 130 and h >= 240

    tiles = [x for x in (PROMOS.get("items") or []) if promo_ads(x)]
    ads, seen = [], set()
    # 記事横に割り当てた素材を先に、足りないぶんを残りから
    for pref in (True, False):
        for x in tiles:
            if (str(x.get("where") or "") == "article_side") != pref:
                continue
            for a in promo_ads(x):
                if tall(a) and a["html"] not in seen:
                    seen.add(a["html"])
                    ads.append(a)
    if not ads:
        return ""

    per = min(3, max(1, len(ads) // 2)) if len(ads) > 1 else 1
    i = sum(map(ord, slug)) % len(ads)
    label = e(str(PROMOS.get("label") or "PR"))

    def column(side, picks):
        inner = "".join(
            f'<span class="article-side-ad-one">'
            f'<span class="article-side-ad-label">{label}</span>{a["html"]}'
            f'</span>'
            for a in picks)
        return (f'    <aside class="article-side-ad is-{side}" aria-label="広告">'
                f'<span class="article-side-ad-inner">{inner}</span></aside>\n')

    left  = [ads[(i + 2 * n) % len(ads)] for n in range(per)]
    right = [ads[(i + 2 * n + 1) % len(ads)] for n in range(per)]
    out = column("left", left)
    if len(ads) > 1:
        out += column("right", right)
    return out


def ad_slot(name, cls=""):
    """広告ユニット1枠。mode=auto のときは何も置かない
       （どこに出すかはGoogle側が決めるため）。
       枠の高さをあらかじめ空けておき、読み込みで文章が飛ばないようにする。

       広告ユニットの種類（ディスプレイ／インフィード／記事内）によって
       Google が発行するコードの属性が変わるので、content/site.json の
       ads.slots[name] にその種類ぶんの情報（id・format・layout・
       layout_key）を持たせ、ここで組み立てる。古い形（文字列だけ）が
       残っていても空扱いにする。"""
    if not ads_on() or str(ADS.get("mode", "manual")) != "manual":
        return ""
    conf = (ADS.get("slots") or {}).get(name)
    if not isinstance(conf, dict):
        return ""
    slot = str(conf.get("id") or "").strip()
    if not slot:
        return ""
    label = e(str(ADS.get("label") or "スポンサーリンク"))
    c = f" {cls}" if cls else ""

    attrs = [f'data-ad-client="{e(ADS["client"].strip())}"',
             f'data-ad-slot="{e(slot)}"']
    fmt = str(conf.get("format") or "auto").strip()
    attrs.append(f'data-ad-format="{e(fmt)}"')
    if conf.get("responsive"):
        attrs.append('data-full-width-responsive="true"')
    if conf.get("layout"):
        attrs.append(f'data-ad-layout="{e(str(conf["layout"]))}"')
    if conf.get("layout_key"):
        attrs.append(f'data-ad-layout-key="{e(str(conf["layout_key"]))}"')
    attrs_html = "\n               ".join(attrs)

    return (f'        <aside class="ad-slot{c}" aria-label="広告">\n'
            f'          <span class="ad-label">{label}</span>\n'
            f'          <ins class="adsbygoogle" style="display:block"\n'
            f'               {attrs_html}></ins>\n'
            f'          <script>(adsbygoogle = window.adsbygoogle || []).push({{}});</script>\n'
            f'        </aside>\n')


def og_image(img):
    """OGP画像の絶対URL。SNSと検索結果のカードに出る絵。
       相対パスのままだと読まれないので、必ず絶対URLにする。
       自動生成のSVGは多くのSNSが解釈しないため、実画像があるときだけ出す。"""
    u = (img or "").strip()
    if not u or u.endswith(".svg"):
        return ""
    if u.startswith("http"):
        return u
    return f'{BASE_URL}/{u.lstrip("./")}'


def head(title, desc, current, p, canonical, extra="", body_class="", image="",
         noindex=False):
    """p = ルートへの相対プレフィックス（"./" または "../"）"""
    ga = ""
    if GA:
        # 運営者自身の閲覧は送らない（2026-09-29）。GA4 の「内部トラフィック」は
        # IP で決めるため、回線が変わると漏れ、スマホからの確認も拾ってしまう。
        # 代わりに端末に目印（localStorage の mb.notrack）を持たせる。
        # 管理画面を開くと付き（assets/admin.js）、?notrack=1 / 0 でも切り替わる。
        # 本番以外（ローカルのスクショ確認など）からも送らない。数字が
        # 閲覧数ランキングと index 判定（INDEX_MIN_VIEWS）に使われるため。
        host = re.sub(r"^https?://", "", BASE_URL).split("/")[0]
        ga = f'''<script>
  (function () {{
    var off = location.hostname !== '{host}';
    try {{
      var q = /[?&]notrack=([01])/.exec(location.search);
      if (q) localStorage.setItem('mb.notrack', q[1]);
      if (/[?&]preview=family(?:&|$)/.test(location.search)) sessionStorage.setItem('mb.family-preview', '1');
      if (/[?&]preview=normal(?:&|$)/.test(location.search)) sessionStorage.removeItem('mb.family-preview');
      if (localStorage.getItem('mb.notrack') === '1' || /[?&]preview=family(?:&|$)/.test(location.search) || sessionStorage.getItem('mb.family-preview') === '1') off = true;
    }} catch (err) {{}}
    if (off) window['ga-disable-{e(GA)}'] = true;
  }})();
</script>
<script async src="https://www.googletagmanager.com/gtag/js?id={e(GA)}"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());
  gtag('config', '{e(GA)}');
</script>
'''
    gsc = f'<meta name="google-site-verification" content="{e(GSC)}">\n' if GSC else ""
    bing = f'<meta name="msvalidate.01" content="{e(BING)}">\n' if BING else ""
    # 検索結果のページは検索エンジンに載せない。中身が毎回変わるうえ、
    # 「検索結果の検索結果」はGoogleが載せない方針のため、
    # クロールの予算を記事のほうへ回す。
    # AI検索・Discover等が本文と大きな画像を使えるよう、索引対象では
    # スニペット／画像プレビューを制限しないことを明示する。
    # nosnippet / noarchive / 小さい max-snippet は付けない。
    norobots = ('<meta name="robots" content="noindex,follow">\n'
                if noindex else
                '<meta name="robots" content="index,follow,'
                'max-snippet:-1,max-image-preview:large,'
                'max-video-preview:-1">\n')
    oi = og_image(image) or f"{BASE_URL}/assets/img/og-default.jpg"
    ogimg = ""
    if oi:
        ogimg = (f'<meta property="og:image" content="{e(oi)}">\n'
                 f'<meta property="og:image:width" content="1200">\n'
                 f'<meta property="og:image:height" content="630">\n'
                 f'<meta name="twitter:image" content="{e(oi)}">\n')
    bodycls = f' class="{e(body_class)}"' if body_class else ""
    rank_data = rank_json(p)
    return f'''<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<link rel="canonical" href="{e(public_url(canonical))}">
<link rel="alternate" type="application/rss+xml" title="{e(NAME)}" href="{BASE_URL}/feed.xml">
<link rel="icon" href="{p}assets/img/favicon.svg" type="image/svg+xml">
<link rel="icon" href="{p}assets/img/favicon-32.png" sizes="32x32" type="image/png">
<link rel="apple-touch-icon" sizes="180x180" href="{p}assets/img/apple-touch-icon.png">\n<link rel="apple-touch-icon-precomposed" sizes="180x180" href="{p}assets/img/apple-touch-icon.png">
{gsc}{bing}{norobots}{ads_meta()}<meta property="og:type" content="website">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:site_name" content="{e(NAME)}">
<meta property="og:url" content="{e(public_url(canonical))}">
{ogimg}<meta name="twitter:card" content="summary_large_image">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
{FONT_LINKS}<link rel="stylesheet" href="{p}assets/style-v2.min.css?v={ASSET_V}">
{extra}{ga}{ads_head()}</head>
<body data-cat="{current}"{bodycls} data-rank='{rank_data}'>
'''

# 日本語のWebフォントは、1つの太さが約120個のサブセットに分かれる。
# 太さを増やすほど @font-face の数が増え、その CSS を読み終わるまで
# 画面が出ない（レンダリング遮断）。そこで、
#   ・使う太さを 400 と 700 だけに絞る（900/500 は数か所しか使っていない）
#   ・media="print" で読み、読み終わってから all に変える
#     → 先に端末標準の日本語書体（ヒラギノ／BIZ UD／Meiryo）で表示され、
#       あとから Noto Sans JP に差し替わる。待たされない。
FONT_CSS_URL = ("https://fonts.googleapis.com/css2"
                "?family=Noto+Sans+JP:wght@400;700&display=swap")

# ヘッダーのサイト名だけに使うドット絵フォント。
# 書体まるごとだと @font-face が123個に増えるが、text= で
# 使う文字だけを頼めば @font-face 1個・フォント本体も約1KBで済む。
# ここはサイト名の文字数ぶんしか要らないので、その形にする。
DOT_FONT_CSS_URL = ("https://fonts.googleapis.com/css2?family=DotGothic16"
                    "&text=" + urllib.parse.quote("".join(sorted(set(NAME))))
                    + "&display=swap")

# preload は付けない。直後の stylesheet と同じ URL の二重指定になるため
# （2026-12-11 集客改善の技術微修正）。フォント指定・非同期読み込み
# （media="print" → onload で all）は従来どおり。DotGothic16 側は
# text= でサイト名の文字だけに絞っているため、Noto Sans JP と
# 1リクエストに統合すると text= が両書体に効いて本文フォントが
# 欠ける。統合はしない。
FONT_LINKS = (
    f'<link rel="stylesheet" href="{FONT_CSS_URL}" media="print" '
    f'onload="this.media=\'all\';this.onload=null">\n'
    f'<noscript><link rel="stylesheet" href="{FONT_CSS_URL}"></noscript>\n'
    f'<link rel="stylesheet" href="{DOT_FONT_CSS_URL}" media="print" '
    f'onload="this.media=\'all\';this.onload=null">\n')


def cat_tree(p, current="", current_sub="", idp="nav"):
    """カテゴリーとサブカテゴリーの一覧（PCの左サイド／スマホのメニューで共用）。
       記事のあるサブカテゴリーだけリンクにし、0件のものは件数付きの
       ただの文字として出す。中身のないページを作らないため。"""
    out = []
    for c in CATS:
        n = len([a for a in PUBLISHED if listed_in(a, c["key"])])
        open_ = " open" if c["key"] == current else ""
        subs = ""
        for sc in c.get("sub", []):
            m = len([a for a in PUBLISHED
                     if listed_in(a, c["key"], sc["key"])])
            cur = ' class="is-current"' if (c["key"] == current and sc["key"] == current_sub) else ""
            if m:
                subs += (f'            <li><a href="{p}category-{c["key"]}-{sc["key"]}.html"{cur}>'
                         f'{e(sc["label"])}<span class="tree-num">{m}</span></a></li>\n')
            else:
                subs += (f'            <li><span class="tree-empty">{e(sc["label"])}'
                         f'<span class="tree-num">0</span></span></li>\n')
        out.append(
            f'      <li class="tree-item">\n'
            f'        <details{open_}>\n'
            f'          <summary>\n'
            f'            {icon(c["key"], "tree-icon")}\n'
            f'            <span class="tree-cat">{e(c["label"])}</span>\n'
            f'            <span class="tree-num">{n}</span>\n'
            f'          </summary>\n'
            f'          <ul class="tree-subs">\n'
            f'            <li><a class="tree-all" href="{p}category-{c["key"]}.html">'
            f'{e(c["label"])}の記事をすべて見る</a></li>\n'
            f'{subs}          </ul>\n'
            f'        </details>\n'
            f'      </li>\n')
    return ('    <ul class="cat-tree" id="' + idp + 'CatTree">\n'
            + "".join(out) + '    </ul>\n')


def today_panel(cls=""):
    """日替わりで1本だけ出すミニウィジェット。
       よく見ているジャンルから、その日の分を選ぶ（中身は assets/main.js）。"""
    return (f'    <section class="today-box {cls}" hidden>\n'
            f'      <p class="today-heading">本日のお勧めのモノ</p>\n'
            f'      <a class="today-card" href="#">\n'
            f'        <span class="today-thumb"><img src="" alt="" width="1200" height="600"></span>\n'
            f'        <span class="today-body">\n'
            f'          <span class="today-head">\n'
            f'            <span class="today-title"></span>\n'
            f'            <span class="today-cat cat-badge"></span>\n'
            f'          </span>\n'
            f'          <span class="today-rating" hidden></span>\n'
            f'          <span class="today-catch"></span>\n'
            f'        </span>\n'
            f'      </a>\n'
            f'    </section>\n')


RANK_PERIODS = (("day", "日間"), ("week", "週間"), ("month", "月間"))
RANK_DEFAULT_PERIOD = "week"     # ホームのランキングと同じ期間を既定にする


def rank_tabs():
    """日間・週間・月間の切り替え。並べ替えは assets/main.js が行う。
       JSが動かない場合でも、下の一覧は既定（週間）で出る。"""
    btns = ""
    for key, label in RANK_PERIODS:
        on = key == RANK_DEFAULT_PERIOD
        btns += ('        <button type="button" class="rank-tab'
                 + (" is-on" if on else "")
                 + f'" role="tab" data-period="{key}"'
                 + f' aria-selected="{"true" if on else "false"}"'
                 + ("" if on else ' tabindex="-1"')
                 + f'>{label}</button>\n')
    return ('      <div class="rank-tabs" role="tablist"'
            ' aria-label="ランキングの集計期間">\n' + btns + '      </div>\n')


def rank_panel(p, limit=10, extra="", tabs=False):
    """アクセスランキングの枠。中身は assets/main.js が入れる。
       サイト全体の実データ（content/ranking.json）があればそれを、
       無ければ閲覧者自身の端末に記録された閲覧回数で並べる。

       tabs=True で、一覧の上に日間・週間・月間の切り替えを置く。

       extra は一覧の後ろに続けて置くもの（広告）。この枠の中に入れないと、
       .rank-box の max-width と土台の余白が効かず、広告の行だけ横に
       広がってしまう。なお .rank-list は assets/main.js が中身を
       丸ごと書き換えるので、そこには入れられない。"""
    return (f'    <section class="rank-box" data-rank-limit="{limit}"'
            f' data-rank-period="{RANK_DEFAULT_PERIOD}">\n'
            + (rank_tabs() if tabs else "")
            + f'      <div class="row-list rank-list"></div>\n'
            f'{extra}'
            f'      <p class="rank-note"></p>\n'
            f'    </section>\n')


def latest_panel(p, limit=5):
    """PCサイドの「新着記事」の枠。ランキングのページでは、右に同じ
       ランキングをもう一度出しても手がかりにならないので、
       代わりに新しい記事を出して次の行き先にする。
       見た目は ACCESS RANKING と同じ rank-box にそろえる。"""
    items = [a for a in PUBLISHED if not is_feature_article(a)]
    items = sorted(items, key=lambda a: a.get("date", ""), reverse=True)[:limit]
    if not items:
        return ""
    return ('    <section class="rank-box">\n'
            '      <p class="rank-heading">LATEST ARTICLES</p>\n'
            + article_rows(items, p, badge_on_thumb=True) +
            '    </section>\n')


def tab_bar(p, current="", current_sub=""):
    """スマホ用の固定タブ。横スクロールさせず4つに絞る。
       CATEGORIES はページ遷移せず、その場でカテゴリー一覧を開く。"""
    def cur(flag):
        return ' class="is-current"' if flag else ""
    is_all = current == "all"
    return (
        '<nav class="tab-bar" aria-label="表示の切り替え">\n'
        '  <div class="container">\n'
        f'    <a href="{p}index.html"{cur(is_all)}>{icon("all", "tab-icon")}<span>ALL</span></a>\n'
        f'    <a href="{p}new.html"{cur(current == "new")}>{icon("new", "tab-icon")}<span>NEW</span></a>\n'
        f'    <a href="{p}ranking.html"{cur(current == "ranking")}>{icon("rank", "tab-icon")}<span>RANKING</span></a>\n'
        f'    <a href="{p}search.html"{cur(current == "search")}>{icon("search", "tab-icon")}<span>SEARCH</span></a>\n'
        '    <button type="button" id="tabCats" aria-expanded="false" aria-controls="catPanel">'
        f'{icon("cats", "tab-icon")}<span>CATEGORIES</span></button>\n'
        '  </div>\n'
        '</nav>\n'
        '<div class="cat-panel" id="catPanel" hidden>\n'
        '  <div class="container">\n'
        + cat_tree(p, current, current_sub, "panel") +
        '  </div>\n'
        '</div>\n')


# 検索結果に出す発行元のロゴ。Googleは Article の publisher に
# ImageObject のロゴを求める。無いと構造化データの警告が出る。
def publisher_ld():
    return {"@type": "Organization", "name": NAME, "url": BASE_URL,
            "logo": {"@type": "ImageObject",
                     "url": f"{BASE_URL}/assets/img/apple-touch-icon.png",
                     "width": 180, "height": 180}}


def breadcrumb_ld(items):
    """パンくずの構造化データ。items = [(ラベル, 絶対URL), ...]
       画面のパンくずと同じ並びを、検索エンジンにも読める形で渡す。"""
    items = [(t, u) for t, u in items if t]
    if len(items) < 2:
        return ""
    ld = {
        "@context": "https://schema.org", "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i, "name": t, "item": public_url(u)}
            for i, (t, u) in enumerate(items, start=1)
        ],
    }
    return ('<script type="application/ld+json">'
            + json.dumps(ld, ensure_ascii=False) + '</script>\n')


def crumb_bar(items):
    """カテゴリーナビの下に置くパンくず。items = [(ラベル, URL or None), ...]
       トップページ以外では常に出す。現在地が分かるようにするため。"""
    if not items:
        return ""
    parts = []
    for i, (label, url) in enumerate(items):
        if i:
            parts.append('<span class="crumb-sep" aria-hidden="true">›</span>')
        if url:
            parts.append(f'<a href="{url}">{e(label)}</a>')
        else:
            parts.append(f'<span aria-current="page">{e(label)}</span>')
    return f'''<nav class="crumb-bar" aria-label="現在の位置">
  <div class="container">{"".join(parts)}</div>
</nav>
'''


ICON_SPRITE = ""
try:
    ICON_SPRITE = io.open(os.path.join(ROOT, "assets", "img", "cat-icons.svg"),
                          encoding="utf-8").read().strip()
except FileNotFoundError:
    pass


def icon(key, cls="cat-icon"):
    """カテゴリーのドット絵アイコン。スプライトの symbol を参照する。"""
    return (f'<svg class="{cls}" aria-hidden="true" focusable="false">'
            f'<use href="#i-{key}"></use></svg>')


def cat_nav_item(c, p, cls=""):
    """PCのカテゴリー一覧の1件。サブカテゴリーがあるものは、
       押すとその場で開くパネルを一緒に持たせる（画面は移動しない）。
       JavaScriptが動かない環境では、そのままカテゴリーページへ進む。"""
    a = f' class="{cls}"' if cls else ""
    subs = [sc for sc in c.get("sub", [])
            if any(x["category"] == c["key"] and x.get("sub") == sc["key"]
                   for x in PUBLISHED)]
    link = (f'<a href="{p}category-{c["key"]}.html"{a}>'
            f'{icon(c["key"])}<span class="cat-nav-label">{e(c["label"])}</span></a>')
    if not subs:
        return f'      <li>{link}</li>\n'

    items = (f'          <li><a href="{p}category-{c["key"]}.html">'
             f'{e(c["label"])}のすべて</a></li>\n')
    for sc in subs:
        n = len([x for x in PUBLISHED
                 if x["category"] == c["key"] and x.get("sub") == sc["key"]])
        items += (f'          <li><a href="{p}category-{c["key"]}-{sc["key"]}.html">'
                  f'{e(sc["label"])}<span class="sub-n">{n}</span></a></li>\n')
    return (f'      <li class="has-sub" data-cat="{c["key"]}">{link}\n'
            f'        <div class="sub-pop" hidden>\n'
            f'          <ul>\n{items}          </ul>\n'
            f'        </div>\n'
            f'      </li>\n')


def _header_count_text():
    """ヘッダーに出す「◯◯など◯カテゴリーで◯記事公開中」。
       JSが無くても読めるよう、既定の文言をサーバー側で入れておく。"""
    names = [c["label"] for c in CATS
             if c["key"] != "feature"
             and any(a["category"] == c["key"] for a in PUBLISHED)]
    n_cat = len(names)
    n_pub = len(PUBLISHED)
    cats_json = html.escape(json.dumps(names, ensure_ascii=False), quote=True)
    head = "／".join(names[:2])
    default = (f"{head} など {n_cat} カテゴリー・{n_pub} 記事公開中"
               if head else f"{n_cat} カテゴリー・{n_pub} 記事公開中")
    return names, n_cat, n_pub, cats_json, default


# 新デザインのヘッダー。PCは英字＋日本語の5項目で、CATEGORY に
# 13カテゴリーをドロップダウンで畳む。スマホは今までのメニュー項目を
# そのまま引き出しに残す（カテゴリーバーとタブバーは、同じものが
# ここに入ったのでやめた）。
V2_NAV = [
    ("HOME", "ホーム", "index.html"),
    ("NEW", "新着記事", "new.html"),
    ("RANKING", "ランキング", "ranking.html"),
    ("CATEGORY", "カテゴリー", "categories.html"),
    ("ABOUT", "モノベースについて", "about.html"),
    ("POLICY", "運営方針", "editorial-policy.html"),
    ("CONTACT", "お問い合わせ", "contact.html"),
]

IC_SEARCH_V2 = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" '
                'stroke-linecap="round"><circle cx="10.8" cy="10.8" r="7.2"/>'
                '<path d="M16.2 16.2 L21 21"/></svg>')


def _v2_drawer_links(p):
    yield ("ホーム", "HOME", f"{p}index.html")
    # 「カテゴリー」はこの直後に差し込まれる（header() の cat_row）。
    # 新着とランキングは、下のタブと同じ入口をここにも置く。
    # 引き出しを開いたまま探せるようにするため、上のほうに並べる。
    yield ("新着記事", "NEW", f"{p}new.html")
    yield ("向いている人で探す", "FOR YOU", f"{p}audience.html")
    yield ("商品を比較する", "COMPARE", f"{p}compare.html")
    yield ("お気に入り", "FAVORITES", f"{p}favorites.html")
    yield ("ランキング", "RANKING", f"{p}ranking.html")
    yield ("サイトマップ", "SITEMAP", f"{p}sitemap.html")
    yield ("運営者情報", "ABOUT", f"{p}about.html")
    yield ("記事作成方針", "POLICY", f"{p}editorial-policy.html")
    yield ("広告掲載について", "ADVERTISING", f"{p}advertising.html")
    if FEAT.get("contact_form"):
        yield ("お問い合わせ", "CONTACT", f"{p}contact.html")
    else:
        yield ("お問い合わせ", "CONTACT", f'mailto:{SITE["email"]}')


def v2_crumb_bar(crumbs):
    """ヘッダーの下に残り続けるパンくず。長い記事や一覧で、いま自分が
       どこにいるかを見失わないようにするため、スクロールしても消さない。"""
    if not crumbs:
        return ""
    parts = []
    for label, href in crumbs:
        parts.append(f'<a href="{e(href)}">{e(label)}</a>' if href else e(label))
    return ('<div class="crumb-bar"><div class="container">'
            '<p class="crumbs">' + "<span>/</span>".join(parts) + "</p></div></div>\n")


def header(current, p, crumbs=None, current_sub="", band=""):
    nav = ""
    for en, ja, href in V2_NAV:
        cur = ""
        if en == "HOME" and current in ("", "home"):
            cur = ' aria-current="page"'
        elif en == "NEW" and current == "new":
            cur = ' aria-current="page"'
        elif en == "RANKING" and current == "ranking":
            cur = ' aria-current="page"'
        elif en == "CATEGORY" and current in CAT_LABEL:
            cur = ' aria-current="page"'
        menu = ""
        cls = ""
        if en == "CATEGORY":
            cells = "".join(
                f'<a href="{p}category-{c["key"]}.html">'
                f'<span class="nav-en">{e(c["label"])}</span></a>' for c in CATS)
            menu = f'<div class="nav-menu">{cells}</div>'
            cls = ' class="nav-has-menu"'
        nav += (f'<li{cls}><a href="{p}{href}"{cur}>'
                f'<span class="nav-en">{en}</span>'
                f'<span class="nav-ja">{e(ja)}</span></a>{menu}</li>')

    cats = "".join(
        f'<li><a href="{p}category-{c["key"]}.html">'
        f'<span class="drawer-cat-name">{e(c["label"])}</span>'
        f'<span class="drawer-thumb">{v2_cat_image(c, p)}</span></a></li>'
        for c in CATS)
    # カテゴリーは、ほかの項目と同じ「日本語＋英字」の行にして、
    # 押したときに引き出しの中でそのまま開くようにする。
    # 開閉は <details> に任せるので、JSが動かなくても開く。
    cat_row = (f'<li class="drawer-acc"><details>'
               f'<summary><span>カテゴリー</span><span>CATEGORY</span></summary>'
               f'<ul class="drawer-cats">{cats}</ul>'
               f'</details></li>')
    drawer = ""
    for ja, en, href in _v2_drawer_links(p):
        drawer += (f'<li><a href="{href}"><span>{e(ja)}</span>'
                   f'<span>{en}</span></a></li>')
        if en == "HOME":
            drawer += cat_row
    search = (f'<a class="header-search" href="{p}search.html" aria-label="サイト内を検索">'
              f'{IC_SEARCH_V2}</a>' if FEAT.get("search") else "")
    fav = (f'<a class="header-search header-fav" href="{p}favorites.html" '
           f'aria-label="お気に入り">'
           f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
           f'stroke-width="1.7" stroke-linejoin="round">'
           f'<path d="M12 20.5C7 16.5 3.5 13.2 3.5 9.3 3.5 6.4 5.7 4.5 8.2 4.5c1.6 0 3 .8 3.8 2 .8-1.2 2.2-2 3.8-2 2.5 0 4.7 1.9 4.7 4.8 0 3.9-3.5 7.2-8.5 11.2z"/></svg></a>')

    # カテゴリーのドット絵アイコン（tools/make_icons.py が作るスプライト）。
    # 新デザインのナビでは使っていないが、記事本文の中に <use href="#i-…"> が
    # 残っているので、ここで読み込まないとその分だけ何も描かれなくなる。
    return f'''{ICON_SPRITE}
<header class="v2-header">
  <div class="container header-inner">
    <a class="brand" href="{p}index.html" aria-label="{e(NAME)}">
      <span class="brand-mark">{LOGO_SVG_INNER}</span>
      <span class="brand-text">
        <span class="brand-sub">{e(SUBTITLE)}</span>
        <span class="brand-ja">{e(NAME)}</span>
        <span class="brand-en">MONOBASE</span>
      </span>
    </a>
    <nav class="v2-nav" aria-label="メニュー"><ul>{nav}</ul></nav>
    <span class="header-rule" aria-hidden="true"></span>
    {search}{fav}
    <button class="nav-toggle" id="navToggle" aria-expanded="false" aria-controls="drawer" aria-label="メニューを開く">
      <span></span><span></span><span></span>
    </button>
  </div>
  <div class="drawer" id="drawer" data-open="false">
    <div class="container" style="padding:0">
      <ul class="drawer-main">{drawer}</ul>
    </div>
  </div>
  <!-- 引き出しの外側。押すと閉じる（assets/main.js） -->
  <div class="drawer-scrim" id="drawerScrim" data-open="false"></div>
</header>

{v2_crumb_bar(crumbs)}{band}<!-- セール告知：期間内だけ JS が表示する（assets/main.js） -->
<div class="site-notice" id="saleNotice" hidden data-sales='{SALES_JSON}'>
  <div class="container">
    <span class="notice-label">お知らせ</span>
    <div class="notice-marquee"><p id="saleText"></p></div>
  </div>
</div>
'''


def footer_promo():
    """フッターの上に置く、Amazonへの導線。
       価格・在庫・割引率は書かない（PA-API 経由でないデータは表示できない）。
       商品画像とAmazonのロゴも使わず、文字と自前のアイコンだけで作る。
       リンク先を決めていなければAmazonのトップへ送る。トップ宛てでも
       アソシエイトIDは付き、24時間以内の購入は成果として計上される。"""
    if not FEAT.get("footer_promo"):
        return ""
    c = SITE.get("footer_promo") or {}
    title = c.get("title") or "Amazonで気になるものを探す"
    button = c.get("button") or "Amazon.co.jp を見る"
    note = c.get("note") or ""
    url = amazon_tagged((c.get("url") or "").strip()
                        or "https://www.amazon.co.jp/")
    if not url:
        return ""
    return f'''<section class="promo-band" aria-label="Amazonへの案内">
  <div class="container">
    <div class="promo-inner">
      <div class="promo-head">
        <span class="promo-label">PR</span>
        <p class="promo-title">{e(title)}</p>
        <a class="btn-shop is-amazon" href="{e(url)}" target="_blank"
           rel="nofollow sponsored noopener">{icon("cart", "btn-icon")}<span>{e(button)}</span></a>
      </div>
      {f'<p class="promo-note">{e(note)}</p>' if note else ''}
    </div>
  </div>
</section>

'''


def footer(p, sticky_url=None, sticky_info=None):
    if FEAT.get("contact_form"):
        contact_link = f'<a href="{p}contact.html">お問い合わせ</a>'
    else:
        contact_link = f'<a href="mailto:{e(SITE["email"])}">お問い合わせ</a>'

    sticky = ""
    if sticky_info and FEAT.get("sticky_cta"):
        # スマホだけの下部バー（2026-12-12 C案）。結論を過ぎた後だけ
        # assets/main.js が出し、まとめ・フッター付近では消す。
        # ボタンは販売ページへ直接送らず、記事内の「購入前の確認」
        # ボックス（3モール分）へ戻す。×で閉じたらその記事では出さない。
        _price = (f'<span class="sticky-price">¥{sticky_info["price"]:,}</span>'
                  if sticky_info.get("price") else "")
        _star = (f'<span class="sticky-star">★{sticky_info["rating"]:.2f}</span>'
                 if sticky_info.get("rating") else "")
        _meta = "PR"
        if sticky_info.get("checked"):
            _meta += f'｜{sticky_info["checked"]}確認時点'
        sticky = f'''<div class="sticky-cta" id="stickyCta" data-slug="{e(sticky_info.get("slug",""))}" hidden>
  <div class="sticky-cta-main">
    <span class="sticky-cta-nums">{_price}{_star}</span>
    <span class="sticky-cta-meta">{e(_meta)}</span>
  </div>
  <a class="sticky-cta-go" href="#buy-confirm">価格を確認</a>
  <button type="button" class="sticky-cta-close" aria-label="この案内を閉じる">×</button>
</div>

'''
    return footer_promo() + f'''<footer class="v2-footer" id="contact">
  <div class="container">
    <div class="footer-top">
      <div>
        <div class="brand">
          <span class="brand-mark">{LOGO_SVG_INNER}</span>
          <span class="brand-text">
            <span class="brand-sub">{e(SUBTITLE)}</span>
            <span class="brand-ja">{e(NAME)}</span>
            <span class="brand-en">MONOBASE</span>
          </span>
        </div>
        <p class="footer-desc">{e(SITE["description"])}</p>
      </div>
      <div class="footer-cols">
        <div class="footer-col">
          <h3>ABOUT</h3>
          <ul>
            <li><a href="{p}about.html">運営者情報</a></li>
            <li><a href="{p}editorial-policy.html">記事作成方針</a></li>
            <li><a href="{p}advertising.html">広告掲載について</a></li>
            <li><a href="{p}sitemap.html">サイトマップ</a></li>
          </ul>
        </div>
        <div class="footer-col">
          <h3>SUPPORT</h3>
          <ul>
            <li>{contact_link}</li>
            <li><a href="{p}privacy.html">プライバシーポリシー</a></li>
            <li><a href="{p}disclaimer.html">免責事項</a></li>
          </ul>
        </div>
      </div>
    </div>
    <div class="footer-bottom">
      <p class="assoc-note">
        Amazonのアソシエイトとして、{e(NAME)}は適格販売により収入を得ています。
        当サイトは、Amazon・楽天市場・Yahoo!ショッピング等のアフィリエイトプログラムに参加しており、記事内の商品リンクを経由した購入により紹介料を得ることがあります。<br>
        Amazon、Amazon.co.jp およびそれらのロゴは Amazon.com, Inc. またはその関連会社の商標です。当サイトはAmazonの公式サイトではなく、Amazon.com, Inc. およびその関連会社が運営・監修するものではありません。<br>
        商品情報および商品写真の一部は各モールのAPIから取得しています。楽天市場の商品情報は<a href="https://www.rakuten.co.jp/" target="_blank" rel="nofollow noopener">楽天市場</a>の楽天ウェブサービス（Supported by Rakuten Developers）を利用しています。写真の権利は各出品者・メーカーに帰属します。
      </p>
      <p class="copyright">&copy; {e(SITE["founded"])} {e(NAME)}</p>
    </div>
  </div>
</footer>

{sticky}<button class="to-top" id="toTop" aria-label="ページ上部へ戻る">▲</button>

<script src="{p}assets/main.min.js?v={ASSET_V}" defer></script>
</body>
</html>
'''


def main_block(body, p, current="", current_sub="", sidebar=False, hero_slot="",
               side_search_on=True):
    """本文の器。新デザインは左サイドの3カラムを持たない（カテゴリー一覧は
       ヘッダーのドロップダウンと引き出しメニューに入れた）ので、
       トップのヒーローだけ器の外に出し、あとは1つの流れに置く。"""
    # 器の内側で幅を決めない。地の色を敷く区画（is-tinted）を画面の端まで
    # 届かせたいので、幅の制御は本文側の .container に任せる
    return ('\n<main id="top" class="layout">\n' + hero_slot + body + '</main>\n\n')


def page(title, desc, current, p, canonical, body, sticky_url=None, sticky_info=None, extra_head="", extra_js="", body_class="", crumbs=None, current_sub="", sidebar=False, band="", hero_slot="", side_search_on=True, image="", noindex=False):
    return (head(title, desc, current, p, canonical, extra_head, body_class, image,
                 noindex)
            + header(current, p, crumbs, current_sub, band)
            + main_block(body, p, current, current_sub, sidebar, hero_slot,
                         side_search_on)
            + footer(p, sticky_url, sticky_info).replace("</body>", extra_js + "</body>"))

# ============================================================ 新デザインの部品
IC_SHARE = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" '
            'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            '<circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/>'
            '<circle cx="18" cy="19" r="3"/>'
            '<path d="M8.6 10.6 15.4 6.6M8.6 13.4 15.4 17.4"/></svg>')


IC_X = ('<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">'
        '<path d="M17.5 3h3.2l-7 8L22 21h-6.4l-5-6.6L4.8 21H1.6l7.5-8.6L2 3h6.6l4.6 6.1z"/></svg>')
IC_LINE = ('<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">'
           '<path d="M12 3C6.5 3 2 6.6 2 11c0 3.9 3.5 7.2 8.2 7.9.3.07.75.22.86.5.1.26.07.66.03.92l-.14.83c-.4.25-.2.96.85.53 1.05-.44 5.65-3.33 7.7-5.7C20.9 14.5 22 12.9 22 11c0-4.4-4.5-8-10-8Z"/></svg>')
IC_LINK = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
           'stroke-linecap="round" aria-hidden="true">'
           '<path d="M10.5 13.5a3.5 3.5 0 0 0 5 0l3-3a3.5 3.5 0 1 0-5-5l-1.4 1.4"/>'
           '<path d="M13.5 10.5a3.5 3.5 0 0 0-5 0l-3 3a3.5 3.5 0 1 0 5 5l1.4-1.4"/></svg>')


def share_fab(a, url):
    """記事の右下に浮かせる共有ボタン。押すと X・LINE・リンクのコピーが
       扇状に開く。

       中身のリンクは、ここでは書き出さない。閉じているあいだ、文字の無い
       リンクが透明のまま画面の隅に残ることになり、隠しリンクを埋め込んで
       いるように見えてしまうため。押されたときに assets/main.js が作る。
       組み立てに要る値は data 属性で渡す。"""
    text = urllib.parse.quote(a.get("list_title") or a["title"], safe="")
    u = urllib.parse.quote(public_url(url), safe="")
    x_url = f"https://twitter.com/intent/tweet?text={text}&url={u}"
    line_url = f"https://line.me/R/share?text={text}%0D%0A{u}"
    return (f'<details class="fab" id="shareFab" '
            f'data-x="{e(x_url)}" data-line="{e(line_url)}" '
            f'data-url="{e(public_url(url))}">\n'
            f'  <summary class="fab-main" aria-label="この記事をシェアする">\n'
            f'    <span class="fab-main-icon" aria-hidden="true">{IC_SHARE}</span>\n'
            f'  </summary>\n'
            f'</details>\n')


# ヒーローの背景に敷く設計図の線。写真の周りに置くので線は極細にする
V2_HERO_DECO = '''<svg class="hero-deco" viewBox="0 0 1440 760" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
  <defs>
    <pattern id="dots" width="9" height="9" patternUnits="userSpaceOnUse">
      <circle cx="1.1" cy="1.1" r="1.1" fill="#c9c9c4"/>
    </pattern>
  </defs>
  <g stroke="#dcdcd8" stroke-width="1" fill="none">
    <path d="M470 0 V760"/><path d="M1150 60 V700"/>
    <path d="M0 118 H1440"/><path d="M0 645 H1440"/>
  </g>
  <g stroke="#d3d3ce" stroke-width="1" fill="none" opacity=".85">
    <circle cx="612" cy="300" r="118"/>
    <circle cx="612" cy="300" r="72" stroke-dasharray="3 5"/>
  </g>
  <g stroke="#b9b9b3" stroke-width="1.1" stroke-linecap="round">
    <path d="M525 148 h18 M534 139 v18"/><path d="M690 132 h18 M699 123 v18"/>
    <path d="M1112 470 h16 M1120 462 v16"/><path d="M905 690 h16 M913 682 v16"/>
  </g>
  <rect x="1195" y="196" width="82" height="46" fill="url(#dots)" opacity=".9"/>
  <rect x="382" y="556" width="58" height="34" fill="url(#dots)" opacity=".7"/>
  <g stroke="#d8d8d3" stroke-width="1" stroke-dasharray="2 6" fill="none">
    <path d="M700 0 V760"/><path d="M0 392 H1440"/>
  </g>
</svg>'''

V2_IC_VOICE = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" '
               'stroke-linejoin="round" stroke-linecap="round">'
               '<path d="M3.5 5.5h17v11h-9.5L6.5 20.5V16.5h-3z"/>'
               '<path d="M8 9.5h8M8 12.6h5.5"/></svg>')
V2_IC_ZOOM = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" '
              'stroke-linecap="round"><circle cx="10.5" cy="10.5" r="6.8"/>'
              '<path d="M15.4 15.4 L21 21M7.6 10.5h5.8M10.5 7.6v5.8"/></svg>')
V2_IC_CHECK = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" '
               'stroke-linecap="round" stroke-linejoin="round">'
               '<path d="M5 12.4 L10 17.2 L19.4 6.8"/></svg>')


def v2_section(inner, tinted=False, style="", cls=""):
    """区画の器。cls を渡すと、その区画だけを狙った指定ができる。"""
    cls = ("v2-section is-tinted" if tinted else "v2-section") + (f" {cls}" if cls else "")
    st = f' style="{style}"' if style else ""
    if "is-section-frame" in cls:
        inner = '      <div class="section-frame-body">\n' + inner + '      </div>\n'
    return (f'  <section class="{cls}"{st}>\n    <div class="container">\n'
            + inner + '    </div>\n  </section>\n')


def v2_sec_head(en, ja, cls=""):
    c = f" {cls}" if cls else ""
    # 見出しは「- NEW 新着記事 -」の1行形に統一（2026-12-12、ユーザー指示）
    return (f'      <div class="sec-head{c}"><span class="rule"></span>'
            f'<span class="titles"><span class="en">{en}</span> '
            f'<span class="ja">{e(ja)}</span></span><span class="rule"></span></div>\n')


def v2_sec_more(href, label="VIEW ALL", cls=""):
    """一覧へ送る導線は、見出しの横ではなくタイルの下の中央に置く。
       スマホでは6件目をわざと切って、続きがここにあることを示す。"""
    c = f" {cls}" if cls else ""
    return f'      <div class="sec-more{c}"><a href="{e(href)}">{label}</a></div>\n'


def v2_appeal(a):
    """タイルに出す一言。記事の中の「良い点」の1つ目から作る。
       説明文（excerpt）は「〜を整理。」「〜を分析。」の形が揃いやすく、
       一覧に並べると同じ文が繰り返されているように見えるため、
       その商品ならではの中身が書いてある pros を先に使う。"""
    src = ""
    pros = a.get("pros") or []
    if pros:
        src = str(pros[0]).strip()
    if not src:
        src = str(a.get("excerpt", "")).strip()
    src = re.sub(r"<[^>]+>", "", src).replace("==", "")
    # 文の切れ目で終える。1文目が短すぎるときは次の文まで足す
    # （「重量1.45kg（メーカー公表）。」だけでは何が良いのか伝わらない）
    out = ""
    for part in re.findall(r"[^。．]*[。．]?", src):
        if not part:
            continue
        if out and len(out) + len(part) > 56:
            break
        out += part
        if len(out) >= 24 and out.endswith(("。", "．")):
            break
    src = out or src
    if len(src) > 56:
        src = src[:56].rstrip("、。・ ")
    return src


def v2_feature_appeal(a):
    """特集一覧で使う説明文。短いカード用の一言ではなく、
       特集の説明と最初の整理ポイントをつなげて、最大6行で読ませる。"""
    desc = str(a.get("description", "") or a.get("excerpt", "")).strip()
    summary = a.get("summary") or []
    first = summary[0].get("text", "") if summary and isinstance(summary[0], dict) else ""
    text = " ".join(x for x in (desc, str(first).strip()) if x)
    text = re.sub(r"<[^>]+>", "", text).replace("==", "")
    if len(text) > 180:
        cut = text[:180]
        end = max(cut.rfind("。"), cut.rfind("．"))
        text = cut[:end + 1] if end >= 80 else cut.rstrip("、。・ ") + "…"
    return text


def v2_title(t):
    """タイルの見出し。「主題｜補足」は必ず「｜」で折る。
       成り行きに任せると「ダマに／なりにくさと合う人」のように
       語の途中で割れる。区切りで折れば、どのタイルも
       1行目が主題・2行目が補足という同じ形になる。"""
    t = str(t or "")
    def natural_breaks(value):
        # 複合語の途中ではなく、助詞の前を折り返し候補にする。
        value = e(value)
        return re.sub(r'(より|から|まで|の|と|を|で|に|が|は|へ|や|・)',
                      r'<wbr>\1', value)
    if "｜" in t:
        main, sub = t.split("｜", 1)
        return (f'<span class="tt-main">{natural_breaks(main.strip())}</span>'
                f'<span class="tt-sub">{natural_breaks(sub.strip())}</span>')
    return f'<span class="tt-main">{natural_breaks(t)}</span>'


SUB_LABEL = {(c["key"], sc["key"]): sc["label"]
             for c in CATS for sc in c.get("sub", [])}


def v2_cat_text(a, detail=False):
    """タイルに出す分野の名前。カテゴリーの一覧ページでは、その分野の中の
       どれなのか（サブ区分）を出す。ページの見出しと同じ「パソコン」を
       並べても、記事どうしの違いが分からないため。"""
    if detail:
        sub = SUB_LABEL.get((a.get("category", ""), a.get("sub", "")))
        if sub:
            return sub
    return CAT_LABEL.get(a.get("category", ""), "")


def card_stats_data(a):
    """一覧のタイルに出す価格・口コミを、値のまま返す。

       出す条件は shop_stats() と同じ。リンクの無いモールの数字は出さない。
       価格は最安値、口コミは件数が一番多いモールのものを1つだけ出す
       （モールをまたいで件数を足すと、平均★の出どころが説明できなくなる）。

       JSで組み直す枠（ランキング・今日のピックアップ）へは、出来上がりの
       HTMLではなくこの値を渡す。HTMLの文字列を data- 属性のJSONに入れると、
       属性の中にタグが並び tools/check_text.py の「タグの露出」検査に
       引っかかるため（2026-09-27）。"""
    st = a.get("review_stats") or {}
    if not isinstance(st, dict):
        return {}
    links = {shop for shop, _l, _h in shop_links(a)}
    price, ship, best_rv = 0, False, None
    for shop in ("rakuten", "yahoo"):
        v = st.get(shop)
        if not isinstance(v, dict) or shop not in links:
            continue
        if v.get("price") and (not price or int(v["price"]) < price):
            price = int(v["price"])
            # 送料込みかどうかは、その最安値を出している店のもの。
            # 別の店の条件を混ぜると、出している値段と噛み合わなくなる。
            ship = bool(v.get("postage_included"))
        count = verified_review_stat(v)
        if count and (not best_rv or count > best_rv["count"]):
            best_rv = {"count": count,
                       "average": float(v.get("average") or 0)}
    out = {}
    if price:
        out["p"] = price
        if ship:
            out["s"] = 1
    if best_rv:
        out["n"] = best_rv["count"]
        if best_rv["average"]:
            out["r"] = round(best_rv["average"], 2)
    return out


# 「向いている人」タグ（2026-12-12追加）。
# 記事の結論（good_for / summary）に実際に書かれている言葉からだけ
# 機械的に付ける。書かれていない切り口は付けない（無理な分類をしない）。
AUDIENCE_TAGS = [
    ("desk", "デスク・作業環境", r"デスク|机の上|作業環境|在宅ワーク|テレワーク"),
    ("carry", "外出・持ち運び", r"外出|持ち運|携帯|バッグ|ポケット|旅行"),
    ("space", "省スペース", r"省スペース|狭い|コンパクト|置き場所|収納場所"),
    ("family", "家族・共有", r"家族|共有|子ども|子供|みんなで"),
    ("easy", "手間を減らしたい", r"手間|面倒|自動で|時短|ほったらかし"),
    ("quiet", "静かさ重視", r"静か|静音|騒音|音が気|夜間"),
    ("solo", "一人暮らし", r"一人暮らし|ひとり暮らし"),
    ("rental", "賃貸・後付け", r"賃貸|後付け|工事不要|穴あけ不要|原状回復"),
]
AUDIENCE_LABEL = {k: label for k, label, _ in AUDIENCE_TAGS}


def audience_keys(a):
    text = json.dumps([a.get("good_for"), a.get("summary")],
                      ensure_ascii=False)
    return [k for k, _label, pat in AUDIENCE_TAGS if re.search(pat, text)]


def card_data_attrs(a):
    """一覧カードに付ける、並び替え・絞り込み用の値（JSが読む）。"""
    d = card_stats_data(a)
    return (f' data-price="{d.get("p") or ""}" data-rating="{d.get("r") or ""}"'
            f' data-reviews="{d.get("n") or ""}"'
            f' data-cons="{"1" if a.get("cons") else ""}"'
            f' data-audience="{" ".join(audience_keys(a))}"')


def card_stats(a, reserve_line=False, include_ship=True):
    """一覧のタイルに出す、価格と口コミの短い行（HTML）。

       ホームも一覧も「写真＋題名＋一言」の同じ形が延々と続くため、
       スクロールしても情報が増えていく感じがせず、内容の薄いページに
       見えていた。記事が持っている一次データ（review_stats）をここにも
       出して、一覧の段階で比べられるようにする。

       assets/main.js の statsHtml() が同じ形を組む。片方だけ直すと
       一覧とランキングで表記がずれるので、変えるときは両方直すこと。"""
    d = card_stats_data(a)
    # 特集記事は複数商品をまとめた記事なので、ランキング上で個別商品の
    # 価格・送料・評価を表示すると、特集そのものの価格に見えてしまう。
    # 空のままではカードの高さが詰まるため、必要な場合だけ不可視の
    # 1行を残して、通常記事との位置をそろえる。
    if reserve_line:
        return '<span class="card-stats"><span aria-hidden="true">&nbsp;</span></span>'
    stats_cls = "card-stats"
    # 星評価が無い記事も、カルーセルでは評価行ぶんを確保して
    # カテゴリーバッジ・出典バッジの位置を他のタイルとそろえる。
    if not d.get("r"):
        stats_cls += " is-no-rating"
    # 価格が無い記事も、価格欄ぶんの場所を確保して評価の位置と
    # 行の高さを価格ありカードとそろえる（CSSの不可視プレースホルダ）。
    if not d.get("p"):
        stats_cls += " is-no-price"
    bits = ""
    if d.get("p"):
        bits += f'<span class="cs-price">¥{d["p"]:,}</span>'
        # 送料込みのときだけ出す。「送料別」は出さない——別のときは
        # いくら掛かるかが分からず、出しても読者の判断材料にならない。
        if include_ship and d.get("s"):
            bits += '<span class="cs-ship">送料込</span>'
    if d.get("n"):
        star = (f'<span class="cs-star">★{d["r"]:.2f}</span>'
                if d.get("r") else "")
        bits += (f'<span class="cs-rv">{star}'
                 f'<span class="cs-n">口コミ{d["n"]:,}件</span></span>')
    # 中身が空でも枠は必ず出す。スマホの一覧は写真の右に
    # 「日付／見出し／価格／一言」を積む組み方なので、価格のある記事だけ
    # 1行ぶん背が高くなると、タイルの高さがばらばらに見える
    # （2026-09-27に指摘を受けた）。空の枠はCSSが場所だけ取る。
    return f'<span class="{stats_cls}">{bits}</span>'


def card_proof(a):
    """カード内に根拠確認を小さく示す。詳細はツールチップに集約する。"""
    audit = a.get("evidence_audit") or {}
    if audit.get("status") != "pass":
        return ""
    official = bool(audit.get("has_official_evidence"))
    product = bool(audit.get("individual_product_urls"))
    review = bool(audit.get("has_review_text"))
    if not (official and product and review):
        return ""
    return ('<span class="card-proof" title="メーカー公式資料・個別商品ページ・'
            'レビュー本文を確認済み">&nbsp;出典確認済み&nbsp;</span>')


def v2_card(a, p, no=None, flags=""):
    """一覧の記事タイル。日付とカテゴリーを1行目に並べ、見出し、一言と続く。
       no を渡すと、順位の札を写真の左上に重ねる（ランキング用）。
       flags="new" なら、写真に出す札を New だけに絞る（新着の区画用）。"""
    src, is_shop, shop = card_visual(a, p)
    # モールの写真は切り取らない（規約が改変を認めていない）。
    # 枠の大きさはそのままで、余った分は地の色で埋める。
    tcls = " is-shop" if is_shop else ""
    tsrc = thumb_attrs(a, is_shop, shop)
    fallback = thumbnail_fallback(a, p)
    rank = (f'<span class="row-no is-n{no}">{no:02d}</span>' if no else "")
    title = a.get("list_title") or a["title"]
    cat = CAT_LABEL.get(a.get("category", ""), "")
    fl = f' data-flags="{flags}"' if flags else ""
    href = (f'<a class="card" href="{p}articles/{e(a["slug"])}.html" '
            f'data-cat="{e(a.get("category",""))}" data-slug="{e(a["slug"])}" '
            f'data-date="{e(a.get("date",""))}"{card_data_attrs(a)}{fl}>')
    # 通常のタイルはカテゴリーを本文側の日付行へ置く。ランキングだけは
    # カルーセルの画像右上にカテゴリー札を重ねるため、画像内版を残す。
    cat_in = f'<span class="card-cat card-cat-in">&nbsp;{e(cat)}&nbsp;</span>' if no else ""
    thumb = (f'<span class="card-thumb{tcls}"{tsrc}><img src="{e(src)}" '
             f'alt="{e(title)}" loading="lazy" decoding="async" '
             f'onerror="this.onerror=null;this.src=\'{e(fallback)}\';this.closest(\'.card-thumb\').classList.remove(\'is-shop\')">'
             f'{rank}'
             # カテゴリーは写真の右下に札で乗せる（2026-09-28、ユーザー指摘）。
             f'{cat_in}</span>')
    badges = (f'<span class="card-badges">'
              f'<span class="card-cat-out">&nbsp;{e(cat)}&nbsp;</span>'
              f'{card_proof(a)}</span>')
    # 新着のNew札は、PCホームでは商品名行の右側に置く。タイトル要素の
    # 内側に入れておくと、タイトルの行高に追従し、サムネイル上に
    # 浮いたりカテゴリー札と重なったりしない。ほかの一覧の札は従来の
    # DOM位置を維持する。
    title_flag = ('<span class="card-flags" aria-hidden="true"></span>'
                  if flags == "new" else "")
    title_html = f'<span class="card-title">{v2_title(title)}{title_flag}</span>'
    stats = card_stats(a, reserve_line=bool(no and a.get("category") == "feature"),
                       include_ship=bool(no))
    note = f'<span class="card-note">{e(v2_appeal(a))}</span>'
    # FEATURE/RANKINGのカルーセルは、端末幅に依存しないようHTML自体を
    # タイトル→価格・評価→（FEATUREの一言）→バッジの順にする。
    if no or flags == "feature":
        # ホームのFEATUREは特集一覧カードにそろえる（2026-12-12、ユーザー指示）。
        # 短い一言ではなく特集一覧と同じ説明文を出し、その下に日付を置く。
        # お気に入りは main.js がカード右下に付ける。
        feature_note = (f'<span class="card-note">{e(v2_feature_appeal(a))}</span>'
                        if flags == "feature" else "")
        feature_meta = (f'<span class="card-meta feature-card-meta">'
                        f'<span class="card-date">{e(jp_date(a.get("date","")))}</span>'
                        f'</span>' if flags == "feature" else "")
        feature_stats = "" if flags == "feature" else stats
        feature_badges = "" if flags == "feature" else badges
        return (href + thumb + '<span class="card-flags" aria-hidden="true"></span>'
                + title_html + feature_stats + feature_note + feature_meta
                + feature_badges + '</a>')
    # B案（2026-12-12採用）: カテゴリー→タイトル3行→説明2行→
    # 下段の帯（価格・評価・口コミ件数・短い日付）。送料込・
    # 出典確認済み・VIEWはタイルには出さない。比較・お気に入りは
    # main.js が下段の帯の右端へ入れる。
    href = href.replace('class="card"', 'class="card is-b-tile"', 1)
    cat_label = f'<span class="card-cat-label">{e(cat)}</span>'
    bottom = (f'<span class="card-bottom">{stats}'
              f'<span class="card-date">{e(jp_date_short(a.get("date","")))}</span>'
              f'</span>')
    outer_flag = '' if flags == "new" else '<span class="card-flags" aria-hidden="true"></span>'
    return (href + thumb + outer_flag + cat_label + title_html + note
            + bottom + '</a>')


def v2_row(a, p, numbered=None, detail=False, flags="", feature_list=False):
    """横長の記事タイル。日付とカテゴリーを1行目に並べ、見出し、一言と続く。
       detail=True で、分野の名前をサブ区分まで細かく出す。"""
    src, is_shop, shop = card_visual(a, p)
    tcls = " is-shop" if is_shop else ""
    tsrc = thumb_attrs(a, is_shop, shop)
    fallback = thumbnail_fallback(a, p)
    no = (f'<span class="row-no is-n{numbered}">{numbered:02d}</span>'
          if numbered else "")
    cat = v2_cat_text(a, detail)
    fl = f' data-flags="{flags}"' if flags else ""
    stats = "" if feature_list else card_stats(a, include_ship=False)
    note = v2_feature_appeal(a) if feature_list else v2_appeal(a)
    badges = "" if feature_list else (
        f'<span class="card-badges">'
        f'<span class="card-cat-out">&nbsp;{e(cat)}&nbsp;</span>'
        f'{card_proof(a)}</span>')
    if feature_list:
        return (f'<a class="row-item" href="{p}articles/{e(a["slug"])}.html" '
                f'data-cat="{e(a.get("category",""))}" data-slug="{e(a["slug"])}" '
                f'data-date="{e(a.get("date",""))}"{card_data_attrs(a)}{fl}>'
                f'<span class="thumb{tcls}"{tsrc}><img src="{e(src)}" '
                f'alt="{e(a.get("list_title") or a["title"])}" loading="lazy" decoding="async" '
                f'onerror="this.onerror=null;this.src=\'{e(fallback)}\';this.closest(\'.thumb\').classList.remove(\'is-shop\')">'
                f'{no}</span>'
                f'<span class="card-flags" aria-hidden="true"></span>'
                f'<span class="row-body">'
                f'<h3>{v2_title(a["title"])}</h3>'
                f'<p>{e(note)}</p>'
                f'<span class="row-meta">'
                f'<span class="meta">{e(jp_date(a.get("date","")))}</span>'
                f'</span></span></a>')
    # B案（2026-12-12採用）: 横型タイルはカテゴリー→タイトル3行→
    # 説明2行→下段の帯（価格・評価・口コミ件数・短い日付）。
    return (f'<a class="row-item is-b-tile" href="{p}articles/{e(a["slug"])}.html" '
            f'data-cat="{e(a.get("category",""))}" data-slug="{e(a["slug"])}" '
            f'data-date="{e(a.get("date",""))}"{card_data_attrs(a)}{fl}>'
            f'<span class="thumb{tcls}"{tsrc}><img src="{e(src)}" '
            f'alt="{e(a.get("list_title") or a["title"])}" loading="lazy" decoding="async" '
            f'onerror="this.onerror=null;this.src=\'{e(fallback)}\';this.closest(\'.thumb\').classList.remove(\'is-shop\')">'
            f'{no}</span>'
            f'<span class="card-flags" aria-hidden="true"></span>'
            f'<span class="row-body">'
            f'<span class="card-cat-label">{e(cat)}</span>'
            f'<h3>{v2_title(a["title"])}</h3>'
            f'<p>{e(note)}</p>'
            f'</span>'
            f'<span class="card-bottom">{stats}'
            f'<span class="card-date">{e(jp_date_short(a.get("date","")))}</span>'
            f'</span></a>')


def v2_rows(items, p, numbered=False, narrow=False, detail=False, flags="", feature_list=False):
    # is-narrow はトップの区画。新着と同じく6件目をわざと切って、
    # 続きが下の VIEW ALL にあることを見た目で伝える
    cls = "row-list is-narrow" if narrow else "row-list"
    if feature_list:
        cls += " is-feature-list"
    inner = "".join(v2_row(a, p, (i + 1) if numbered else None, detail, flags, feature_list)
                    for i, a in enumerate(items))
    return f'      <div class="{cls}">{inner}</div>\n'


def v2_cat_image(c, p):
    """カテゴリー枠の写真。site.json の image に入れた1枚を固定で出す
       （管理画面のサイト設定「カテゴリーの写真」から選ぶ）。
       まだ決めていないカテゴリーは、そのカテゴリーの最新記事の写真で代用する。"""
    src = (c.get("image") or "").strip()
    if src:
        return (f'<img src="{p}{e(src)}" alt="{e(c["label"])}カテゴリーのイメージ" '
                f'loading="lazy" decoding="async">')
    # 代用に使うのは、モールの実物写真だけ。AIの絵はここでも使わない
    # （分野の顔として、実在しない商品の絵が出てしまう）。
    for a in PUBLISHED:
        if a.get("category") == c["key"] and shop_thumb(a)[0]:
            return (f'<img src="{e(shop_thumb(a)[0])}" '
                    f'alt="{e(a.get("list_title") or a["title"])}" '
                    f'loading="lazy" decoding="async" referrerpolicy="no-referrer">')
    # 写真も記事もまだ無いカテゴリー。空のままだと、写真の並びの中で
    # そこだけ穴が開いて見えるので、ドット絵のアイコンを大きく出しておく。
    # 記事が1本できれば、その写真に自動で入れ替わる。
    return ('<span class="cat-thumb-mark">'
            + icon(c["key"], "cat-mark") + '</span>')


def v2_cat_grid(p, cls=""):
    counts = {c["key"]: len([a for a in PUBLISHED if listed_in(a, c["key"])])
              for c in CATS}
    cells = "".join(
        f'<a class="cat-cell" href="{p}category-{c["key"]}.html">'
        f'<span class="cat-body"><span class="l">{e(c["label"])}</span>'
        f'<span class="c">{counts[c["key"]]} 記事</span></span>'
        f'<span class="cat-thumb">{v2_cat_image(c, p)}</span></a>'
        for c in CATS)
    return f'      <div class="cat-grid{" " + cls if cls else ""}">{cells}</div>\n'


def v2_cat_carousel(p):
    """トップのカテゴリー。PCは横並びで送る形にする。
       全部を並べると縦に長くなるが、横なら分野の数がひと目で分かり、
       右端が切れていることで「まだ続く」ことも伝わる。
       ボタンは1枠ずつ、指やマウスでもそのまま引ける。
       スマホでは送らず、これまでどおり2列で3行目を切る（CSS側）。"""
    counts = {c["key"]: len([a for a in PUBLISHED if listed_in(a, c["key"])])
              for c in CATS}
    cells = "".join(
        f'<a class="cat-cell" href="{p}category-{c["key"]}.html">'
        f'<span class="cat-body"><span class="l">{e(c["label"])}</span>'
        f'<span class="c">{counts[c["key"]]} 記事</span></span>'
        f'<span class="cat-thumb">{v2_cat_image(c, p)}</span></a>'
        for c in CATS)
    return ('      <div class="cat-rail" data-rail>\n'
            '        <button type="button" class="rail-btn is-prev" aria-label="前のカテゴリー"'
            ' hidden><span aria-hidden="true"></span></button>\n'
            f'        <div class="cat-grid is-rail">{cells}</div>\n'
            '        <button type="button" class="rail-btn is-next" aria-label="次のカテゴリー"'
            ' hidden><span aria-hidden="true"></span></button>\n'
            '      </div>\n')


def v2_home_stats(p, raw=False):
    """ホームの、ヒーローのすぐ下に置く「このサイトの規模」の帯。

       これを入れる前のホームは、ヒーローの次がいきなり新着タイルの列で、
       そこから下は最後まで同じ形のタイルが続いていた。実際には200本・
       14分野あるのに、初めて来た人からは「記事が数本しかない薄いサイト」
       に見える。数字を先に置いて、規模をスクロールする前に伝える。

       数字はビルドのたびに PUBLISHED から数え直すので、放っておいても
       実際の中身と合う（手で書いた数字は必ず古くなる）。

       分野の並び（カテゴリーチップ）もここに置いていたが、外した
       （2026-09-27、ユーザー判断）。ホームには下に CATEGORY の区画が
       あり、同じものが2回出ていた。"""
    counts = [(c, len([a for a in PUBLISHED if a.get("category") == c["key"]]))
              for c in CATS]
    counts = [(c, n) for c, n in counts if n]

    # 1項目＝1行。（前置きの語、数字、単位）で持つ。
    # 数字の上に説明を2行で積む形にしていたが、行数のわりに情報が薄く
    # 見えたので1行にそろえた（2026-09-27、ユーザー判断）。
    # 表示順は「カテゴリー数 → 記事数」。サイトの分類を先に示し、
    # その後に掲載記事数を続ける。
    nums = [("", f"{len(counts)}", "カテゴリー"),
            ("", f"{len(PUBLISHED)}", "記事")]

    # レビュー件数は商品ページごとに異なり、合算するとユニークな
    # レビュー数やサイト全体の利用者数に見えるため、ホームでは合計せず、
    # 単一の商品ページとして確認できたページ数だけを表示する。
    review_pages = 0
    for a in PUBLISHED:
        st = a.get("review_stats")
        if not isinstance(st, dict):
            continue
        for shop in ("rakuten", "yahoo"):
            v = st.get(shop)
            count = verified_review_stat(v)
            if count:
                review_pages += 1
    if review_pages:
        # 商品ページごとの件数を合算すると、ユニークなレビュー数や
        # サイト全体の利用者数に見えるため、ホームでは確認できた
        # 個別商品ページ数だけを表示する。
        nums.append(("", f"{review_pages:,}", "個別商品ページ", "でレビュー件数を確認"))

    # 数字と単位は .hs-val でひとまとめにする。スマホでは各項目を
    # 「数字／単位」「数字＋件／の口コミを参照」の2段に積んで3項目を
    # 1行に並べるので、口コミの「670,873件」が割れないようにするため。
    if raw:
        return nums
    cells = ""
    for pre, num, unit, *rest in nums:
        post = rest[0] if rest else ""
        head = f'<span class="hs-pre">{e(pre)}</span>' if pre else ""
        tail = f'<span class="hs-post">{e(post)}</span>' if post else ""
        cls = ' class="has-pre"' if pre else (' class="has-post"' if post else "")
        cells += (f'<li{cls}>{head}<span class="hs-val"><b>{e(num)}</b>'
                  f'<span class="hs-unit">{e(unit)}</span></span>{tail}</li>')
    return (f'      <div class="home-stats">\n'
            f'        <ul class="hs-nums">{cells}</ul>\n'
            f'      </div>\n')


def v2_hero(p):
    # 押すと、何をしているのかを文章で開く。ヒーローでは字数を絞って
    # いるので、その中身をここに置く
    points = [
        (V2_IC_VOICE, "口コミを分析", "口コミを分析", "良い点も悪い点も<br>包み隠さず紹介",
         ["販売ページに寄せられた利用者の声を、良い評価だけでなく低い評価まで"
          "読み込みます。星の数の平均ではなく、繰り返し出てくる指摘が何かを見ます。",
          "評価が割れている商品ほど、その理由は「製品の当たり外れ」ではなく"
          "「使う環境の違い」にあります。どの条件で満足し、どの条件で不満が出たのか、"
          "書かれている中身から読み取って整理します。",
          "確認できていない件数や割合を数字で書くことはしません。"]),
        (V2_IC_ZOOM, "徹底調査", "徹底調査", "仕様・価格・競合まで<br>多角的に比較",
         ["メーカーが公表している仕様（型番・寸法・重量・消費電力など）を、"
          "公式の情報にあたって確認します。裏の取れていない数値は載せません。",
          "そのうえで、同じ用途の他の製品と並べたときにどこが違うのか、"
          "価格帯の中でどういう位置づけなのかを見ます。",
          "「メーカーが公表していること」「利用者の声から読み取れること」"
          "「当サイトの見方」は、読み分けられるように分けて書きます。"]),
        (V2_IC_CHECK, "購入判断をサポート", "購入を判断", "向いている人・向いていない人を<br>明確に整理",
         ["どんな製品にも向かない使い方があります。買ってから気づく条件を、"
          "記事の前半ではっきり書くようにしています。",
          "「おすすめ」で終わらせず、どんな環境の人に効いて、"
          "どんな人には別の選択肢のほうがよいのかまで書きます。",
          "広告収益の有無や紹介料の高さで、評価の書き方を変えることはありません。"]),
    ]
    # 3つ目はスマホの3列だと2行に割れるので、短い言い方を別に持たせる
    pt = ""
    modals = ""
    for i, (ic, t, sh, d, body) in enumerate(points):
        pid = f"hp{i + 1}"
        pt += (f'<button type="button" class="hero-point" '
               f'aria-haspopup="dialog" aria-controls="{pid}" data-point="{pid}">'
               f'<span class="ic">{ic}</span>'
               f'<span class="hero-point-body"><span class="h3">'
               f'<span class="wide">{t}</span><span class="narrow">{sh}</span></span>'
               f'<span class="p">{d}</span></span></button>')
        paras = "".join(f"<p>{e(x)}</p>" for x in body)
        modals += (f'<div class="hp-dialog" id="{pid}" role="dialog" aria-modal="true" '
                   f'aria-labelledby="{pid}-t" hidden>\n'
                   f'  <div class="hp-panel">\n'
                   f'    <p class="hp-title" id="{pid}-t">{e(t)}</p>\n'
                   f'    <div class="hp-body">{paras}</div>\n'
                   f'    <p class="hp-foot"><a href="{p}editorial-policy.html">'
                   f'記事作成方針をすべて読む</a></p>\n'
                   f'    <button type="button" class="hp-close" aria-label="閉じる">'
                   f'<span aria-hidden="true"></span></button>\n'
                   f'  </div>\n</div>\n')
    # スマホでは、3つの特長の右に記事数などの数字を並べて1段にする
    # （2026-09-29、ユーザー判断。ヒーローと数字の帯で画面の半分以上を
    # 使い、記事が1枚半しか見えていなかった）。PCでは隠し、これまでどおり
    # 下の帯（v2_home_stats）を出す。スマホではその帯のほうを隠す。
    hero_stats = "".join(
        f'<span class="hero-stat"><span class="hst-val"><b>{e(num)}</b>'
        f'<span class="hst-unit">{e(unit)}</span></span>'
        f'<span class="hst-label">{e(rest[0] if rest else "")}</span></span>'
        if rest else
        f'<span class="hero-stat"><span class="hst-val"><b>{e(num)}</b></span>'
        f'<span class="hst-label">{e(unit)}</span></span>'
        for pre, num, unit, *rest in v2_home_stats(p, raw=True))
    return f'''  <section class="hero">
    {V2_HERO_DECO}
    <div class="container">
      <div class="hero-mark">
        <div class="num">01</div>
        <div class="txt">MONOBASE</div>
        <div class="txt">SINCE {e(SITE.get("founded","2026"))}</div>
        <div class="bar"></div>
      </div>
      <div class="hero-inner">
        <div class="hero-copy">
          <h1 class="hero-title"><span class="sr-only">{e(NAME)}｜</span><span class="tw">良い点も、不満点も。</span></h1>
          <p class="hero-sub">買う前に「リアル」が見える商品紹介サイト</p>
          <div class="hero-rule"></div>
        </div>
        <figure class="hero-figure">
          <img src="{p}assets/img/hero-box.webp" alt="{e(NAME)}" width="622" height="622">
        </figure>
        <div class="hero-points">{pt}{hero_stats}</div>
      </div>
    </div>
    {modals}  </section>
'''


def v2_page_head(title, crumbs=None, lead="", count=None, extra="",
                 count_unit="ARTICLES"):
    """下層ページの見出し（2026-12-13圧縮）。
       件数はタイトルと同じ行の右寄せにし、従来の「14 ARTICLES」の
       独立行は廃止した。パンくずはヘッダー直下の帯（v2_crumb_bar）が
       出すので、ここでは書かない。"""
    cr = ""
    ld = f'<p class="lead">{e(lead)}</p>\n    ' if lead else ""
    unit = "カテゴリー" if count_unit == "CATEGORIES" else "件"
    ct = (f'<span class="count" data-page-count>{count}{unit}</span>'
          if count is not None else "")
    return f'''  <div class="page-head">
    <div class="container">
      {cr}<div class="page-head-title"><h1>{e(title)}</h1>{ct}</div>
      {ld}{extra}
    </div>
  </div>
'''

# ============================================================ 部品
def thumb(a, p):
    src, is_shop, shop = card_visual(a, p)
    tcls = " is-shop" if is_shop else ""
    tsrc = thumb_attrs(a, is_shop, shop)
    return (f'<img src="{e(src)}" alt="{e(a.get("list_title") or a["title"])}" '
            f'loading="lazy" decoding="async" width="1200" height="430">')

KIND_LABEL = {"review": "レビュー", "roundup": "特集", "guide": "選び方",
              "sale": "セール", "howto": "使い方"}


def kind_of(a):
    """記事の種類を返す。明示が無ければカテゴリーから推測する。
       review  : 1つの商品を掘り下げるレビュー
       roundup : 複数の商品を比べる特集
       guide   : 選び方・基準の解説
       sale    : セール情報
       howto   : 使い方"""
    k = a.get("kind")
    if k in KIND_LABEL:
        return k
    return "roundup" if a.get("category") == "feature" else "review"



def listed_in(a, key, sub=None):
    """一覧（カテゴリー・サブ区分）に載せるか。記事のカテゴリーは1本につき1つだが、
       ほかのカテゴリーに置いた選び方・比較（kind が guide / roundup）は
       「特集・まとめ」の一覧にも重ねて載せる（2026-10-01、ユーザー判断）。
       選び方は「選び方ガイド」、比較は「比較・ランキング」の区分に入れる。
       記事の置き場所（パンくず・関連記事）は元のカテゴリーのまま。"""
    if a.get("category") == key:
        return sub is None or a.get("sub") == sub
    if key != "feature":
        return False
    k = kind_of(a)
    if k not in ("guide", "roundup"):
        return False
    return sub is None or sub == ("guide" if k == "guide" else "compare")

def sub_badge(a, p):
    """記事の分野の、さらに細かい区分（サブ区分）の札。

       「パソコン」だけでは何の記事か分からない。「モニター」「マウス」
       まで出すと、開いた瞬間に扱っている物が伝わる。
       区分を持たない記事では何も出さない。押すとそのサブ区分の一覧へ
       飛べる（この記事自身がそのサブ区分に属するので、一覧ページは
       必ず存在する）。"""
    cat, sub = a.get("category", ""), a.get("sub", "")
    label = SUB_LABEL.get((cat, sub))
    if not label:
        return ""
    return (f'<a class="badge badge-sub" href="{p}category-{cat}-{sub}.html">'
            f'{e(label)}</a>')


def kind_badge(a):
    k = kind_of(a)
    return f'<span class="tag tag-kind is-{k}">{KIND_LABEL[k]}</span>'


def confirm_date_label(a):
    """価格・評価の確認日。価格を取った日があればそれを使い、
       無ければ記事の更新日・公開日を使う。"""
    when = [str(a.get("updated") or a.get("date") or "")]
    st = a.get("review_stats")
    if isinstance(st, dict) and st.get("checked"):
        when.append(str(st["checked"]))
    d = jp_date(max(x for x in when if x) if any(when) else "")
    return d or "記事の最終確認日"


def product_table(a, p):
    """特集用の商品比較表。行が1商品で、価格・特徴・リンクを並べる。
       個別レビューがある商品は、その記事へ送る導線も置く。"""
    items = a.get("products") or []
    if not items:
        return ""
    pub = {x["slug"]: x for x in PUBLISHED}
    rows = ""
    for it in items:
        pick = (f'<span class="pd-pick">{e(it["pick"])}</span>' if it.get("pick") else "")
        maker = (f'<span class="pd-maker">{e(it["maker"])}</span>' if it.get("maker") else "")
        buy = ""
        tgt = pub.get((it.get("slug") or "").strip())
        if it.get("asin") or it.get("url"):
            href = amazon_link({"asin": it.get("asin"), "amazon_url": it.get("url")})
            buy = (f'<a class="pd-buy" href="{e(href)}" target="_blank" '
                   f'rel="nofollow sponsored noopener">価格を確認 '
                   f'<span aria-hidden="true">›</span></a>')
        elif tgt and shop_links(tgt):
            # 特集の製品ごとに1行の価格確認リンク（2026-12-12 B案）。
            # リンク先は掲載元記事の既存の販売先リンクをそのまま使う。
            href = shop_links(tgt)[0][2]
            buy = (f'<a class="pd-buy" href="{e(href)}" target="_blank" '
                   f'rel="nofollow sponsored noopener">価格を確認 '
                   f'<span aria-hidden="true">›</span></a>')
        rev = ""
        if tgt:
            rev = (f'<a class="pd-review" href="{p}articles/{e(tgt["slug"])}.html">'
                   f'詳しいレビュー <span aria-hidden="true">→</span></a>')
        rows += f'''                <tr>
                  <th scope="row">{pick}{maker}<span class="pd-name">{it.get("name","")}</span></th>
                  <td class="pd-price">{it.get("price","")}</td>
                  <td>{it.get("note","")}</td>
                  <td class="pd-links">{buy}{rev}</td>
                </tr>
'''
    return f'''          <h2 id="sec-products">比較した商品</h2>
{paras(a.get("products_intro"))}          <p class="scroll-hint">← 横にスクロールできます →</p>
          <div class="table-scroll pd-table" tabindex="0" role="region" aria-label="商品の比較表">
            <table>
              <thead>
                <tr><th scope="col">商品</th><th scope="col">価格の目安</th><th scope="col">特徴</th><th scope="col">リンク</th></tr>
              </thead>
              <tbody>
{rows}              </tbody>
            </table>
          </div>
          <p class="pd-note">PR｜価格の目安は{e(confirm_date_label(a))}確認時点です。購入時点の価格・在庫は各販売ページでご確認ください。</p>
'''


def featured_in(a, p):
    """この商品を扱っている特集を探して、記事の下に置く導線にする。
       特集側の products[].slug を見て、逆向きにたどる。"""
    me = a["slug"]
    hits = [x for x in PUBLISHED
            if x["slug"] != me
            and any((it.get("slug") or "") == me for it in (x.get("products") or []))]
    if not hits:
        return ""
    cards = ""
    for x in hits[:3]:
        cards += (f'''            <a class="fi-card" href="{p}articles/{e(x["slug"])}.html">
              <span class="fi-label">特集</span>
              <span class="fi-title">{title_lines(x.get("list_title") or x["title"])}</span>
              <span class="fi-desc">{e(x.get("excerpt",""))}</span>
            </a>
''')
    return f'''          <h2 id="sec-featured-in">この商品を比較した特集</h2>
          <p>ほかの選択肢と並べて見たい場合は、こちらもあわせてどうぞ。</p>
          <div class="fi-grid">
{cards}          </div>
'''


def card(a, p, lead=False):
    """一覧の記事タイル。カテゴリー名はタグの行ではなく、見出しの右上に
       枠で囲んで置く（トップのタブの中の並びと同じ見え方にそろえる）。
       タグの行には、記事のタグと種類バッジだけが残る。"""
    tags = "".join(f'<span class="tag">{e(t)}</span>' for t in a.get("tags", [])[:1])
    cls = "card is-lead" if lead else "card"
    return f'''        <article class="{cls} reveal" data-cat="{a["category"]}" data-slug="{e(a["slug"])}" data-date="{e(a.get("date",""))}">
          <div class="card-thumb is-auto"><span class="card-flags" aria-hidden="true"></span>{thumb(a, p)}</div>
          <div class="card-body">
            <div class="card-tags">{tags}{kind_badge(a)}</div>
            <div class="card-head">
              <h3 class="card-title"><a class="card-stretch" href="{p}articles/{e(a["slug"])}.html">{title_lines(a.get("list_title") or a["title"])}</a></h3>
              <span class="cat-badge">{e(CAT_LABEL.get(a["category"], ""))}</span>
            </div>
            {card_rating(a)}
            <p class="card-desc">{e(a.get("excerpt",""))}</p>
            <span class="card-link" aria-hidden="true">詳細を見る</span>
          </div>
        </article>
'''

def dot_date(iso):
    """掲載日を「2026.08.31」の形で返す。タイルの右下に小さく置く用。"""
    t = str(iso or "").strip()
    return t[:10].replace("-", ".") if len(t) >= 10 else ""


def article_row(a, p, no=None, badge_on_thumb=False):
    """一覧の1行。トップのタブ（読まれている記事／本日のお勧めのモノ）と
       同じ形にそろえてある。

         ┌────────┐ 見出し
         │[カテゴリ│ ★★★★☆ 4.2
         │  ]写真  │ 一言の説明
         └────────┘                    2026.08.31

       写真は行の高さいっぱいに伸ばす（＝一言の下の線とそろう）。
       カテゴリーは見出しの右上（badge_on_thumb のときは写真の右上）、
       日付は右下。どちらもそれまで空いていた場所なので、行の高さは
       増えない。中身が同じ形なので、assets/main.js が組み立てる
       ランキングの行とも見た目が一致する。
       badge_on_thumb … True なら新着一覧ページと同じく、カテゴリーの札を
       常に写真の上に乗せる。"mobile" ならスマホ幅のときだけ写真の上、
       PC幅では今までどおり見出しの横（両方をマークアップに入れておき、
       CSSの画面幅で出し分ける）。"""
    sc = 0
    try:
        sc = float(a.get("rating", {}).get("score") or 0)
    except (TypeError, ValueError):
        sc = 0
    rating = ("" if sc <= 0 else
              f'<span class="arow-rating" aria-label="当サイト独自評価 {sc:g} / 5">'
              f'<span class="rate-own">{OWN_RATING_LABEL}</span>'
              f'<span aria-hidden="true">{stars(sc)}</span>'
              f'<b>{sc:g}</b></span>')
    catch = (f'<span class="arow-catch">{e(a.get("excerpt",""))}</span>'
             if a.get("excerpt") else "")
    d = dot_date(a.get("date"))
    date = f'<span class="arow-date">{e(d)}</span>' if d else ""
    rank = (f'<span class="arow-no arow-no-{no}">{no}</span>' if no else "")
    src, _ = visual_path(a, p)
    # tcls/tsrc 未定義で NameError になる既存不具合の修正（2026-12-11）。
    # src の選び方は変えず、枠属性だけ他カードと同じ形で付ける。
    tcls = ""
    tsrc = thumb_attrs(a, False, "")
    title = a.get("list_title") or a["title"]
    cat_label = e(CAT_LABEL.get(a["category"], ""))
    # カテゴリーの札の置き場所。
    #   badge_on_thumb=True … 写真の右上に乗せる（PCサイドの細い列だけ）
    #   それ以外          … PC幅は見出しの右、スマホ幅は日付の左（＝写真寄り）。
    #                        両方をマークアップに出し、CSSの画面幅で出し分ける。
    if badge_on_thumb:
        thumb_badge = f'<span class="cat-badge">{cat_label}</span>'
        head_badge = foot_badge = ""
    else:
        thumb_badge = ""
        head_badge = f'<span class="cat-badge is-head-badge">{cat_label}</span>'
        foot_badge = f'<span class="cat-badge is-foot-badge">{cat_label}</span>'
    return (
        f'          <li class="arow" data-cat="{a["category"]}" '
        f'data-slug="{e(a["slug"])}" data-date="{e(a.get("date",""))}">\n'
        f'            <a class="arow-link" href="{p}articles/{e(a["slug"])}.html">\n'
        f'              <span class="arow-thumb{tcls}"{tsrc}>'
        f'<img src="{e(src)}" alt="{e(title)}" loading="lazy" decoding="async" '
        f'width="1200" height="430">'
        f'<span class="card-flags" aria-hidden="true"></span>{rank}{thumb_badge}</span>\n'
        f'              <span class="arow-body">\n'
        f'                <span class="arow-head">'
        f'<span class="arow-title">{e(title)}</span>'
        f'{head_badge}</span>\n'
        f'                {rating}{catch}'
        f'<span class="arow-foot">{foot_badge}{date}</span>\n'
        f'              </span>\n'
        f'            </a>\n'
        f'          </li>\n')


def article_rows(items, p, numbered=False, badge_on_thumb=False):
    """記事の縦並び。トップの新着と、新着一覧ページで使う。"""
    if not items:
        return ('      <p class="empty-state">記事は準備中です。'
                '<a href="' + p + 'index.html">トップページ</a>から他の記事をご覧ください。</p>\n')
    rows = "".join(article_row(a, p, (i + 1) if numbered else None, badge_on_thumb)
                   for i, a in enumerate(items))
    return '        <ol class="arow-list">\n' + rows + '        </ol>\n'


def grid(items, p):
    if not items:
        return ('      <p class="empty-state">このカテゴリーの記事は準備中です。'
                '<a href="' + p + 'index.html">トップページ</a>から他の記事をご覧ください。</p>\n')
    return '      <div class="card-grid">\n' + "\n".join(card(a, p) for a in items) + '      </div>\n'

AFF = SITE.get("affiliate") or {}

SHOPS = [
    ("amazon",  "Amazon",            "amazon_url"),
    ("rakuten", "楽天市場",           "rakuten_url"),
    ("yahoo",   "Yahoo!ショッピング",  "yahoo_url"),
]


def affiliate_url(shop, target):
    """ショップごとのアフィリエイトリンクを組み立てる。
       IDが登録されていないショップは、そのまま商品ページへ送る。
         Amazon … Amazonアソシエイトの直リンク（associate_tag は別で付与済み）
         楽天   … 楽天アフィリエイト直参加
                  hb.afl.rakuten.co.jp/hgc/<ID>/?pc=<商品URL>&m=<商品URL>
         Yahoo! … バリューコマース経由
                  ck.jp.ap.valuecommerce.com/servlet/referral?sid=…&pid=…&vc_url=<商品URL>"""
    if shop == "amazon":
        return target
    enc = urllib.parse.quote(target, safe="")
    if shop == "rakuten":
        aid = str((AFF.get("rakuten") or {}).get("affiliate_id") or "").strip()
        if not aid:
            return target
        return f"https://hb.afl.rakuten.co.jp/hgc/{aid}/?pc={enc}&m={enc}"
    if shop == "yahoo":
        vc = AFF.get("yahoo") or {}
        sid = str(vc.get("vc_sid") or "").strip()
        pid = str(vc.get("vc_pid") or "").strip()
        if not (sid and pid):
            return target
        return ("https://ck.jp.ap.valuecommerce.com/servlet/referral"
                f"?sid={sid}&pid={pid}&vc_url={enc}")
    return target


def shop_links(a):
    """記事に入っている販売先を、ショップごとに返す。
       URLが入っていないショップは返さない（ボタンを出さない）。"""
    out = []
    for shop, label, key in SHOPS:
        target = (a.get(key) or "").strip()
        if shop == "amazon":
            # ASINからURLを作る／手入力のURLにもタグを付ける
            target = amazon_link(a) if (not target or a.get("asin")) else amazon_tagged(target)
        if not target:
            continue
        out.append((shop, label, affiliate_url(shop, target)))
    return out


# 本文中の商品名を、その記事の販売先リンクにする。
#   リンク先は Amazon → 楽天 → Yahoo! の順で最初に見つかったもの（shop_links の順）。
#   レビュー記事は本文の商品名、特集は掲載元記事と対応づけた商品名を
#   すべて対象にする。既存リンクの内側は触らず、二重リンクだけを避ける。
_PL_SPEC = re.compile(
    r"^(\d+(\.\d+)?(GB|TB|MB|L|W|mAh|cm|mm|m|ml|g|kg|K|Hz|V|A|in|inch|way|P|個|枚|本|型|インチ)"
    r"|\d+TYPE|DDR\d\w*|USB[\d.]*\w*|PC\d-\d+\w*|Wi-?Fi\d*|Bluetooth[\d.]*|BT[\d.]+"
    r"|HDMI[\d.]*|Type-?C|LED\d*|IPX?\d+|Gen\d+|[48]K|5G|\d+)$", re.I)
# 「◯◯用」「◯◯互換」のような付属品の記事では、題名の型番は本体の型番
# （ASUS T100HA交換用バッテリー の T100HA はノートPC）なので型番だけでは結ばない。
_PL_ACCESSORY = re.compile(r"用|互換|対応|ケース|カバー|フィルム|フィルター|バッテリー")
_PL_BOUND_L = r"(?<![A-Za-z0-9\-/])"
_PL_BOUND_R = r"(?![A-Za-z0-9\-/])"


def product_name_patterns(a):
    """本文で商品そのものを指している呼び方を、長いものから順に返す。
       題名の商品名そのもの（空白の有無は問わない）と、題名の型番。"""
    # 記事タイトルの評価語を商品名から取り除く。特に「利用者の声」が
    # 残ると、本文中の実際の商品名と一致せず、商品名リンクが欠落する。
    def clean_title(value):
        value = re.split(r"[｜|]", value or "")[0].strip()
        return re.sub(
            r"[\s　]*(徹底|正直)?(利用者の声|レビュー|口コミ|評判|評価).*$",
            "", value).strip()

    n = clean_title(a.get("title", ""))
    names = [n]
    # 特集で個別記事がまだない商品は、記事側に明示した型番・商品名を
    # 画像付きリンクの挿入位置の手がかりとして使う。
    names.extend(str(x).strip() for x in (a.get("product_names") or []) if str(x).strip())
    listed = clean_title(a.get("list_title", ""))
    if listed:
        names.append(listed)
    # 特集本文では、長い正式名称を「ブランド＋型番」やカテゴリ名だけで
    # 書くことがある。タイトル同士の共通部分から短い表記も追加する。
    compact = lambda value: re.sub(r"[\s　]", "", value)
    for longer, shorter in ((n, listed), (listed, n)):
        if longer and shorter and compact(longer).startswith(compact(shorter)):
            suffix = longer[len(shorter):].strip(" \u3000")
            if len(suffix) >= 4:
                names.append(suffix)
    if n and listed:
        cn, cl = compact(n), compact(listed)
        common = 0
        while common < min(len(cn), len(cl)) and cn[common] == cl[common]:
            common += 1
        if common >= 4:
            for suffix in (cn[common:], cl[common:]):
                if len(suffix) >= 4:
                    names.append(suffix)
    # 型番単独の本文表記も商品同定性が保てる場合に限ってリンク対象にする。
    for source in (n, listed):
        names.extend(re.findall(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9.-]{3,}(?![A-Za-z0-9])", source))
    names = [x for x in names if len(x) >= 4]
    # 英字の商品名に日本語の一般名詞が続く場合は、記事本文で使われる
    # ブランド・型番部分も商品名として扱う（例：GRANFORT JUSTRIGHT 敷布団）。
    for x in list(names):
        ascii_name = re.match(r"[A-Za-z][A-Za-z0-9.\-]*(?:\s+[A-Za-z][A-Za-z0-9.\-]*)*", x)
        if ascii_name and len(ascii_name.group(0)) >= 4:
            names.append(ascii_name.group(0).strip())
    if not _PL_ACCESSORY.search(n):
        names += [t for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-.]*[A-Za-z0-9]", n)
                  if len(t) >= 4 and re.search(r"\d", t) and re.search(r"[A-Za-z]", t)
                  and not _PL_SPEC.match(t)]
    # 本文では、型番を省いた商品名や「ブランドの〜」という自然な
    # 表記になることがある。商品名の末尾が型番なら、その短縮形と
    # ブランド助詞形も同じ商品として扱う。
    for x in list(names):
        parts = x.split()
        if len(parts) >= 3 and re.search(r"[A-Za-z0-9]", parts[-1]):
            short = " ".join(parts[:-1])
            if len(short) >= 4:
                names.append(short)
        if len(parts) >= 2:
            names.append(parts[0] + "の" + " ".join(parts[1:]))
    pats = []
    for x in sorted(set(names), key=len, reverse=True):
        body = r"\s*".join(re.escape(ch) for ch in x.replace("　", " ").split(" "))
        pats.append(_PL_BOUND_L + body + _PL_BOUND_R)
    return pats


def link_product_names(html, a):
    """本文中に出る商品名へ販売先リンクを付ける。

    商品名を段落ごとに1回だけに制限すると、特集ではリンクのない商品名が
    残る。地の文にある未リンクの商品名はすべて対象にし、特集ではその商品を
    最初に説明している段落の直前へ、対応する画像付き購入リンクを置く。
    """
    links = shop_links(a)
    if a.get("category") == "feature" and a.get("feature_covers"):
        # 特集は掲載元記事ごとに商品名と優先販売先を対応させる。
        by_slug = {x.get("slug"): x for x in ARTICLES}
        mapped = []
        for slug in a.get("feature_covers") or []:
            src = by_slug.get(slug)
            if not src or not shop_links(src):
                continue
            href = e(shop_links(src)[0][2])
            for pat in product_name_patterns(src):
                mapped.append((pat, href, slug, ""))
        if not mapped:
            return html
        mapped.sort(key=lambda x: len(x[0]), reverse=True)
        name_re = re.compile("|".join(x[0] for x in mapped), flags=re.I)
    elif links and kind_of(a) == "review":
        pats = product_name_patterns(a)
        if not pats:
            return html
        mapped = [(pat, e(links[0][2]), "", "") for pat in pats]
        name_re = re.compile("|".join(x[0] for x in mapped), flags=re.I)
    else:
        return html

    placed = set()
    # 本文中の商品名・ブランド名への自動リンクは減らす（2026-12-12 A案）。
    # 判断が固まった位置の「購入前の確認」ボックスへ集めるため、
    # 本文では商品ごとに最初の1回だけリンクにする。
    linked_hrefs = set()

    def one_chunk(chunk):

        def para(m):
            open_, inner, close = m.group(1), m.group(3), m.group(4)
            if ("cta-note" in open_ or "scroll-hint" in open_
                    or "prod-name" in open_ or "buy-confirm" in open_
                    or "bc-" in open_ or "pd-note" in open_
                    or "spec-buy" in open_):
                return m.group(0)
            parts = re.split(r"(<[^>]+>)", inner)
            def replace_text(text):
                def repl(mm):
                    target = ""
                    source_slug = ""
                    card = ""
                    for pat, mapped_href, slug, mapped_card in mapped:
                        if re.fullmatch(pat, mm.group(0), flags=re.I):
                            target, source_slug, card = mapped_href, slug, mapped_card
                            break
                    if not target or target in linked_hrefs:
                        return mm.group(0)
                    linked_hrefs.add(target)
                    return (f'<a class="plink" href="{target}" target="_blank" '
                            f'rel="nofollow sponsored noopener">{mm.group(0)}</a>')
                return name_re.sub(repl, text)

            in_anchor = False
            for i in range(len(parts)):
                part = parts[i]
                if part.startswith("<"):
                    if re.match(r"<a(?:\s|>)", part, flags=re.I):
                        in_anchor = True
                    elif re.match(r"</a\s*>", part, flags=re.I):
                        in_anchor = False
                elif not in_anchor:   # 既存リンクの内側では二重リンクを作らない
                    parts[i] = replace_text(part)
            if "<a class=\"plink\"" not in "".join(parts):
                return m.group(0)
            return open_ + "".join(parts) + close

        return re.sub(
            r"(<(p|li|td|th|summary|h2|h3|h4)(?:\s[^>]*)?>)(.*?)(</\2>)",
            para, chunk, flags=re.S | re.I)

    # 商品名の登場位置を維持するため、見出し単位の分割は残す。
    chunks = re.split(r"(?=<h2[\s>])", html)
    return "".join(one_chunk(c) for c in chunks)


def feature_product_cards_in_context(html, a, p):
    """特集本文で各商品を説明する段落の直前に、その商品の画像リンクを置く。

    商品カードだけを末尾にまとめる一覧は作らず、本文中で商品名が実際に
    登場した場合だけ対応カードを差し込む。商品名を記事に書けない候補は、
    根拠不足としてカードも出さない。
    """
    if a.get("category") != "feature":
        return html
    by_slug = {x.get("slug"): x for x in ARTICLES}

    def target_heading(src, pats, cover_index):
        """商品名が最も具体的に説明される特集見出しを選ぶ。

        冒頭の比較説明には全商品名が出ることがあるため、後続の個別説明
        が見つかる場合はそちらを優先する。特集ごとに見出しを固定する
        テンプレートにはせず、実際の本文から配置先を決める。
        """
        sections = a.get("sections") or []
        if not sections:
            return ""
        name_re = re.compile("|".join(pats), flags=re.I)
        scored = []
        for i, sec in enumerate(sections):
            text = " ".join([
                str(sec.get("heading") or ""),
                " ".join(str(x) for x in (sec.get("paras") or [])),
                str(sec.get("point") or ""),
                str(sec.get("aside") or ""),
            ])
            count = len(name_re.findall(text))
            if count:
                scored.append((i, count, str(sec.get("heading") or "")))
        if scored:
            # 同数なら本文の前の見出しを選び、商品の説明順を保つ。
            return max(scored, key=lambda x: (x[1], -x[0]))[2]

        # 本文では「クレーリナのアイブロウ」のように、掲載元記事の
        # 正式商品名を短く書くことがある。ブランド名とタグを補助語に
        # 使うが、FAQまで検索して配置先を決めることはしない。
        base_name = str(src.get("product_name") or src.get("title") or "")
        base_name = re.split(r"[｜|]", base_name, maxsplit=1)[0].strip()
        terms = []
        first = re.split(r"[\s　]+", base_name, maxsplit=1)[0].strip()
        if len(first) >= 2:
            terms.append(first)
        generic = {"公式", "レビュー", "口コミ", "評判", "選び方", "比較",
                   "利用者", "仕様", "確認", "購入前"}
        for tag in src.get("tags") or []:
            tag = str(tag).strip()
            if len(tag) >= 2 and tag not in generic and tag not in terms:
                terms.append(tag)
        relaxed = []
        for i, sec in enumerate(sections):
            text = " ".join([
                str(sec.get("heading") or ""),
                " ".join(str(x) for x in (sec.get("paras") or [])),
                str(sec.get("point") or ""),
                str(sec.get("aside") or ""),
            ])
            hits = sum(1 for term in terms if term and term in text)
            if hits:
                relaxed.append((i, hits, str(sec.get("heading") or "")))
        if relaxed:
            best = max(relaxed, key=lambda x: (x[1], -x[0]))
            # ブランドだけが共通する記事では誤配置しやすいので、
            # 補助語が2つ以上一致した場合だけ採用する。
            if best[1] >= 2:
                return best[2]

        # 特集の掲載順と本文の個別説明が1対1で並ぶ場合に限り、最後の
        # 安全なフォールバックとして同じ順番の見出しへ置く。
        if len(sections) == len(a.get("feature_covers") or []) and cover_index < len(sections):
            return str(sections[cover_index].get("heading") or "")
        return ""

    covers = a.get("feature_covers") or []
    for cover_index, slug in enumerate(covers):
        src = by_slug.get(slug)
        # 商品カードは、実物として確認できた公式画像または楽天/Yahoo画像
        # がある商品だけを対象にする。自動生成画像で件数を水増ししない。
        if not src or not shop_links(src) or not shop_image(src)[0]:
            continue
        card = product_card(src, p, with_img=True, feature_card=True)
        if not card:
            continue
        pats = product_name_patterns(src)
        if not pats:
            continue
        name_re = re.compile("|".join(pats), flags=re.I)
        heading = target_heading(src, pats, cover_index)
        if not heading:
            continue
        inserted = [False]

        # 全商品の比較を行う冒頭段落ではなく、対象商品の説明見出しだけを
        # 探す。これにより画像リンクが一箇所に縦積みされない。
        chunks = re.split(r"(?=<h2[\s>])", html)

        def before_product(m):
            if inserted[0]:
                return m.group(0)
            attrs, inner = m.group(1), m.group(2)
            if "prod-name" in attrs:
                return m.group(0)
            plain = re.sub(r"<[^>]+>", "", inner)
            if not name_re.search(plain):
                return m.group(0)
            inserted[0] = True
            return card + m.group(0)

        def apply_to_chunk(chunk):
            hs = re.search(r"<h2[^>]*>(.*?)</h2>", chunk, flags=re.S | re.I)
            plain_h = re.sub(r"<[^>]+>", "", hs.group(1)).strip() if hs else ""
            if plain_h != heading:
                return chunk
            out = re.sub(r"<p([^>]*)>(.*?)</p>", before_product, chunk,
                         flags=re.S | re.I)
            if inserted[0]:
                return out
            # 商品名を短く書いた本文では、対象見出しの最初の段落の前へ
            # 置く。対象外の見出しやFAQへ流すことはしない。
            m = re.search(r"<p(?:\s[^>]*)?>|<li(?:\s[^>]*)?>", out,
                          flags=re.S | re.I)
            if not m:
                return out
            inserted[0] = True
            return out[:m.start()] + card + out[m.start():]

        html = "".join(apply_to_chunk(chunk) for chunk in chunks)
        # 見出しに本文が無い場合はカードを挿入しない。ビルド時の
        # validate_feature_cards が件数不足として公開を止める。
    return html


# 1記事に置くボタン列は3か所まで。
#   上部（目次の下）と下部（まとめ）は位置を固定。
#   中間の1か所だけ、記事ごとに置き場所を選べる（cta_position）。
# 商品画像つきのリンクカードはこの3か所には数えない。
_cta_mid_used = [False]   # 中間を出したか。render_article() で戻す


def cta_mid_at(a):
    """中間ボタンの置き場所。記事の cta_position で指定する。
         "spec"      … スペック表の下（既定）
         "section:N" … N番目の見出しの直後
         "voices"    … 「気になる点と、その対策」の直後
         "none"      … 中間は置かない
       指定が読めないときは既定に倒す。"""
    v = str(a.get("cta_position") or "spec").strip()
    if v.startswith("section:"):
        n = v.split(":", 1)[1].strip()
        return ("section", int(n)) if n.isdigit() else ("spec", 0)
    if v in ("spec", "voices", "none"):
        return (v, 0)
    return ("spec", 0)


def shop_buttons_mid(a, where, idx=0, note=""):
    """中間の置き場所に来たときだけボタンを出す。1記事につき1回まで。"""
    if _cta_mid_used[0]:
        return ""
    want, wi = cta_mid_at(a)
    if want != where or (where == "section" and wi != idx):
        return ""
    out = shop_buttons(a, note)
    if out:
        _cta_mid_used[0] = True
    return out


def pr_note(a):
    """記事内の広告開示。販売先リンク（アフィリエイト）を持つ記事にだけ、
       冒頭の商品カード（最初の購入リンク）の直後、結論ボックスより前に
       1行だけ置く。

       景品表示法の「一般消費者が広告であることを判別できる表示」と、
       Amazonアソシエイト運営規約が求めるアソシエイト表記の両方を、
       この1行で満たす。フッターにも同じ趣旨の表記があるが、そちらは
       サイト全体の告知で、リンクの近くではない。

       重複を増やさないよう、1記事につきここ1か所だけに出す
       （購入ボタンは記事内に最大3か所あるが、そこには繰り返さない）。"""
    if not shop_links(a):
        return ""
    # 自動改行任せだと「適格販売によ／り」のように文節の途中で折り返る
    # ことがある（word-break:auto-phrase は対応していない環境だと効かない）。
    # 文節ごとに white-space:nowrap の塊にして、どの画面幅でも
    # 塊の中では絶対に割れない・塊と塊の間でだけ折り返るようにする。
    chunks = ["本ページには広告（アフィリエイトリンク）が含まれます。", "<br>",
              "Amazonのアソシエイトとして、", f"{e(NAME)}は", "適格販売により",
              "収入を得ています。",
              '<a href="../advertising.html">広告掲載について</a>']
    body = "".join(c if c == "<br>" else f'<span class="nowrap-ph">{c}</span>'
                   for c in chunks)
    return f'        <p class="cta-note cta-note-top">{body}</p>\n'


def price_note(a):
    """価格・在庫についての断り書き。文面はアソシエイト・プログラム運営規約が
       指定しているものに合わせる。表示した日付も併せて出す（記事に価格を
       書いていなくても、リンク先の価格を指しているため一律で置く）。

       価格を実際に載せている記事では、その価格を取った日を使う。
       記事の更新日のままだと、商品カードに「¥13,800（9月20日時点）」と
       出しながら断り書きは「8月31日時点」になり、どちらの日付の値段を
       見せられているのか分からなくなる。"""
    when = [str(a.get("updated") or a.get("date") or "")]
    st = a.get("review_stats")
    if isinstance(st, dict) and st.get("checked"):
        when.append(str(st["checked"]))
    d = jp_date(max(x for x in when if x) if any(when) else "")
    when = f"{d}時点" if d else "記事の最終確認日時点"
    return ("※ 価格および在庫状況は" + when + "のものであり、変更される場合があります。"
            "本商品の購入においては、購入の時点で Amazon.co.jp に表示されている"
            "価格および在庫状況に関する情報が適用されます。")


_buy_confirm_count = [0]   # 「購入前の確認」ボックスの通し番号。render_article() で戻す

SHOP_CONFIRM_SUB = {
    "amazon": "単品／セットの違いも販売ページで確認",
    "rakuten": "公式店の利用者の声もあわせて確認",
    "yahoo": "ポイント条件は各自の条件で確認",
}


def shop_buttons(a, note=""):
    """「購入前の確認」ボックス（2026-12-12 A案）。

    結論直下／判断軸の後（中間）／まとめの後の最大3か所に置く。
    価格・評価・口コミ件数と3モールの確認ボタンを1か所にまとめ、
    ボタン文言は「価格と在庫を確認」にそろえる。価格・在庫は
    断定せず、確認日と「購入時点の価格・在庫は各販売ページで
    ご確認ください」を必ず添える。リンク生成は既存の shop_links()
    のまま（楽天・Yahoo!も既存の記事リンクと同じ扱い）。"""
    links = shop_links(a)
    if not links:
        return ""
    _buy_confirm_count[0] += 1
    n = _buy_confirm_count[0]
    box_id = "buy-confirm" if n == 1 else f"buy-confirm-{n}"
    name = a.get("product_name") or a.get("title", "").split("｜")[0].strip()
    st = card_stats_data(a)
    nums = ""
    if st.get("p"):
        nums += f'<span class="bc-price">¥{st["p"]:,}</span>'
    if st.get("r"):
        nums += f'<span class="bc-star">★{st["r"]:.2f}</span>'
    if st.get("n"):
        nums += f'<span class="bc-n">口コミ{st["n"]:,}件</span>'
    btns = ""
    for shop, label, href in links:
        sub = SHOP_CONFIRM_SUB.get(shop, "販売ページで条件を確認")
        btns += (f'            <a class="bc-btn is-{shop}" href="{e(href)}" '
                 f'target="_blank" rel="nofollow sponsored noopener">'
                 f'<span class="bc-dot" aria-hidden="true"></span>'
                 f'<span class="bc-btn-text"><span class="bc-btn-main">'
                 f'{e(label)}で価格と在庫を確認</span>'
                 f'<span class="bc-btn-sub">{e(sub)}</span></span>'
                 f'<span class="bc-arrow" aria-hidden="true">›</span></a>\n')
    fit_note = ""
    if (a.get("not_for") or {}).get("items"):
        fit_note = ('          <p class="bc-fit-note">※ 向いていない条件に'
                    '当てはまる場合は、購入前に適合確認を済ませてください。</p>\n')
    return f'''        <section class="buy-confirm" id="{box_id}" aria-label="購入前の確認">
          <div class="bc-head"><span class="bc-title">購入前の確認</span><span class="bc-pr">PR</span></div>
          <p class="bc-name">{e(name)}{nums}</p>
          <p class="bc-asof">価格・評価は{e(confirm_date_label(a))}確認時点です。購入時点の価格・在庫は各販売ページでご確認ください。</p>
          <div class="bc-btns">
{btns}          </div>
{fit_note}        </section>
'''

def shop_image(a):
    """本文の商品カードに出す「実物の商品写真」。

       モールのAPIが返した画像URLを、そのまま参照して表示する（ホットリンク）。
       自サイトへ保存して配り直すことはしない（各モールの規約で不可）。

       規約上、画像は取得元のモールへのリンクとともに出す必要がある。
       写真だけ楽天・リンク先はAmazon、という組み合わせにならないよう、
       写真とリンク先を必ず組にして返す。そのショップのボタンが
       出ていない記事では、写真も使わない。

       返り値は (画像URL, リンク先, ショップ名)。無ければ空。"""
    official = str(a.get("official_product_image") or "").strip()
    if official.startswith("http"):
        href = str(a.get("official_url") or "").strip()
        if href.startswith("http"):
            return official, href, "official"
    imgs = a.get("shop_images") or {}
    links = {s: href for s, _label, href in shop_links(a)}
    # Amazonは使わない。PA-APIライセンス契約 13(n) が
    #   「画像で構成される商品関連コンテンツを保存またはキャッシュしてはいけません」
    #   「画像で構成される商品関連コンテンツへのリンクについては最長24時間保存することができます」
    # としており、ビルドしたHTMLを何日も配信するこのサイトでは条件を満たせない
    # （URLをファイルに焼き込んだ時点で24時間を超えて保存することになる）。
    for shop in ("rakuten", "yahoo"):
        url = str(imgs.get(shop) or "").strip()
        if not url.startswith("http") or shop not in links:
            continue
        # 本文の商品カードも、明示的に取得不能と判定したURLだけを除外する。
        if (a.get("shop_images_verified") or {}).get(shop) is False:
            continue
        return shop_image_size(url, shop), links[shop], shop
    return "", "", ""


def shop_image_size(url, shop):
    """楽天のサムネイルURLは ?_ex=128x128 のように寸法が付いてくる。
       APIが返すのは一覧用の小さい絵なので、そのまま出すとカードでぼやける。
       寸法だけを差し替えて、同じ画像の大きい版を指す。
       （画像そのものは楽天のサーバのまま。加工はしていない）"""
    if shop != "rakuten" or "_ex=" not in url:
        return url
    return re.sub(r"_ex=\d+x\d+", "_ex=600x600", url)


SHOP_IMAGE_CREDIT = {
    "official": "商品写真：メーカー公式",
    "rakuten": "商品写真：楽天市場",
    "yahoo": "商品写真：Yahoo!ショッピング",
}

SHOP_JA = {"rakuten": "楽天市場", "yahoo": "Yahoo!ショッピング"}


def shop_stats(a):
    """記事が持っている販売情報（価格・口コミ件数・平均★）を行にして返す。

       中身は tools/fetch_reviews.py と tools/make_drafts.py が入れた
       review_stats。楽天・Yahoo!の公式APIが正規に返す値そのもので、
       このサイトが記事に載せられる数少ない一次データにあたる。

       出すのは、そのショップのボタンが実際に出ている記事だけ。写真と
       同じ決まりで、リンクの無いモールの数字は出さない（「楽天の価格を
       見てAmazonのボタンを押す」という読み違いを起こさないため）。
       Amazonは対象外——PA-APIの利用資格が無いあいだ、価格を機械で
       取ってくる正規の手段が無く、アソシエイト・プログラム運営規約も
       APIを経由しない価格の表示を認めていない。"""
    st = a.get("review_stats") or {}
    if not isinstance(st, dict):
        return ""
    links = {shop for shop, _l, _h in shop_links(a)}
    rows = []
    priced = False
    for shop in ("rakuten", "yahoo"):
        v = st.get(shop)
        if not isinstance(v, dict) or shop not in links:
            continue
        bits = ""
        if v.get("price"):
            priced = True
            ship = "送料込" if v.get("postage_included") else "送料別"
            bits += (f'<span class="ps-price">¥{int(v["price"]):,}</span>'
                     f'<span class="ps-ship">{ship}</span>')
        count = verified_review_stat(v)
        if count:
            avg = float(v.get("average") or 0)
            star = f'<span class="ps-star">★{avg:.2f}</span>' if avg else ""
            bits += (f'<span class="ps-rv">{star}'
                     f'<span class="ps-n">口コミ{count:,}件</span></span>')
        if bits:
            rows.append(f'<li class="is-{shop}">'
                        f'<span class="ps-shop">{e(SHOP_JA[shop])}</span>{bits}</li>')
    if not rows:
        return ""
    d = jp_date(str(st.get("checked") or ""))
    when = f"{d}時点" if d else "最終確認日時点"
    # 価格を出していない記事に「価格は変動します」と添えると、
    # どこにも無い数字の話をしていることになる。
    tail = "価格は変動します。" if priced else ""
    return ('          <ul class="prod-stats">' + "".join(rows) + "</ul>\n"
            f'          <p class="prod-asof">各モールの商品情報より'
            f'（{e(when)}）。{tail}</p>\n')


def product_card(a, p, eager=False, with_img=True, feature_card=False):
    """商品画像つきのリンクカード。写真・商品名・販売先ボタンをまとめる。
       本文中のボタン3か所とは別枠なので、数には数えない。

       with_img=False のときは写真を出さない。すぐ上のアイキャッチと
       同じ写真が並ぶと、スマホでは同じ画像が2枚重なって見えるため。"""
    links = shop_links(a)
    if not links:
        return ""
    # モールが返した実物の商品写真が最優先。次に記事のアイキャッチ、
    # それも無ければカード一覧と同じ自動生成SVGを使う。
    # 画像が無いという理由だけで購入導線を落とさない。
    ext_url, ext_href, ext_shop = shop_image(a) if with_img else ("", "", "")
    links_by_shop = {shop: href for shop, _label, href in links}
    # AIで作った絵はここでは使わない。AIはその商品の実物を知らないので、
    # 品目だけが合った別の物を描く。商品カードは「この商品を買う」ための
    # 枠なので、別の物の絵を置くと 読む人を誤らせる。
    # モールの実物写真が無いときは、記事名を入れた自動生成の絵にする。
    auto = auto_svg(a, p)
    src = e(ext_url) if ext_url else auto
    # 商品名。無ければ記事タイトルの「｜」より前を使う（後半は補足なので落とす）
    name = a.get("product_name") or a.get("title", "").split("｜")[0].strip()
    first = links[0][2]
    btns = ""
    for shop, label, href in links:
        btns += (f'            <a class="btn-shop is-{shop}" href="{e(href)}" '
                 f'target="_blank" rel="nofollow sponsored noopener">'
                 f'{icon("cart", "btn-icon")}<span>{e(label)}</span></a>\n')
    lazy = "" if eager else 'loading="lazy" '
    note = ""
    if ext_url:
        # 出品者が用意した写真は正方形・白背景が多い。切り取らずに収める。
        # 参照元にページのURLを渡さない（referrerpolicy）。
        # 差し替え・削除で消えたときは、記事のアイキャッチに戻す。
        fallback = auto
        t_cls, t_href = "prod-thumb is-shop", ext_href
        t_img = (f'<img src="{src}" alt="{e(name)}" {lazy}decoding="async" '
                 f'referrerpolicy="no-referrer" '
                 f'onerror="this.onerror=null;this.src=\'{fallback}\';'
                 f'this.closest(\'.prod-thumb\').classList.remove(\'is-shop\')">')
        note = f'<span class="pc-src">{e(SHOP_IMAGE_CREDIT.get(ext_shop, ""))}</span>'
    else:
        t_cls, t_href = "prod-thumb", first
        t_img = (f'<img src="{src}" alt="{e(name)}" {lazy}decoding="async" '
                 f'width="800" height="450">')
    # ページを開いたあと、assets/main.js がAmazonの写真へ差し替える。
    # 差し替わったら、写真のリンク先もAmazonへ移す（写真は、その写真を
    # 出したところへリンクする決まりのため）。
    asin = str(a.get("asin") or "").strip()
    amz = links_by_shop.get("amazon", "")
    t_at = (f' data-asin="{e(asin)}"' if asin else "")
    t_at += (f' data-amz="{e(amz)}"' if asin and amz else "")
    thumb = f'''
          <a class="{t_cls}" href="{e(t_href)}"{t_at} target="_blank" rel="nofollow sponsored noopener">
            {t_img}
          </a>''' if with_img else ""
    cls = "prod-card" if with_img else "prod-card is-noimg"
    slug_attr = (f' data-product-slug="{e(a.get("slug"))}"'
                 if feature_card and a.get("slug") else "")
    if feature_card:
        # 特集では製品ごとに1行の価格確認リンク（2026-12-12 B案）。
        # モール別ボタンは並べず、既存の販売先リンクへ1行で送る。
        links_html = (f'            <p class="feature-buy-row">'
                      f'<a class="pd-buy" href="{e(first)}" target="_blank" '
                      f'rel="nofollow sponsored noopener">価格を確認 '
                      f'<span aria-hidden="true">›</span></a>'
                      f'<span class="spec-buy-note">PR｜{e(confirm_date_label(a))}'
                      f'確認時点。購入時点の価格・在庫は販売ページで'
                      f'ご確認ください。</span></p>\n')
    else:
        links_html = (f'            <div class="prod-links is-n{min(len(links), 3)}">\n'
                      f'{btns}            </div>\n')
    return f'''        <div class="{cls}"{slug_attr}>{thumb}
          <div class="prod-body">
            <p class="prod-name"><a class="plink" href="{e(first)}" target="_blank" rel="nofollow sponsored noopener">{e(name)}</a></p>{note}
{shop_stats(a)}{links_html}            <p class="prod-note">{e(price_note(a))}</p>
          </div>
        </div>
'''


def feature_product_cards(a, p):
    """特集商品を「画像付きリンク→商品ごとの説明」の順で出す。

    商品カードだけを先に一覧化すると、どの説明がどの商品に対応するか
    分かりにくくなる。掲載元記事の要約をカード直後に置き、商品単位で
    用途・確認点へ進める構成にする。
    """
    if a.get("category") != "feature":
        return ""
    by_slug = {x.get("slug"): x for x in ARTICLES}
    cards = []
    for slug in a.get("feature_covers") or []:
        src = by_slug.get(slug)
        if not src or not shop_links(src):
            continue
        card = product_card(src, p, with_img=True)
        explanation = (src.get("excerpt") or src.get("description") or "").strip()
        if explanation:
            card += (f'        <p class="feature-product-explanation">'
                     f'{e(explanation)}</p>\n')
        cards.append(card)
    if not cards:
        return ""
    return ('          <h2 id="sec-feature-products">紹介商品を順番に確認する</h2>\n'
            '          <div class="feature-product-cards">\n'
            + "\n".join(cards)
            + '\n          </div>\n')


def cta(url, label, note=""):
    n = f'\n          <p class="cta-note">{e(note)}</p>' if note else ""
    return f'''        <div class="cta-wrap">
          <a class="btn-amazon" href="{e(url)}" target="_blank" rel="nofollow sponsored noopener">
            <span class="cart">{icon("cart", "btn-icon")}</span>{e(label)}
          </a>{n}
        </div>
'''

# 星の評価は、利用者の声の平均ではなく、こちらで採点したもの。
# どこの評価なのかが分かるよう、星の左にこの札を必ず添える。
OWN_RATING_LABEL = "当サイト独自評価"


def stars(n):
    n = int(round(float(n or 0)))
    return "★" * n + "☆" * (5 - n)


def card_rating(a):
    """一覧カード用の小さな星評価。score が無い記事では何も出さない。"""
    sc = 0
    try:
        sc = float(a.get("rating", {}).get("score") or 0)
    except (TypeError, ValueError):
        sc = 0
    if sc <= 0:
        return ""
    return (f'<span class="card-rating" aria-label="当サイト独自評価 {sc} / 5">'
            f'<span class="rate-own">{OWN_RATING_LABEL}</span>'
            f'<span class="cr-stars" aria-hidden="true">{stars(sc)}</span>'
            f'<span class="cr-score">{sc:g}</span></span>')

# ============================================================ 記事ページ
def li_html(x):
    """箇条書きの1項目を組む。ライターは文字列でも
       {"title": ..., "text": ...} でも返してくるので、両方受ける。
       辞書のまま文字列に混ぜると、Pythonの辞書表記が
       そのまま記事に出てしまうため、ここで必ず通す。"""
    if isinstance(x, dict):
        t = str(x.get("title") or "").strip()
        b = str(x.get("text") or x.get("body") or "").strip()
        if t and b:
            return f'<b class="li-t">{mark(t)}</b><span class="li-b">{mark(b)}</span>'
        return mark(t or b)
    return mark(str(x))


_MARK_RE = __import__("re").compile(r"==([^=]+)==")


def mark(s):
    """本文中の ==重要語== を蛍光ペン風マーカーに変える。
       ライターは <strong>/<em> と ==…== だけで強調を指定する。"""
    if not s:
        return s
    return _MARK_RE.sub(r'<mark class="hl">\1</mark>', str(s))


def paras(v, cls=""):
    """文字列でも配列でも受け取り、段落に組む。
       ライターの地の文はここを通す。改行だけの段落は捨てる。"""
    if not v:
        return ""
    items = v if isinstance(v, list) else [v]
    c = f' class="{cls}"' if cls else ""
    # 文字列以外（書きかけの {} や null）は捨てる。str() を通すと "{}" が
    # そのまま段落として出てしまい、実際に本文に「{}」が表示されていた。
    return "".join(f"          <p{c}>{mark(t)}</p>\n"
                   for t in items if isinstance(t, str) and t.strip())


def official_link(a):
    """メーカー公式の製品ページへの参照リンク。
       販売リンク（アフィリエイト）ではないので sponsored は付けず、
       nofollow の通常リンクとして出す。仕様の一次情報の出どころを示す。
       公式ページの og:title / og:image が取れていれば、LINEやSlackの
       リンクプレビューと同じ考え方でカード表示にする
       （サイト側が共有・引用向けに公開している値なので、これは
       スクリーンショットの無断転載とは別物）。取れていなければ
       これまで通りのテキストリンクにフォールバックする。"""
    url = (a.get("official_url") or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        return ""
    label = e(a.get("official_label") or "メーカー公式サイトで仕様を確認する")
    note = ('<span class="official-ref-note">'
            '（この記事の仕様は公式の公表値を基にしています）</span>')
    img = (a.get("official_ogp_image") or "").strip()
    title = (a.get("official_ogp_title") or "").strip()
    if img.startswith("http://") or img.startswith("https://"):
        try:
            host = urllib.parse.urlparse(url).netloc
        except ValueError:
            host = ""
        return (f'          <a class="official-ogp" href="{e(url)}" '
                f'target="_blank" rel="nofollow noopener">'
                f'<span class="official-ogp-thumb">'
                f'<img src="{e(img)}" alt="{e(title)}" loading="lazy" decoding="async"></span>'
                f'<span class="official-ogp-body">'
                f'<span class="official-ogp-title">{e(title) or label}</span>'
                f'<span class="official-ogp-host">{e(host)} '
                f'<span aria-hidden="true">↗</span></span></span></a>\n'
                f'          <p class="official-ref-note-only">{note}</p>\n')
    return (f'          <p class="official-ref">'
            f'<a href="{e(url)}" target="_blank" rel="nofollow noopener">'
            f'{label} <span aria-hidden="true">↗</span></a>'
            f'{note}</p>\n')


# ---- 過去に書いた記事への差し込みリンク ----------------------
# 本文に、すでに書いてある商品の名前が出てきたら、その記事へ送る。
# 手で貼り直す運用にすると必ず貼り漏れるので、組み立てのときに入れる。

_NAME_TAIL = re.compile(
    r"[\s\u3000]*(徹底|正直)?(レビュー|口コミ(分析)?|評価|選び方|比較|"
    r"買い時カレンダー|ガイド)$")
# 「加湿器の選び方」→「加湿器の」のように助詞が残ると、文の途中で
# 切れたリンクになる。末尾の助詞は落とす。
_NAME_JOSHI = re.compile(r"[のなにをはがでとへも]+$")


# 一般名として使ってはいけない語。「口コミ」「上位機」のような
# どの記事にも出てくる言葉をリンクにすると、本文が青くなるだけで
# 押す理由が伝わらない。
_TAIL_STOP = {"口コミ", "上位機", "評判", "本音", "違い", "使い方", "選び方",
              "電気代", "静音性", "実力", "実際", "感想", "比較", "まとめ",
              "おすすめ", "分析", "評価", "レビュー", "ガイド"}


def product_key(a):
    """記事が扱っている物の名前。タイトルの「｜」より前から、
       末尾の「レビュー」「口コミ」などと助詞を落として取り出す。
       「口コミ評価」のように重なっているときは、無くなるまで落とす。"""
    t = (a.get("list_title") or a.get("title", "")).split("｜")[0].strip()
    while True:
        t2 = _NAME_JOSHI.sub("", _NAME_TAIL.sub("", t).strip()).strip()
        if t2 == t:
            return t
        t = t2


def product_keys(a):
    """その記事に当てる語。商品名そのものと、その末尾の一般名。

       本文は「象印 CK-AX08 蒸気レスケトル」と型番まで書くより、
       「蒸気レスケトル」と書くほうが多い。商品名だけで待っていると
       ほとんど当たらないので、末尾の一般名も拾う。
       英数字を含む語（型番・ブランド）は一般名として使わない。"""
    k = product_key(a)
    keys = [k] if k else []
    tail = k.split()[-1] if k else ""
    if (tail and tail != k and len(tail) >= 3
            and tail not in _TAIL_STOP
            and not re.search(r"[A-Za-z0-9]", tail)):
        keys.append(tail)
    return keys


def _link_targets(cur_slug, p):
    """差し込み先の一覧。長い名前から先に当てる（短い名前が
       長い名前の一部を食ってしまわないようにするため）。"""
    out = []
    for x in PUBLISHED:
        if x["slug"] == cur_slug:
            continue
        for k in product_keys(x):
            # 短すぎる語は、関係のない文にまで当たるので使わない。
            # 漢字・かなは1文字あたりの情報量が多いので3文字から、
            # 英字まじりは4文字から拾う。
            least = 3 if not re.search(r"[A-Za-z0-9]", k) else 4
            if len(k) < least:
                continue
            out.append((k, f'{p}articles/{e(x["slug"])}.html',
                        x.get("list_title") or x["title"]))
    out.sort(key=lambda t: -len(t[0]))
    return out


# 差し込むのは、地の文（段落と箇条書き）の中だけ。
#   ・見出し・表・ボタン・図の説明には入れない
#   ・すでにリンクの中には入れない（押し先が二重になる）
#   ・関連記事のタイルや商品名の札など、それ自体が別のリンクに
#     なっている部品にも入れない（class で見分ける）
_SKIP_TAGS = ("a", "h1", "h2", "h3", "h4", "h5", "script", "style",
              "table", "button", "figcaption", "summary")
_SKIP_CLASS = ("card-", "prod-", "spec", "cta", "next-", "fi-", "tag",
               "btn", "flag", "badge", "arow", "rank-", "today-", "deal")
# 地の文が入っているのはここだけ。商品カードや関連記事のタイルは
# この外にあるか、上の class で弾かれる。
_BODY_CLASS = "article-body"
_OK_TEXT_TAGS = ("p", "li")
_TAG_RE = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)([^>]*)>")
_CLASS_RE = re.compile(r'class="([^"]*)"')
_VOID = {"br", "img", "hr", "input", "meta", "link", "source", "wbr"}


def link_past_articles(html_body, cur_slug, p, limit=5):
    """本文のHTMLを流し見して、まだリンクになっていない地の文に
       過去記事の商品名が出てきたら、そこを1回だけリンクにする。
       同じ記事へは1回まで、1本の記事で {limit} 本まで。"""
    targets = _link_targets(cur_slug, p)
    if not targets:
        return html_body
    used, made = set(), [0]
    stack = []          # [(タグ名, 入れてよい場所か, 本文の器か)]

    def linkable():
        """いま見ている場所が、本文の地の文の中かどうか。
           ・article-body の中にいる（商品カードや関連記事の外）
           ・段落か箇条書きの中にいる
           ・避けたいタグ／部品の中にはいない
           の3つがそろったときだけ差し込む。"""
        inside_body = False
        in_text = False
        for name, ok, is_body in stack:
            if not ok:
                return False
            if is_body:
                inside_body = True
            if name in _OK_TEXT_TAGS:
                in_text = True
        return inside_body and in_text

    def link_text(text):
        for key, url, title in targets:
            if made[0] >= limit or key in used:
                continue
            i = text.find(key)
            if i < 0:
                continue
            used.add(key)
            made[0] += 1
            a = (f'<a class="past-link" href="{url}" '
                 f'title="{e(title)}">{e(key)}</a>')
            return text[:i] + a + link_text(text[i + len(key):])
        return text

    out, pos = [], 0
    for m in _TAG_RE.finditer(html_body):
        if m.start() > pos:
            chunk = html_body[pos:m.start()]
            out.append(link_text(chunk) if linkable() else chunk)
        name, attrs = m.group(2).lower(), m.group(3)
        if not m.group(1) and name not in _VOID and not attrs.rstrip().endswith("/"):
            cm = _CLASS_RE.search(attrs)
            cls = cm.group(1) if cm else ""
            # class で弾くのは、本文の器（article-body）に入ってから。
            # 本文を包んでいる外側の器（card-surface など）まで
            # 名前で弾くと、中身がまるごと対象外になってしまう。
            in_body = any(is_body for _, _, is_body in stack)
            ok = name not in _SKIP_TAGS
            if ok and in_body and any(w in cls for w in _SKIP_CLASS):
                ok = False
            stack.append((name, ok, _BODY_CLASS in cls))
        elif m.group(1):
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][0] == name:
                    del stack[i:]
                    break
        out.append(m.group(0))
        pos = m.end()
    tail = html_body[pos:]
    out.append(link_text(tail) if linkable() else tail)
    return "".join(out)


_REL_CACHE = {}


def related_map():
    """記事どうしのリンク先を決める。

       以前は「同じカテゴリー→残り」を新しい順に3本取っていた。
       この形だと毎回いちばん新しい記事が選ばれ、1本の記事に17本集まる
       一方で、どこからもリンクされない記事が7本できていた。
       リンクされない記事は、クローラーが辿りにくく評価も渡らない。

       ここでは近さで並べたうえで、同じくらい近い候補が並んだときは
       まだリンクの少ない記事を先に選ぶ。全記事がほぼ均等に
       リンクを受け取る。"""
    if _REL_CACHE:
        return _REL_CACHE
    inbound = {a["slug"]: 0 for a in PUBLISHED}

    def near(a, b):
        """近さ。小分類まで同じ＞大分類が同じ＞タグが重なる、の順。"""
        s = 0
        if b["category"] == a["category"]:
            s += 2
            if b.get("sub") and b.get("sub") == a.get("sub"):
                s += 2
        s += min(len(set(a.get("tags") or []) & set(b.get("tags") or [])), 3)
        return s

    for a in PUBLISHED:
        cands = [b for b in PUBLISHED if b["slug"] != a["slug"]]
        # 近い順。同じ近さなら、まだリンクされていない記事を先に。
        # slug を最後に入れて、毎回同じ結果になるようにする。
        cands.sort(key=lambda b: (-near(a, b), inbound[b["slug"]], b["slug"]))
        picked = cands[:3]
        for b in picked:
            inbound[b["slug"]] += 1
        _REL_CACHE[a["slug"]] = picked
    return _REL_CACHE


def _ld_text(value):
    """構造化データ用に、画面表示と同じ文章をプレーンテキスト化する。"""
    if isinstance(value, list):
        value = " ".join(_ld_text(v) for v in value)
    elif isinstance(value, dict):
        value = " ".join(_ld_text(value.get(k)) for k in ("title", "text")
                         if value.get(k))
    text = re.sub(r"<[^>]+>", "", str(value or ""))
    text = text.replace("==", "")
    return re.sub(r"\s+", " ", text).strip()


def _ld_notes(items):
    """画面に出ている良い点／気になる点を ItemList にする。"""
    notes = []
    for item in items or []:
        text = _ld_text(item)
        if text and text not in notes:
            notes.append(text)
    if not notes:
        return None
    return {"@type": "ItemList",
            "itemListElement": [
                {"@type": "ListItem", "position": i, "name": text}
                for i, text in enumerate(notes, start=1)]}


def render_article(a):
    _cta_mid_used[0] = False
    _buy_confirm_count[0] = 0
    p = "../"
    slug = a["slug"]
    cat = a["category"]
    url = f'{BASE_URL}/articles/{slug}.html'
    b = []
    add = b.append

    add('      <article class="card-surface" id="review">\n')
    pre_body_at = len(b)
    add(f'''        <div class="article-meta">
          <a class="badge badge-cat" href="{p}category-{cat}.html">{e(CAT_LABEL.get(cat,""))}</a>{sub_badge(a, p)}
          {kind_badge(a)}
          <span class="article-date">{e(jp_date(a.get("date") or a.get("updated")))} 公開</span>
        </div>

{feature_hero(a, p) if a["category"] == "feature" else
  f'        <h1 class="article-title">{title_lines(a["title"])}</h1>' + chr(10)}''')

    # 商品カード（写真つきの購入リンク）は結論の上に置く。
    # 読者が最初に見る位置に、商品そのものと買える場所を出す。
    # 特集（複数商品の比較）は商品を1つに絞れないので、上には置かない。
    # 記事の冒頭にアイキャッチは置かない。
    # すぐ下の商品カードに、モールの実物写真が楽天・Amazonのボタンと
    # 並んで出るため、同じ役目の絵が2枚続くことになる。
    card_img = True
    top_card = (product_card(a, p, eager=True, with_img=card_img)
                if kind_of(a) == "review" else "")
    if not top_card and cat != "feature":
        # 商品カードが無い記事（選び方・特集）だけ、色帯で見出しと本文を分ける。
        # 特集・まとめは上の feature_hero が見出しと本文を分けるので要らない
        add('        <div class="article-accent" aria-hidden="true"></div>\n')

    add(top_card)
    add(pr_note(a))

    # 結論ボックス（結論ファースト：評価・3行まとめ・GOOD/BAD・購入ボタンを冒頭に凝縮）
    if a.get("summary"):
        items = "".join(f'              <li>{li_html(s)}</li>\n' for s in a["summary"])
        rating = ""
        sc = a.get("rating", {}).get("score") or 0
        if sc:
            rating = f'''          <div class="rating-row">
            <span class="rate-own">{OWN_RATING_LABEL}</span>
            <span class="stars">{stars(sc)}</span>
            <span class="rating-score-wrap"><span class="rating-score">{sc}</span>
            <span class="rating-label">/ 5.0（{e(a["rating"].get("breakdown",""))}）</span></span>
          </div>
'''
        gb = ""
        pros3 = [x for x in (a.get("pros") or []) if x][:3]
        cons3 = [x for x in (a.get("cons") or []) if x][:3]
        if pros3 and cons3:
            pl = "".join(f'                <li>{li_html(x)}</li>\n' for x in pros3)
            cl = "".join(f'                <li>{li_html(x)}</li>\n' for x in cons3)
            gb = f'''          <div class="summary-gb">
            <div class="sgb-box sgb-good">
              <div class="sgb-head">{icon("good", "hd-icon")} GOOD</div>
              <ul>
{pl}              </ul>
            </div>
            <div class="sgb-box sgb-bad">
              <div class="sgb-head">{icon("bad", "hd-icon")} BAD</div>
              <ul>
{cl}              </ul>
            </div>
          </div>
'''
        # 結論ボックス内に「向いている人／向いていない人」も出す（2026-12-10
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
                f'<li class="summary-fit-item is-good"><strong>向いている人</strong>{e(_fit_titles("good_for"))}</li>')
        if _fit_titles("not_for"):
            fit_lines.append(
                f'<li class="summary-fit-item is-not"><strong>向いていない人</strong>{e(_fit_titles("not_for"))}</li>')
        fit = ""
        if fit_lines:
            fit = ('          <div class="summary-body is-fit">\n'
                   '            <div class="summary-3lines">向いている人／向いていない人</div>\n'
                   '            <ul class="summary-list">\n'
                   + "".join(f"              {li}\n" for li in fit_lines)
                   + "            </ul>\n          </div>\n")
        cta = shop_buttons(a, price_note(a))
        add(f'''        <section class="summary-box">
          <div class="summary-head">{mark(a.get("verdict_title","結論"))}</div>
{rating}          <div class="summary-body is-conclusion">
            <div class="summary-3lines">3行でわかる結論</div>
            <ul class="summary-list">
{items}            </ul>
          </div>
{fit}{cta}{gb}        </section>
''')

    # 目次。特集は固定の汎用見出しを並べず、記事ごとの sections を主軸にする。
    # 将来のGPT生成では toc_items を明示でき、既存記事は実際の本文見出しから自然に組み立てる。
    toc = []
    if a.get("category") == "feature":
        custom_toc = a.get("toc_items") or []
        if custom_toc:
            for item in custom_toc:
                if not isinstance(item, dict):
                    continue
                item_id = str(item.get("id", "")).strip()
                label = str(item.get("label", item.get("title", ""))).strip()
                if item_id and label:
                    toc.append((item_id, label))
        else:
            for i, sec in enumerate(a.get("sections", []), start=1):
                heading = str(sec.get("heading", "")).strip()
                if heading:
                    toc.append((f"sec-note{i}", heading))
            if a.get("faq"):
                toc.append(("sec-faq", "よくある質問"))
            if a.get("conclusion"):
                toc.append(("sec-conclusion", a.get("conclusion_title") or "まとめ"))
    else:
        if a.get("good_for", {}).get("items"): toc.append(("sec-goodfor", "こんな人におすすめ"))
        if a.get("not_for", {}).get("items"): toc.append(("sec-notfor", "こんな人にはおすすめしない"))
        if a.get("highlights", {}).get("items"): toc.append(("sec-highlights", "この商品の強み"))
        if a.get("scenes"):                   toc.append(("sec-scenes", "この商品で変わる生活シーン"))
        if a.get("pros") or a.get("cons"):    toc.append(("sec-proscons", "メリットとデメリット"))
        if a.get("products"):                 toc.append(("sec-products", "比較した商品"))
        if a.get("spec", {}).get("rows"):
            spec_headers = a.get("spec", {}).get("headers") or []
            spec_label = "確認した仕様" if len(spec_headers) <= 2 else "スペック比較表"
            toc.append(("spec", spec_label))
        elif official_link(a):                toc.append(("spec", "メーカー公式情報"))
        for i, sec in enumerate(a.get("sections", []), start=1):
            toc.append((f"sec-note{i}", sec.get("heading", "")))
        if a.get("voices"):                   toc.append(("sec-voice", "利用者の声"))
        if a.get("next_problem", {}).get("items"): toc.append(("sec-next", "次に困りそうなこと"))
        if a.get("faq"):                      toc.append(("sec-faq", "よくある質問"))
        if featured_in(a, p):                 toc.append(("sec-featured-in", "この商品を比較した特集"))
        if a.get("conclusion"):               toc.append(("sec-conclusion", "まとめ"))
    if toc:
        li = "".join(f'            <li><a href="#{i}">{e_wbr(t)}</a></li>\n' for i, t in toc)
        add(f'''        <nav class="toc" aria-label="目次">
          <div class="toc-title">目次</div>
          <ol>
{li}          </ol>
        </nav>
''')

    # 購入リンクは結論ボックス内（冒頭）に移動済み。
    # 結論ボックスに summary が無い記事のときだけ、ここで補う。
    if not a.get("summary"):
        add(shop_buttons(a, price_note(a)))

    body_at = len(b)
    add('        <div class="article-body">\n')
    add(paras(a.get("lead"), "article-lead"))

    # 結論の直後に「誰に向くか」を対で置く（結論ファースト）。
    gf = a.get("good_for", {})
    if gf.get("items"):
        gitems = "".join(
            f'''              <li>
                <span class="goodfor-t">{mark(e(x.get("title",""))) if isinstance(x, dict) else li_html(x)}</span>
                {f'<span class="goodfor-d">{mark(x.get("text",""))}</span>' if isinstance(x, dict) and x.get("text") else ""}
              </li>\n'''
            for x in gf["items"])
        add(f'''          <h2 id="sec-goodfor">こんな人におすすめ</h2>
          <div class="goodfor-box">
            <div class="goodfor-head">{icon("good", "hd-icon")} この使い方なら、買って後悔しにくい</div>
            <div class="goodfor-body">
              <p>{e(gf.get("intro",""))}</p>
              <ul class="goodfor-list">
{gitems}              </ul>
            </div>
          </div>
''')
        add(paras(gf.get("after")))

    # 「誰に向かないか」。good_for と対にして読ませる。
    nf = a.get("not_for", {})
    if nf.get("items"):
        items = "".join(f'              <li>{li_html(x)}</li>\n' for x in nf["items"])
        add(f'''          <h2 id="sec-notfor">こんな人にはおすすめしない</h2>
          <div class="notfor-box">
            <div class="notfor-head">{icon("warn", "hd-icon")} 先に読んでください</div>
            <div class="notfor-body">
              <p>{mark(nf.get("intro",""))}</p>
              <ul class="notfor-list">
{items}              </ul>
            </div>
          </div>
''')
        add(paras(nf.get("after")))

    # 良い点を、はっきり見せる枠。
    hl = a.get("highlights", {})
    if hl.get("items"):
        add(f'''          <h2 id="sec-highlights">{hl.get("heading", "この商品の強み")}</h2>
''')
        add(paras(hl.get("intro")))
        add('          <div class="hl-grid">\n')
        for i, it in enumerate(hl["items"], start=1):
            add(f'''            <div class="hl-card">
              <span class="hl-num">{i}</span>
              <h3 class="hl-title">{mark(it.get("title",""))}</h3>
              <p class="hl-text">{mark(it.get("text",""))}</p>
            </div>
''')
        add('          </div>\n')
        add(paras(hl.get("after")))

    # 2. この商品で変わる「実際の生活シーン」
    if a.get("scenes"):
        add('          <h2 id="sec-scenes">この商品で変わる「実際の生活シーン」</h2>\n')
        add(paras(a.get("scenes_intro")))
        add('          <div class="scenes">\n')
        for i, sc in enumerate(a["scenes"], start=1):
            add(f'''            <div class="scene">
              <span class="scene-num">{i}</span>
              <div class="scene-body">
                <h3 class="scene-title">{mark(sc.get("title",""))}</h3>
                <p>{mark(sc.get("text",""))}</p>
              </div>
            </div>
''')
        add('          </div>\n')
        add(paras(a.get("scenes_after")))
        # 記事の前半にも1本。口コミ後の広告（promo_mid）とは別の案件が
        # 出るよう、where を分けてある（article_mid2）。
        if len(re.sub(r"<[^>]+>", "", "".join(b))) > 1800:
            add(promo_mid2(cat))

    # メリット / デメリット
    if a.get("pros") or a.get("cons"):
        pros = "".join(f'                <li>{li_html(p_)}</li>\n' for p_ in a.get("pros", []))
        cons = "".join(f'                <li>{li_html(c_)}</li>\n' for c_ in a.get("cons", []))
        add(f'''          <h2 id="sec-proscons">メリット・デメリット</h2>
          <div class="proscons">
            <div class="pc-box pc-good">
              <div class="pc-head">{icon("good", "hd-icon")} 良かった点（メリット）</div>
              <ul>
{pros}              </ul>
            </div>
            <div class="pc-box pc-bad">
              <div class="pc-head">{icon("bad", "hd-icon")} 気になった点（デメリット）</div>
              <ul>
{cons}              </ul>
            </div>
          </div>
''')
        add(paras(a.get("proscons_note")))

    # 広告は本文の中ほどに1枠だけ。購入ボタンの近くには置かない
    # （どちらを押しているか分からなくなるため。規約上もリスクになる）。
    add(ad_slot("article_mid", "is-inline"))

    # 比較した商品（特集用）
    add(product_table(a, p))

    # スペック表。比較対象が1商品だけなら「比較表」と呼ばない。
    sp = a.get("spec", {})
    if sp.get("rows"):
        spec_headers = sp.get("headers") or []
        spec_title = "確認した仕様" if len(spec_headers) <= 2 else "スペック比較表"
        HL = ' class="col-highlight"'
        th = "".join('<th scope="col"%s>%s</th>' % (HL if i == 1 else "", h)
                     for i, h in enumerate(sp["headers"]))
        rows = ""
        for r in sp["rows"]:
            tds = "".join("<td%s>%s</td>" % (HL if i == 1 else "", v)
                          for i, v in enumerate(r[1:], start=1))
            rows += f'                <tr><th scope="row">{r[0]}</th>{tds}</tr>\n'
        add(f'''          <h2 id="spec">{spec_title}</h2>
          <p>{mark(sp.get("intro",""))}</p>
          <p class="scroll-hint">← 横にスクロールできます →</p>
          <div class="table-scroll" tabindex="0" role="region" aria-label="{spec_title}">
            <table>
              <thead>
                <tr>{th}</tr>
              </thead>
              <tbody>
{rows}              </tbody>
            </table>
          </div>
''')
        add('          <p class="spec-note">仕様の確認日：' + e(confirm_date_label(a)) + '。数値は単位を含めて掲載しています。購入前に、設置寸法・対応条件・付属品・消耗品が自分の環境に合うか確認してください。</p>\n')
        if len(spec_headers) > 2 and shop_links(a):
            _href = e(shop_links(a)[0][2])
            add(f'''          <p class="spec-buy-row"><span class="spec-buy-label">この商品の価格確認</span><a class="pd-buy" href="{_href}" target="_blank" rel="nofollow sponsored noopener">価格を確認 <span aria-hidden="true">›</span></a><span class="spec-buy-note">PR｜{e(confirm_date_label(a))}確認時点。購入時点の価格・在庫は販売ページでご確認ください。</span></p>
''')
        add(paras(sp.get("read")))
        add(official_link(a))
        add(shop_buttons_mid(a, "spec", price_note(a)))
    elif official_link(a):
        # 比較表が無い記事でも、公式リンクは出す
        add('          <h2 id="spec">メーカー公式情報</h2>\n')
        add(official_link(a))

    # ライターの地の文。見出し＋段落の自由記述で、表では伝わらない
    # 判断の根拠や使いどころを書く。
    for i, sec in enumerate(a.get("sections", []), start=1):
        add(f'          <h2 id="sec-note{i}">{mark(e(sec.get("heading","")))}</h2>\n')
        add(paras(sec.get("paras")))
        if sec.get("point"):
            add(f'''          <div class="callout callout-point">
            <span class="callout-label">{icon("check", "callout-icon")} ここがポイント</span>
            <p>{mark(sec["point"])}</p>
          </div>
''')
        if sec.get("warn"):
            add(f'''          <div class="callout callout-warn">
            <span class="callout-label">{icon("warn", "callout-icon")} 購入前の注意点</span>
            <p>{mark(sec["warn"])}</p>
          </div>
''')
        if sec.get("aside"):
            add(f'''          <div class="personal-note">
            <span class="pn-label">{e(sec.get("aside_label","レビューを読み込んで見えたこと"))}</span>
            <p>{mark(sec["aside"])}</p>
          </div>
''')
        add(shop_buttons_mid(a, "section", i,
                             price_note(a)))

    # 口コミ・対策。良い声と気になる声を分けて出す（2026-12-10 構成改訂）。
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
        add(f'          <h2 id="sec-voice">{_vhead}</h2>\n')
        if a.get("voices_intro"):
            add(f'          <p class="voices-intro">{a["voices_intro"]}</p>\n')
        _prev_neg = None
        for v in _pos + _neg:
            if _pos and _neg and bool(v.get("negative")) != _prev_neg:
                _prev_neg = bool(v.get("negative"))
                _glabel = "気になる声と、その対策" if _prev_neg else "良い声"
                _gclass = "is-negative" if _prev_neg else "is-good"
                add(f'          <p class="voice-group-label {_gclass}">{_glabel}</p>\n')
            st = (f'<span class="voice-stars">{stars(v["stars"])}</span>'
                  if v.get("stars") else "")
            neg = " is-negative" if v.get("negative") else ""
            add(f'''          <h3 class="voice-heading">{v.get("heading","")}</h3>
          <div class="voice{neg}">
            <div class="voice-text">{v.get("text","")}</div>
            <div class="voice-source"><span class="voice-source-label">出典</span><span>{e(v.get("who",""))}</span>{st}</div>
          </div>
''')
            # 対策が用意されていない声もある。空の箱だけが出て
            # チェックの印が浮くので、中身があるときだけ置く。
            if (v.get("fix") or "").strip() or (v.get("fix_title") or "").strip():
                add(f'''          <div class="fix-box">
            <span class="fix-title">{icon("check", "hd-icon")} {v.get("fix_title","")}</span>
            {v.get("fix","")}
          </div>
''')
        add('          <p class="voices-source-note">出典は各引用の下に明記しています。メーカー公表の仕様とは分けて掲載しています。</p>\n')
        add(paras(a.get("voices_after")))
        add(shop_buttons_mid(a, "voices",
                             price_note(a)))
        # 長い記事だけ、ここまで読んだ人向けに広告を1本挟む。短い記事に
        # まで挟むと、本文に対して広告の比重が重くなりすぎるため。
        if len(re.sub(r"<[^>]+>", "", "".join(b))) > 3500:
            add(promo_mid(cat))

    # 6. 運営者の実体験コラム
    if a.get("personal_note"):
        add(f'''          <div class="personal-note">
            <span class="pn-label">レビューから見えたこと</span>
            <p>{mark(a["personal_note"])}</p>
          </div>
''')


    # 特集の商品カードは、本文中でその商品名を最初に説明する位置へ
    # link_product_names() が差し込む。商品カードだけをまとめて並べない。
    if a.get("category") != "feature" and not top_card:
        add(product_card(a, p))

    # 8. 次に困りそうなこと・併売の提案（回遊導線）
    np_ = a.get("next_problem", {})
    if np_.get("items"):
        add('          <h2 id="sec-next">次に困りそうなこと</h2>\n')
        if np_.get("intro"):
            add(f'          <p>{np_["intro"]}</p>\n')
        add('          <div class="next-grid">\n')
        for it in np_["items"]:
            link = ""
            # 内部リンクは slug 指定のみ。本文にURLは書かせない。
            # 公開対象に実在する記事のときだけリンク化し、
            # 存在しないslug・非公開・自分自身へのリンクは出さない。
            target_slug = str(it.get("slug") or "").strip()
            target = PUBLISHED_BY_SLUG.get(target_slug)
            if target is not None and target_slug != slug:
                label = str(it.get("link_label") or "").strip() or (
                    f'{target.get("list_title") or target.get("title") or target_slug}'
                    "の記事を見る")
                link = (f'\n                <a class="next-link" '
                        f'href="{p}articles/{e(target_slug)}.html">'
                        f'{e(label)} <span aria-hidden="true">→</span></a>')
            elif not target_slug and it.get("link_url") and it.get("link_label"):
                link = (f'\n                <a class="next-link" href="{p}{e(it["link_url"])}">'
                        f'{e(it["link_label"])} <span aria-hidden="true">→</span></a>')
            add(f'''            <div class="next-card">
              <h3 class="next-title">{it.get("title","")}</h3>
              <p>{it.get("text","")}</p>{link}
            </div>
''')
        add('          </div>\n')

    # よくある質問（FAQ）。読者が購入前に迷う点を、仕様と口コミから答える。
    faq = [q for q in (a.get("faq") or [])
           if q.get("q") and q.get("a")]
    if faq:
        # 質問をたたんで置き、押した所だけ開く。答えを読み飛ばして
        # 次の質問へ移れるようにするため、details で組む。
        add('          <h2 id="sec-faq">よくある質問</h2>\n')
        add('          <div class="faq-acc">\n')
        for q in faq:
            add(f'''            <details class="faq-ac">
              <summary class="faq-ac-q">{mark(e(q["q"]))}</summary>
              <div class="faq-ac-a">
{paras(q["a"])}              </div>
            </details>
''')
        add('          </div>\n')

    # この商品を扱っている特集への導線
    add(featured_in(a, p))

    # まとめ
    if a.get("conclusion"):
        add(f'''          <h2 id="sec-conclusion">{a.get("conclusion_title","まとめ")}</h2>
''')
        add(paras(a["conclusion"]))
        add(shop_buttons(a, price_note(a)))
        add(f'''        <div class="cta-wrap" style="margin-top:1.9em;">
          <a class="btn-sub" href="{p}category-{cat}.html">同じカテゴリーの記事を見る</a>
        </div>
''')

    add('        </div>\n      </article>\n')
    # 本文中の商品名を販売先へのリンクにする（本文の範囲だけ）
    # 結論・目次まわりには商品名リンクを差し込まない。確認ボックスが
    # すぐ下にあるため。本文中も商品ごとに最初の1回だけ（A案）。
    linked_body = link_product_names("".join(b[body_at:]), a)
    b[pre_body_at:] = ["".join(b[pre_body_at:body_at])
                       + feature_product_cards_in_context(linked_body, a, p)]

    # シェアの導線は、記事の右下に浮かせた丸いボタン（share_fab）に集約した。
    # 本文の末尾にも並べると、同じものが2か所に出て迷わせるため置かない。

    # 関連記事
    rel = related_map().get(slug, [])
    if rel:
        add(f'''
      <section class="v2-section" style="padding:8px 0 0">
{v2_sec_head("RELATED", "関連記事")}        <div class="card-grid is-3">{"".join(v2_card(x, p) for x in rel)}</div>
      </section>
''')

    # 広告はページのいちばん下にもう1枠。関連記事より下に置いて、
    # 記事を読み終えた人の目に入る位置にする。
    add(promo_slot("article_end", cat))
    add(ad_slot("article_end"))

    # 構造化データ。検索結果に日付・書き手・画像を出すための材料。
    ld = {
      "@context": "https://schema.org", "@type": "Article",
      "headline": a["title"][:110],       # Googleは110字までしか読まない
      "description": a.get("description", ""),
      "datePublished": a["date"],
      "dateModified": max(str(a.get("updated") or ""), str(a["date"])),
      "isAccessibleForFree": True,
      "articleSection": CAT_LABEL.get(cat, ""),
      "author": {"@type": "Person", "name": SITE["author"],
                 "url": f"{BASE_URL}/about"},
      "publisher": publisher_ld(),
      "mainEntityOfPage": {"@type": "WebPage", "@id": public_url(url)},
      "inLanguage": "ja",
    }
    # OGPと構造化データにもAIの絵は出さない。SNSや検索結果に出るのは
    # 「その記事の商品の写真」として受け取られるため。
    # モールの写真は使えない（写真の隣にそのモールへのリンクを置けない）。
    # 実物が無いときは、サイト共通の絵（og-default.jpg）に任せる。
    oi = ""
    if oi:
        ld["image"] = [oi]
    if a.get("tags"):
        ld["keywords"] = "、".join(a["tags"])

    # レビュー記事の評価点。検索結果に★の評点を出すための材料。
    # 実際に自分たちで採点した1件ぶんの評価なので Review（AggregateRating
    # ではない）で出す。他社のレビューを寄せ集めたように見せないため。
    review_ld = None
    score = 0
    try:
        score = float((a.get("rating") or {}).get("score") or 0)
    except (TypeError, ValueError):
        score = 0
    if kind_of(a) == "review" and score > 0:
        product_name = a.get("product_name") or a.get("title", "").split("｜")[0]
        # 記事タイトル末尾の「レビュー」「口コミ」等は、商品名ではないので落とす
        product_name = re.sub(
            r"[\s　・/／]*(の)?(徹底|正直)?"
            r"(レビュー|口コミ(分析)?|評判|メリット|デメリット|評価|選び方|比較)"
            r"([・/／と](レビュー|口コミ(分析)?|評判|メリット|デメリット|評価|選び方|比較))*$",
            "", product_name).strip(" 　・/／")
        # Google は itemReviewed の Product 単体を「offers / review /
        # aggregateRating のどれも無い Product」として弾く。そこで入れ子を
        # 逆にして、Product の中に review を持たせる形で出す。中身（自分たちで
        # 採点した1件ぶんの評価）は変わらない。
        review_body = _ld_text([a.get("verdict_title", "")] +
                               [x for x in (a.get("summary") or [])])
        review_node = {
            "@type": "Review",
            "reviewRating": {"@type": "Rating", "ratingValue": score,
                             "bestRating": "5", "worstRating": "1"},
            "author": {"@type": "Person", "name": SITE["author"],
                       "url": f"{BASE_URL}/about"},
            "publisher": publisher_ld(),
            "datePublished": a["date"],
            "dateModified": max(str(a.get("updated") or ""), str(a["date"])),
            "url": public_url(url),
        }
        if review_body:
            review_node["reviewBody"] = review_body
        # 良い点／気になる点は画面の GOOD/BAD・メリット/デメリットと
        # 同じ pros / cons だけを使う。本文に無い評価は足さない。
        positive = _ld_notes(a.get("pros"))
        negative = _ld_notes(a.get("cons"))
        if positive:
            review_node["positiveNotes"] = positive
        if negative:
            review_node["negativeNotes"] = negative
        review_ld = {
            "@context": "https://schema.org", "@type": "Product",
            "name": _ld_text(product_name),
            "review": review_node,
        }
        # ブランド・型番・識別子は、記事データに確認済み値がある時だけ出す。
        # タイトルから推測して brand / model を作らない。
        if a.get("brand"):
            review_ld["brand"] = {"@type": "Brand",
                                  "name": _ld_text(a["brand"])}
        if a.get("model"):
            review_ld["model"] = _ld_text(a["model"])
            review_ld["mpn"] = _ld_text(a["model"])
        jan = re.sub(r"\D", "", str(a.get("jan") or ""))
        if len(jan) == 13:
            review_ld["gtin13"] = jan
        if a.get("asin"):
            review_ld["sku"] = str(a["asin"]).strip()
        if oi:
            review_ld["image"] = oi

    # パンくずの構造化データ。検索結果に「ホーム › 家電 › 記事名」と出る。
    crumb_ld = breadcrumb_ld([
        ("ホーム", f"{BASE_URL}/"),
        (CAT_LABEL.get(cat, ""), f"{BASE_URL}/category-{cat}.html"),
        (a.get("list_title") or a["title"], public_url(url)),
    ])
    extra_js = ('<script type="application/ld+json">'
                + json.dumps(ld, ensure_ascii=False) + '</script>\n'
                + crumb_ld)
    if review_ld:
        extra_js += ('<script type="application/ld+json">'
                     + json.dumps(review_ld, ensure_ascii=False) + '</script>\n')

    # FAQ の構造化データ。検索結果に質問と回答が出ることがある。
    faq_items = [q for q in (a.get("faq") or []) if q.get("q") and q.get("a")]
    if faq_items:
        seen_q = set()
        faq_entities = []
        for q in faq_items:
            question = _ld_text(q["q"])
            answer = _ld_text(q["a"])
            if not question or not answer or question in seen_q:
                continue
            seen_q.add(question)
            faq_entities.append({
                "@type": "Question", "name": question,
                "acceptedAnswer": {"@type": "Answer", "text": answer},
            })
        faq_ld = {
            "@context": "https://schema.org", "@type": "FAQPage",
            "mainEntity": faq_entities,
        }
        extra_js += ('<script type="application/ld+json">'
                     + json.dumps(faq_ld, ensure_ascii=False) + '</script>\n')

    # 本文が出来上がってから、過去に書いた記事への導線を差し込む。
    # 組み立ての最後にまとめてやるので、貼り漏れが起きない。
    body_html = link_past_articles("".join(b), slug, p)

    # 記事の中身（商品表・購入リンク・広告枠）は組み方を変えず、
    # 器だけ新デザインに合わせる。中身を作り直すと、収益に関わる部分が
    # 黙って壊れるおそれがあるため。
    # article-side-ad（左右の縦長バナー）は収益に関わるのでそのまま。
    # サイドバー（条件で探す・人気記事・新着・検索）はその内側、
    # 本文と並ぶ列に別枠で置く。
    body_html = ('  <div class="container">\n' + promo_side(slug)
                 + '    <div class="article-body-wrap">\n'
                 + '      <div class="article-page">\n'
                 + body_html + '      </div>\n'
                 + v2_article_sidebar(p, a)
                 + '    </div>\n  </div>\n'
                 + share_fab(a, url))

    return page(f'{a["title"]} - {NAME}', a.get("description") or a.get("excerpt",""),
                cat, p, url, body_html,
                sticky_url=(shop_links(a)[0][2] if shop_links(a) else None),
                sticky_info=({"slug": slug,
                              "price": card_stats_data(a).get("p"),
                              "rating": card_stats_data(a).get("r"),
                              "checked": confirm_date_label(a)}
                             if shop_links(a) else None),
                extra_js=extra_js,
                # 記事ページはサイドを出さず、本文だけを広く使う。
                # has-sticky-cta は、右下の共有ボタンを追従ボタンの上へ
                # 持ち上げるための印（重ねると押し間違えるため）
                sidebar=False,
                body_class=("is-article has-sticky-cta"
                            if (shop_links(a) and FEAT.get("sticky_cta"))
                            else "is-article"), current_sub=a.get("sub", ""),
                # OGPにAIの絵は出さない。SNSや検索結果に出る絵は
                # 「その商品の写真」として受け取られるため。
                # 空にすると、サイト共通の og-default.jpg が使われる。
                image="", noindex=not indexable(a),
                crumbs=[("ホーム", f"{p}index.html"),
                        (CAT_LABEL.get(cat, ""), f"{p}category-{cat}.html"),
                        (a.get("list_title") or a["title"], None)])

# ============================================================ 一覧・固定ページ
def hero(mark, h1, lead, count=None):
    """ページ見出しの枠。アイコンと見出しは横に並べて1行に収める。
       mark には icon() が返すドット絵のSVGを渡す。"""
    ic = f'<span class="page-hero-icon" aria-hidden="true">{mark}</span>' if mark else ""
    c = f'\n        <span class="hero-count">全 {count} 記事</span>' if count is not None else ""
    lead_html = f'\n        <p>{e(lead)}</p>' if lead else ""
    return f'''      <div class="page-hero">
        <div class="page-hero-head">{ic}<h1>{e(h1)}</h1></div>{lead_html}{c}
      </div>
'''

SEARCH_HINT = "例：加湿器、腰痛"


def side_search(p, cls=""):
    """PCのサイドに置く検索。カテゴリーとは別のタイルにする。"""
    return (f'    <div class="side-tile side-search {cls}">\n'
            f'      <form class="searchbox" action="{p}search.html" method="get" role="search">\n'
            f'        <input type="search" name="q" placeholder="{e(SEARCH_HINT)}" aria-label="サイト内検索">\n'
            f'        <button type="submit">検索</button>\n'
            f'      </form>\n'
            f'    </div>\n')


SEARCH_TILE = '''        <div class="search-tile">
          <form class="searchbox" action="./search.html" method="get" role="search">
            <input type="search" name="q" placeholder="例：加湿器、腰痛" aria-label="サイト内検索">
            <button type="submit">検索</button>
          </form>
        </div>
'''

SEARCH_BOX = '''      <form class="searchbox" action="./search.html" method="get" role="search">
        <input type="search" name="q" placeholder="キーワードで記事を探す" aria-label="サイト内検索">
        <button type="submit">検索</button>
      </form>
'''

def feature_banner(a, p):
    """特集のバナー。記事に banner が設定されていればそれを使い、
       無ければ文字入りのSVGを自動生成して当てる。"""
    if a.get("banner"):
        return (f'<img src="{p}{e(a["banner"])}" alt="{e(a.get("list_title") or a["title"])}" '
                f'loading="lazy" decoding="async" width="1200" height="300">')
    src, _ = visual_path(a, p)
    return (f'<img src="{e(src)}" alt="{e(a.get("list_title") or a["title"])}" '
            f'loading="lazy" decoding="async" width="1200" height="300">')


def feature_cards(p):
    """特集をカルーセルで1本ずつ見せる。
       枠は常に1つぶんの幅にし、自動送りと前後ボタンで切り替える。
       中身の切り替えは assets/main.js（JSが動かない環境では
       横スクロールできる並びとして機能する）。"""
    feats = [a for a in PUBLISHED if a["category"] == "feature"][:8]
    if not feats:
        return ""
    slides = ""
    for i, a in enumerate(feats):
        slides += (
            f'            <li class="feat-slide">\n'
            f'              <a class="feat-card" href="{p}articles/{e(a["slug"])}.html">\n'
            f'                <span class="feat-banner">\n'
            f'                  <span class="feat-label">特集</span>\n'
            f'                  {feature_banner(a, p)}\n'
            f'                </span>\n'
            f'                <span class="feat-body">\n'
            f'                  <span class="feat-title">{title_lines(a.get("list_title") or a["title"])}</span>\n'
            f'                  <span class="feat-desc">{e(a.get("excerpt",""))}</span>\n'
            f'                </span>\n'
            f'              </a>\n'
            f'            </li>\n')
    dots = "".join(
        f'            <button type="button" class="feat-dot" data-go="{i}" '
        f'aria-label="{i + 1}件目を表示"></button>\n' for i in range(len(feats)))
    multi = len(feats) > 1
    ctrl = ""
    if multi:
        ctrl = ('        <button type="button" class="feat-arrow feat-prev" aria-label="前の特集">'
                '<span aria-hidden="true">◀</span></button>\n'
                '        <button type="button" class="feat-arrow feat-next" aria-label="次の特集">'
                '<span aria-hidden="true">▶</span></button>\n')
    return ('      <section class="section-block is-flush">\n'
            f'        <div class="feat-carousel" data-interval="5000" data-count="{len(feats)}">\n'
            '          <ul class="feat-track">\n' + slides +
            '          </ul>\n' + ctrl +
            ('          <div class="feat-dots">\n' + dots + '          </div>\n' if multi else '') +
            '        </div>\n'
            '      </section>\n')


def feature_ready():
    """特集を作る段に達したジャンルを返す。
       しきい値ごとの「段」で数え、1本増えるたびに作り直さないようにする。
       判定の詳細と記事の選出は tools/feature_plan.py と同じ考え方。"""
    th = int(FEAT.get("feature_threshold") or 5)
    done = {}
    for a in ARTICLES:
        if a.get("category") == "feature" and a.get("feature_of"):
            done[a["feature_of"]] = max(done.get(a["feature_of"], 0),
                                        int(a.get("feature_stage") or 1))
    ready = []
    for c in CATS:
        if c["key"] == "feature":
            continue
        for sc in c.get("sub", []):
            n = len([a for a in PUBLISHED
                     if a["category"] == c["key"] and a.get("sub") == sc["key"]])
            stage = n // th
            if stage >= 1 and stage > done.get(f'{c["key"]}/{sc["key"]}', 0):
                ready.append((f'{c["label"]}／{sc["label"]}', n, stage))
    return th, ready


DEFAULT_TOP = [
    {"key": "hero",       "on": True},
    {"key": "feature",    "on": True},
    {"key": "new",        "on": True},
    {"key": "ranking",    "on": True},
    {"key": "categories", "on": True},
]

# 管理画面に出す名前。ここに無いものは並べ替えの対象にしない。
TOP_LABEL = {
    "hero":       "見出しバナー",
    "feature":    "特集",
    "new":        "新着記事",
    "ranking":    "よく読まれている記事（スマホのみ）",
    "categories": "カテゴリーから探す",
}


def top_layout():
    """トップの区画の並び順。設定に無いものは既定の位置に補う。"""
    saved = (SITE.get("layout") or {}).get("top") or []
    out, seen = [], set()
    for it in saved:
        k = it.get("key")
        if k in TOP_LABEL and k not in seen:
            out.append({"key": k, "on": bool(it.get("on", True))})
            seen.add(k)
    for it in DEFAULT_TOP:
        if it["key"] not in seen:
            out.append(dict(it))
    return out


def news_rail(items, p, limit=10):
    """トップの新着。横送りのカルーセルをやめて縦に並べる。

       横送りは、画面に1枚しか映らないぶん「何本あるのか」が
       見えない。縦に並べれば、指を下ろすだけで次が出る。
       出すのは、PCが10件・スマホが4件（スマホは縦に長くなりすぎる
       ため、5件目から先はCSSで隠す）。最後の1件は下半分を薄く
       透過させ、続きがあることを枠のかたちだけで示す（CSS）。
       続きは「もっと見る」で新着一覧へ送る。
       1行の形は article_row()＝トップのタブやランキングと同じ。"""
    return ('      <section class="section-block news-list-block">\n'
            '        <div class="tile-card">\n'
            '          <p class="tile-card-head">LATEST ARTICLES</p>\n'
            + article_rows(items[:limit + 1], p) +
            '        </div>\n'
            '        <a class="arow-more" href="' + p + 'new.html">'
            'もっと見る'
            '<span class="arow-more-arrow" aria-hidden="true"></span></a>\n'
            '      </section>\n')


def mobile_ranking(p, today_limit=5):
    """スマホにはPCのようなサイドが無く、ランキングへ行く手立てがタブだけに
       なる。トップにも上位を出して、読まれている記事から入れるようにする。

       ここは2枚を切り替えて見せる。左が実際に読まれている順、右がその日の
       お勧め。どちらも「次に何を読むか」を出す枠なので、縦に2つ並べるより
       切り替えたほうがスマホの縦を食わない。中身はどちらも assets/main.js。

       表示は4件、5件目は下半分を薄く透過させ（CSS）、続きがあることを
       枠のかたちだけで示す。「すべて見る」のボタンは、注目アイテム枠と
       同じボタンデザイン（.deals-btn 相当のCSS）にそろえる。"""
    return ('      <section class="section-block is-mobile-only pick-tabs">\n'
            '        <div class="pt-tabs-frame">\n'
            '        <div class="pt-tabs" role="tablist" aria-label="トップの記事の出し分け">\n'
            '          <button type="button" class="pt-tab is-on" role="tab"'
            ' id="ptTabRank" aria-controls="ptPanelRank" aria-selected="true">読まれている記事</button>\n'
            '          <button type="button" class="pt-tab" role="tab"'
            ' id="ptTabToday" aria-controls="ptPanelToday" aria-selected="false" tabindex="-1">本日のお勧めのモノ</button>\n'
            '        </div>\n'
            '        </div>\n'
            '        <div class="pt-stage">\n'
            '        <div class="pt-panel" id="ptPanelRank" role="tabpanel" aria-labelledby="ptTabRank">\n'
            + rank_panel(p, today_limit) +
            f'          <a class="pt-more" href="{p}ranking.html">ランキングをすべて見る'
            '<span class="pt-more-arrow" aria-hidden="true"></span></a>\n'
            '        </div>\n'
            '        <div class="pt-panel" id="ptPanelToday" role="tabpanel" aria-labelledby="ptTabToday" hidden>\n'
            f'          <ol class="today-list" data-today-limit="{today_limit}"></ol>\n'
            f'          <a class="pt-more" href="{p}new.html">お勧め記事をもっと見る'
            '<span class="pt-more-arrow" aria-hidden="true"></span></a>\n'
            '        </div>\n'
            '        </div>\n'
            '      </section>\n')


def cat_finder(p):
    """カテゴリーから探すタイル。記事のあるカテゴリーを、代表記事の
       画像つきで並べる。画像は、そのカテゴリーで最も新しい記事のものを
       借りる（無ければ自動生成のものになる）。"""
    rows = ""
    for c in CATS:
        items = [a for a in PUBLISHED if a["category"] == c["key"]]
        if not items:
            continue
        newest = max(items, key=lambda a: a.get("updated") or a.get("date") or "")
        src, _ = visual_path(newest, p)
        rows += (f'          <a class="cf-tile" href="{p}category-{c["key"]}.html">\n'
                 f'            <span class="cf-thumb"><img src="{e(src)}" '
                 f'alt="{e(newest.get("list_title") or newest["title"])}" '
                 f'loading="lazy" decoding="async" width="1200" height="430"></span>\n'
                 f'            <span class="cf-body">\n'
                 f'              <span class="cf-label">{icon(c["key"])}{e(c["label"])}</span>\n'
                 f'              <span class="cf-count">{len(items)} 記事</span>\n'
                 f'            </span>\n'
                 f'          </a>\n')
    if not rows:
        return ""
    return ('      <section class="section-block cf-block">\n'
            '        <div class="tile-card">\n'
            '          <p class="tile-card-head">カテゴリーから探す</p>\n'
            '          <div class="rail-wrap">\n'
            '            <button type="button" class="rail-arrow is-prev" aria-label="前のカテゴリーへ" hidden><span aria-hidden="true"></span></button>\n'
            '            <div class="rail cf-rail">\n'
            '              <div class="cf-row">\n' + rows +
            '              </div>\n'
            '            </div>\n'
            '            <button type="button" class="rail-arrow is-next" aria-label="次のカテゴリーへ" hidden><span aria-hidden="true"></span></button>\n'
            '          </div>\n'
            '        </div>\n'
            '      </section>\n')

POLICY = [
    ("01", "利用者の声と公表仕様を突き合わせています",
     "良い評価だけでなく、低い評価に繰り返し出てくる内容まで読み込み、仕様と照らして整理しています。"),
    ("02", "「合わない場面」を先に書きます",
     "どんな製品にも向かない環境があります。買ってから気づく条件を、記事の前半ではっきり書くようにしています。"),
    ("03", "広告収益の有無で内容は変えません",
     "アソシエイトによる収益を獲得する可能性がありますが、掲載の可否や評価は独立して判断しています。"),
]


# POLICY の中身（このサイトの読み方）は editorial-policy.html に出す。
# 組み立ては static_pages() 側で行う（policy_items）。


# 予算で探す枠の価格帯。下限（円）・上限（円、0で上限なし）・札の文字。
# 記事の価格（review_stats）は1,500〜120,000円に収まるので、その範囲を
# 6つに割る。境目は「読者が予算を口にするときの言い方」に寄せてある。
BUDGET_BANDS = [
    (0, 3000, "〜¥3,000"),
    (3000, 5000, "¥3,000〜¥5,000"),
    (5000, 10000, "¥5,000〜¥10,000"),
    (10000, 20000, "¥10,000〜¥20,000"),
    (20000, 50000, "¥20,000〜¥50,000"),
    (50000, 0, "¥50,000〜"),
]

# カテゴリー・サブ区分向けの予算枠は、母数がホーム（全記事）よりずっと
# 小さい（多くて数十本、サブ区分は1桁のことも多い）ので、ホームと同じ
# 基準（10本・1帯3本）のままだとほぼ出せない。基準を下げて、
# 「1帯だけでも意味のある数がまとまっていれば出す」まで緩める。
BUDGET_MIN_PRICED_SCOPED = 6
BUDGET_MIN_BAND_SCOPED = 2


def article_price(a):
    """一覧・予算枠で使う価格（最安値）。取れていなければ None。"""
    d = card_stats_data(a)
    return d.get("p")


def v2_pool_json(items, p):
    """budget（予算で探す）・pick up が assets/main.js で組み直すときに
       使う「軽量カード」データ。モールの写真かどうか（sh）と出どころ（sp）・
       ASIN も渡す。これが無いと、組み直したタイルから is-shop が落ち、
       モールの写真が object-fit:cover で切り取られてしまう
       （規約が改変を認めていない）。台紙の見た目も一覧とずれる。"""
    pool = []
    for a in items:
        shop_url, shop = shop_thumb(a)
        pool.append({
            "u": f'{p}articles/{a["slug"]}',
            "t": a.get("list_title") or a["title"],
            "x": v2_appeal(a),
            "c": CAT_LABEL.get(a.get("category", ""), ""),
            "k": a.get("category", ""),
            "s": a["slug"],
            "d": a.get("date", ""),
            "th": shop_url or auto_svg(a, p),
            "sh": bool(shop_url),
            "sp": shop,
            "as": str(a.get("asin") or "").strip(),
            "st": card_stats_data(a),
            "proof": bool(card_proof(a)),
            "cn": 1 if a.get("cons") else 0,
            "au": audience_keys(a),
        })
    return pool


def v2_budget(items, p, min_priced=10, min_band=3):
    """予算で探す枠。価格帯の札と、その帯の記事5件。

       価格で絞れる入口がどこにも無く、「1万円くらいで探したい」という
       読者が最初の1本にたどり着けなかった。検索ページに価格の欄を足す
       手もあるが、押してその場で並び替わるほうが早い。ホームだけでなく
       カテゴリー・サブ区分の一覧でも使う（そのカテゴリーの記事だけに
       絞って出す）ので、対象は呼び出し側から items で渡す。

       全体の最低件数（min_priced）・1帯あたりの最低件数（min_band）も
       呼び出し側から渡す。ホーム（全記事が母数）と同じ基準を、記事数の
       少ないカテゴリー・サブ区分にそのまま当てはめると母数が全く足りず
       一度も出せない（2026-09-27、カテゴリーでも見せたいという要望を
       受けて分離。サブ区分は多くて24本、カテゴリーでも「サブ」に近い
       小さめの区分があるため、ホーム基準の10本・1帯3本は厳しすぎた）。

       中身の差し替えは assets/main.js が data-pool（items と同じ範囲の
       一覧）から行う。ここで出しておく5件は、JSが動かないときの中身でも
       ある。記事の少ない帯は札自体を出さない。"""
    priced = [(a, article_price(a)) for a in items]
    priced = [(a, v) for a, v in priced if v]
    if len(priced) < min_priced:
        return ""                      # 価格の付いた記事が少ないうちは出さない

    chips, first = "", []
    for lo, hi, label in BUDGET_BANDS:
        hit = [a for a, v in priced if v >= lo and (not hi or v < hi)]
        if len(hit) < min_band:
            continue                   # 押しても数本しか出ない帯は出さない
        on = " is-on" if not chips else ""
        if not first:
            first = hit[:5]
        chips += (f'<button type="button" class="bd-chip{on}" role="tab" '
                  f'aria-selected="{"true" if on else "false"}" '
                  f'data-lo="{lo}" data-hi="{hi}">{e(label)}'
                  f'<i>{len(hit)}</i></button>')
    if not chips or not first:
        return ""
    pool_json = html.escape(json.dumps(v2_pool_json(items, p), ensure_ascii=False),
                            quote=True)
    return ('      <div class="budget" data-budget>\n'
            '        <p class="bd-note">価格帯を選ぶと、その帯の記事だけを'
            'ここに表示します。下の「すべての記事」とは別に、'
            '予算から探すための入口です。</p>\n'
            f'        <div class="bd-chips" role="tablist">{chips}</div>\n'
            f'        <div class="card-grid is-home6 is-budget-grid" data-pool=\'{pool_json}\'>'
            + "".join(v2_card(a, p) for a in first) + '</div>\n'
            '      </div>\n')


def v2_review_rank(p, pool_json, picks):
    """口コミ件数・評価・今日のおすすめの3タブで探す帯。ホームの
       「よく読まれている記事」は閲覧数（PVベース、RANKING_HOME）だが、
       それとは別に「口コミが多い＝定番」「評価が高い」という軸で
       探したい読者向けに追加した（2026-09-27、ユーザー判断）。
       カテゴリーをまたいでも「件数」「星」は単位がそろっているので、
       予算帯と違ってオールジャンルのままで意味を持つ。

       3つ目の「今日のおすすめ」は、単独の区画だった「今日の
       ピックアップ」を吸収したもの（同じ picks を使う）。タブを
       増やしたので3枚を出しっぱなしにはできず、ここに畳んだ。

       タブは記事タイルの行幅とそろえたいので、絞り込みチップ
       （.bd-chip）とは別に、3等分で並ぶ専用のクラス（.rr-tab）を使う。

       中身の差し替えは v2_budget と同じ考え方（assets/main.js が
       data-pool から並べ替える）。ここで出す5件はJSが動かないときの
       中身でもある。"""
    # 1タブ6件。新着記事と同じ3列×2行で、左側に空きが残らないようにする。
    # assets/main.js の rankedBy() も同じ6件で切っている。
    PICK_TAB_N = 6
    have_n = [a for a in PUBLISHED if card_stats_data(a).get("n")]
    have_r = [a for a in PUBLISHED if card_stats_data(a).get("r")]
    if len(have_n) < PICK_TAB_N or len(have_r) < PICK_TAB_N:
        return ""                      # どちらかの軸でそろわなければ出さない
    top_n = sorted(have_n, key=lambda a: card_stats_data(a)["n"],
                   reverse=True)[:PICK_TAB_N]
    tabs = ('<button type="button" class="rr-tab is-on" role="tab" '
            'aria-selected="true" data-sort="n">口コミが多い順</button>'
            '<button type="button" class="rr-tab" role="tab" '
            'aria-selected="false" data-sort="r">評価が高い順</button>'
            '<button type="button" class="rr-tab" role="tab" '
            'aria-selected="false" data-sort="pick">今日のおすすめ</button>')
    pick_slugs = html.escape(
        json.dumps([a["slug"] for a in picks[:PICK_TAB_N]], ensure_ascii=False),
        quote=True)
    return ('      <div class="review-rank" data-review-rank '
            f"data-picks='{pick_slugs}'>\n"
            f'        <div class="rr-tabs" role="tablist">{tabs}</div>\n'
            f'        <div class="card-grid is-home6" data-pool=\'{pool_json}\'>'
            + "".join(v2_card(a, p) for a in top_n) + '</div>\n'
            '      </div>\n')


def v2_recent_views(p):
    """ホームの「最近見た記事」。訪問者ごとの閲覧履歴（localStorage）は
       ビルド時には分からないため、中身は空の器だけ出しておき、
       assets/main.js が本人の履歴から埋める（sitewideに埋め込み済みの
       data-rank の全記事一覧から引くので、ここで新しくpoolを埋め込む
       必要は無い）。履歴が無い（初回訪問）人には枠ごと隠す
       （hidden、JSが履歴を見つけたときだけ外す）。2026-09-27追加。"""
    # スマホではタイルが縦に積まれて画面を何枚ぶんも取るので、直近5件の
    # 題名だけを5行のテキストリンクで出す（2026-09-29、ユーザー判断。
    # 前日に入れた開閉ボタンはやめた）。どちらを見せるかは CSS の
    # @media (max-width:860px) で決め、それより広い画面はタイルのまま。
    # 中身は assets/main.js がタイルと同じ履歴から埋める。
    return (
        '  <section class="v2-section recent-views is-narrow is-section-frame" data-recent-views-wrap hidden>\n'
        '    <div class="container">\n'
        + v2_sec_head("RECENT", "最近見た記事")
        + '      <div class="card-grid is-home6" data-recent-views></div>\n'
        '      <ol class="rv-list" data-recent-list></ol>\n'
        '    </div>\n  </section>\n'
    )


_FINDER_DATA = None


def v2_finder_data():
    """記事の「条件で探す」枠が使う、カテゴリー→サブ区分の対応表。
       記事が1本も無い（カテゴリー, サブ区分）の組み合わせを選ばせても
       行き先の一覧ページが存在しないため、PUBLISHED にある組み合わせ
       だけに絞る。呼び出しごとに作り直さず、モジュール内で1度だけ
       計算してキャッシュする（記事数ぶん繰り返し呼ばれるため）。"""
    global _FINDER_DATA
    if _FINDER_DATA is None:
        have = {(a["category"], a.get("sub", "")) for a in PUBLISHED}
        _FINDER_DATA = {c["key"]: [{"key": sc["key"], "label": sc["label"]}
                                    for sc in c.get("sub", [])
                                    if (c["key"], sc["key"]) in have]
                        for c in CATS}
    return _FINDER_DATA


def v2_article_finder(p, a):
    """記事の右サイド（幅の狭い画面では本文の下）に置く「条件で探す」枠。

       ホームの「予算で探す」は全カテゴリーが母数になるため、価格帯が
       「安い/高い」以上の意味を持たなかった（2026-09-27、ユーザー判断で
       ホームからは撤去。v2_budget 自体はカテゴリー・サブ区分の一覧
       ページで引き続き使う）。ここではまずカテゴリーを選ばせてから
       予算を選ばせる形にして、ホームで失っていた「価格で探す」入口を
       記事側に付け替えた。

       今読んでいる記事のカテゴリー・サブ区分をあらかじめ選んだ状態で
       出す（「この分野の中で予算を変えて見る」がすぐできるように）。
       押すと category-{cat}[-{sub}].html へ飛び、予算も選んでいれば
       ?b=lo-hi を付けて渡す（着地先の v2_budget 側で該当の帯を自動選択
       する。assets/main.js）。

       三分割の縦長バナー（.article-side-ad／収益に関わるため触らない）
       とは別物として扱い、幅の狭い画面でも1枚のカードとして機能する
       （装飾目的のサイドバーと違い、この部品は機能自体が要件のため）。"""
    finder_data = v2_finder_data()
    # </script として解釈されないようにエスケープする（home_feat_ad と同じ扱い）。
    finder_json = json.dumps(finder_data, ensure_ascii=False).replace("</", "<\\/")

    cat, sub = a.get("category", ""), a.get("sub", "")
    cat_opts = "".join(
        f'<option value="{c["key"]}"{" selected" if c["key"] == cat else ""}>'
        f'{e(c["label"])}</option>' for c in CATS)
    sub_opts = "".join(
        f'<option value="{sc["key"]}"{" selected" if sc["key"] == sub else ""}>'
        f'{e(sc["label"])}</option>' for sc in finder_data.get(cat, []))
    band_opts = "".join(f'<option value="{lo}-{hi}">{e(label)}</option>'
                        for lo, hi, label in BUDGET_BANDS)
    ad = promo_slot("article_end", cat=cat, cls="finder-ad", count=1)
    return (
        '      <div class="side-box article-finder" data-finder '
        f'data-p="{e(p)}">\n'
        '        <p class="finder-title">条件で探す</p>\n'
        '        <select class="finder-select" data-role="cat">\n'
        '          <option value="">カテゴリーを選ぶ</option>\n'
        f'          {cat_opts}\n'
        '        </select>\n'
        '        <select class="finder-select" data-role="sub">\n'
        '          <option value="">サブ区分（すべて）</option>\n'
        f'          {sub_opts}\n'
        '        </select>\n'
        '        <select class="finder-select" data-role="band">\n'
        '          <option value="">予算（指定なし）</option>\n'
        f'          {band_opts}\n'
        '        </select>\n'
        '        <button type="button" class="finder-go" data-role="go">'
        'この条件で見る</button>\n'
        f'        <script type="application/json" class="finder-data">{finder_json}</script>\n'
        f'{ad}'
        '      </div>\n'
    )


def v2_side_ranking(a, p, n=8):
    """サイドバー：同じカテゴリーの人気記事。ホームの「よく読まれている
       記事」と同じ並び基準（直近の閲覧数、無ければ累計）を使う。
       写真は置かず順位＋タイトルだけにして、縦に4枚並ぶサイドバーの
       中で1枚あたりの高さを抑える。"""
    cat = a.get("category", "")
    items = [x for x in PUBLISHED if x["category"] == cat and x["slug"] != a["slug"]]
    items.sort(key=lambda x: (RANKING_HOME.get(x["slug"], 0), x.get("date", "")),
               reverse=True)
    items = items[:n]
    if not items:
        return "", set()
    rows = "".join(
        f'<li><a href="{p}articles/{x["slug"]}.html">'
        f'<span class="sl-no">{i + 1}</span>'
        f'<span>{e(x.get("list_title") or x["title"])}</span></a></li>'
        for i, x in enumerate(items))
    return (f'      <div class="side-box side-box-pc">\n'
            f'        <p class="finder-title">同じカテゴリーの人気記事</p>\n'
            f'        <ol class="side-list">{rows}</ol>\n'
            f'      </div>\n'), {x["slug"] for x in items}


def v2_side_new(a, p, exclude, n=8):
    """サイドバー：同じカテゴリーの新着記事。人気記事と同じ顔ぶれが
       重複しないよう、そちらで既に出した記事は除く（exclude）。
       PUBLISHED は既に新しい順なので、絞るだけで新着順になる。"""
    cat = a.get("category", "")
    items = [x for x in PUBLISHED
             if x["category"] == cat and x["slug"] != a["slug"]
             and x["slug"] not in exclude and not is_feature_article(x)][:n]
    if not items:
        return ""
    rows = "".join(
        f'<li><a href="{p}articles/{x["slug"]}.html">'
        f'<span>{e(x.get("list_title") or x["title"])}</span></a></li>'
        for x in items)
    return (f'      <div class="side-box side-box-pc">\n'
            f'        <p class="finder-title">同じカテゴリーの新着</p>\n'
            f'        <ul class="side-list">{rows}</ul>\n'
            f'      </div>\n')


def v2_side_search(p):
    """サイドバー：サイト内検索。search.js が起動時に ?q= を読んで検索を
       再現するので（assets/search.js の「起動：URLパラメータを復元」）、
       ただのGETフォームでも search.html 側で機能する。"""
    return (f'      <div class="side-box side-box-pc">\n'
            f'        <p class="finder-title">キーワードで探す</p>\n'
            f'        <form class="side-search-box" action="{p}search.html" '
            f'method="get" role="search">\n'
            f'          <input type="search" name="q" placeholder="{e(SEARCH_HINT)}" '
            f'aria-label="サイト内検索">\n'
            f'          <button type="submit">検索</button>\n'
            f'        </form>\n'
            f'      </div>\n')


def v2_side_features(p, a, n=6):
    """サイドバー：特集・比較の記事。個別レビューを読んでいる人に、
       横断して見られる記事があることを知らせる（内部リンクの導線も
       兼ねる。2026-09-28、サイドバーの下が余るというユーザー指摘で追加）。"""
    items = [x for x in PUBLISHED
             if x.get("category") == "feature" and x["slug"] != a["slug"]][:n]
    if not items:
        return ""
    rows = "".join(
        f'<li><a href="{p}articles/{x["slug"]}.html">'
        f'<span>{e(x.get("list_title") or x["title"])}</span></a></li>'
        for x in items)
    return (f'      <div class="side-box side-box-pc">\n'
            f'        <p class="finder-title">比較・選び方から探す</p>\n'
            f'        <ul class="side-list">{rows}</ul>\n'
            f'      </div>\n')


def v2_side_cats(p, a):
    """サイドバー：カテゴリーの一覧（記事数つき）。今読んでいる
       カテゴリーには印を付ける。一覧ページへの入口を記事側からも
       持たせて、巡回の行き止まりを減らす。"""
    cnt = {}
    for x in PUBLISHED:
        cnt[x.get("category", "")] = cnt.get(x.get("category", ""), 0) + 1
    rows = ""
    for c in CATS:
        n = cnt.get(c["key"], 0)
        if not n:
            continue
        on = " class=\"is-on\"" if c["key"] == a.get("category") else ""
        rows += (f'<li{on}><a href="{p}category-{c["key"]}.html">'
                 f'<span>{e(c["label"])}</span>'
                 f'<span class="sl-n">{n}</span></a></li>')
    if not rows:
        return ""
    return (f'      <div class="side-box side-box-pc">\n'
            f'        <p class="finder-title">カテゴリーから探す</p>\n'
            f'        <ul class="side-list is-cats">{rows}</ul>\n'
            f'      </div>\n')


def v2_side_recent(p, a, exclude, n=8):
    """サイドバー：カテゴリーをまたいだサイト全体の新着。同じ
       カテゴリーの新着（v2_side_new）と重複しないものだけ出す。"""
    items = [x for x in PUBLISHED
             if x["slug"] != a["slug"] and x["slug"] not in exclude
             and not is_feature_article(x)][:n]
    if not items:
        return ""
    rows = "".join(
        f'<li><a href="{p}articles/{x["slug"]}.html">'
        f'<span>{e(x.get("list_title") or x["title"])}</span></a></li>'
        for x in items)
    return (f'      <div class="side-box side-box-pc">\n'
            f'        <p class="finder-title">サイト全体の新着</p>\n'
            f'        <ul class="side-list">{rows}</ul>\n'
            f'      </div>\n')


def v2_side_recent_views():
    """サイドバー：この端末で最近見た記事。ホームの「最近見た記事」
       （v2_recent_views）と同じ器で、中身は assets/main.js が
       localStorage の履歴から描く（端末ごとに違うのでビルド時には
       決まらない）。タイルの形は一覧の記事タイル（.card）と同じ。
       履歴が無いあいだ・今読んでいる記事しか履歴が無いときは、
       枠ごと隠したままにする（hidden をJSが外す）。2026-09-28追加。"""
    return ('      <div class="side-box side-box-pc side-recent" '
            'data-recent-views-wrap hidden>\n'
            '        <p class="finder-title">最近見た記事</p>\n'
            '        <div class="card-grid" data-recent-views '
            'data-recent-limit="4"></div>\n'
            '      </div>\n')


def v2_home_side(p="./"):
    """ホームの右サイドバー。記事の区画（.home-body-main）の外に置く
       独立した列（2026-12-12、構成整理）。

       以前は「最近見た記事」だけで、履歴が無い人には列ごと出ず、
       履歴があっても数枚で終わって NEW 以降の右側が空いていた。
       検索・最近見た記事・比較／選び方・カテゴリー・PR（既存の
       promo_slot の広告枠。広告コード自体は書き換えない）を積み、
       最後の PR 枠を sticky にして本体の下まで何か見えている
       状態にする。出すのは列を並べる余地のある1440px以上だけ。
       狭い画面では横並びの区画（v2_recent_views）のほうを出す。"""
    dummy = {"category": "", "slug": ""}
    return ('    <aside class="home-side" aria-label="サイドバー">\n'
            + v2_side_search(p)
            + '      <div class="home-side-recent" data-recent-views-wrap hidden>\n'
            + v2_sec_head("RECENT", "最近見た記事", "is-side")
            + '        <div class="card-grid" data-recent-views '
              'data-recent-limit="4"></div>\n'
            + '      </div>\n'
            + v2_side_features(p, dummy)
            + v2_side_cats(p, dummy)
            + promo_slot("article_end",
                         cls="side-box side-box-pc side-promo home-side-promo",
                         count=3)
            + '    </aside>\n')

def v2_article_sidebar(p, a):
    """記事のサイドバー全体。「条件で探す」＋同カテゴリーの人気記事・
       新着＋サイト内検索の4枚を1つの追従列にまとめる（1枚だけだと
       PCで寂しいというユーザー指摘を受けて追加、2026-09-27）。"""
    ranking_html, ranked_slugs = v2_side_ranking(a, p)
    new_html = v2_side_new(a, p, ranked_slugs)
    # 同じカテゴリーで既に出した記事は、サイト全体の新着では省く
    shown = set(ranked_slugs)
    for x in PUBLISHED:
        if f'articles/{x["slug"]}.html' in new_html:
            shown.add(x["slug"])
    # 並び順：キーワード検索を先頭に置く（2026-09-28、ユーザー判断。
    # 探し直しの入口をいちばん上に出す）。そのあと条件で探す→履歴→
    # 同カテゴリー→横断の一覧、と「今の関心に近い順」に下げていく。
    return ('    <aside class="article-sidebar">\n'
            + v2_side_search(p)
            + v2_article_finder(p, a)
            + ranking_html
            + new_html
            + v2_side_features(p, a)
            + v2_side_cats(p, a)
            + v2_side_recent(p, a, shown)
            + v2_side_recent_views()
            + promo_slot("article_end", cat=a.get("category", ""),
                         cls="side-box side-box-pc side-promo", count=2)
            + '    </aside>\n')


def build_index():
    p = "./"
    # 幅の広いPC（1440px以上）では5列×2行＝10件出す。そこから下の
    # 画面幅では、CSSが6件・4件と間引く（.card-grid.is-home6）。
    # 多めに渡しておいて、何件見せるかはCSSだけで決める。
    # 15件渡すのは、見せる行の次の1行を「半分だけのぞかせる」ため
    # （2026-09-28、ユーザー判断。VIEW ALL の上に続きがあることを
    # 見せる。CSS の .card-grid.is-home6 > .card の nth-child 参照）。
    # 特集・選び方記事はFEATURE欄だけに掲載し、NEWと重複させない。
    latest = [a for a in PUBLISHED if not is_feature_article(a)][:15]

    # ピックアップは「その日のおすすめ」。全記事から3本を日替わりで選ぶ。
    # ビルドは公開のたびにしか走らないので、選び直しはブラウザ側で行う
    # （assets/main.js）。ここで入れておく3本は、JSが動かないときの中身。
    # モールの写真かどうか（sh）と出どころ（sp）・ASIN も渡す。
    # これが無いと、assets/main.js が組み直したタイルから is-shop が落ち、
    # モールの写真が object-fit:cover で切り取られてしまう
    # （規約が改変を認めていない）。台紙の見た目も新着とずれる。
    pool = v2_pool_json(PUBLISHED, p)
    day = int(datetime.date.today().strftime("%Y%m%d"))
    # RANKING と同じ10枚ならべる（スマホは同じ形の横カルーセル、PCは4列）
    PICK_N = 10
    picks = [PUBLISHED[(day * 7 + i * 13) % len(PUBLISHED)]
             for i in range(PICK_N)] if PUBLISHED else []
    seen, uniq = set(), []
    for a in picks + PUBLISHED:
        if a["slug"] in seen:
            continue
        seen.add(a["slug"])
        uniq.append(a)
        if len(uniq) >= PICK_N:
            break
    picks = uniq

    # サイトの規模と守備範囲を、記事タイルより先に見せる。
    # 中身が1行の帯なので、区画の上下の余白は他より詰める（is-stats）。
    body = v2_section(v2_home_stats(p), cls="is-stats")

    # ここから下（新着・特集・ランキング…）は、右にサイドバーを添えた
    # 器（.home-body）の中に入れる。サイドバーは記事ページと同じ考え方で
    # 区画の外に出す（2026-09-28、ユーザー判断）。
    # ヒーローの次に特集を置く。特集は「今週読む入口」として先に見せ、
    # その後に個別商品の新着を続けると、カードの羅列に見えにくい。
    feats = [a for a in PUBLISHED if a.get("category") == "feature"
             or kind_of(a) in ("guide", "roundup")][:8]
    main_html = ""
    if feats:
        # 中央1枚＋左右見切れのカルーセル（2026-12-12、B案採用）。
        # 最初から左右に前後が見えるよう、末尾と先頭の複製を両端に置く
        # （複製は読み上げ・タブ移動の対象から外す。循環は main.js）。
        def feat_card(a, clone=False):
            html = v2_card(a, p, flags="feature")
            if clone:
                html = html.replace(
                    'class="card"',
                    'class="card is-clone" aria-hidden="true" tabindex="-1"', 1)
            return html
        feat_cards = ""
        if len(feats) > 1:
            feat_cards += feat_card(feats[-1], clone=True)
        feat_cards += "".join(feat_card(a) for a in feats)
        if len(feats) > 1:
            feat_cards += feat_card(feats[0], clone=True)
        main_html += v2_section(
            v2_sec_head("FEATURE", "編集部の特集",
                        cls="has-feat-ad has-side-ad")
            + '      <div class="card-rail" data-rail>\n'
            + '        <button type="button" class="rail-btn is-prev" '
            'aria-label="前の特集" hidden><span aria-hidden="true"></span></button>\n'
            + '        <div class="card-grid is-feature is-rank is-home-feature is-feat-carousel">'
            + feat_cards + "</div>\n"
            + '        <button type="button" class="rail-btn is-next" '
            'aria-label="次の特集" hidden><span aria-hidden="true"></span></button>\n'
            + '      </div>\n'
            + v2_sec_more(f"{p}category-feature.html",
                          cls="has-feat-ad has-side-ad"),
            cls="is-section-frame")

    main_html += v2_section(
        v2_sec_head("NEW", "新着記事", cls="has-feat-ad has-side-ad")
        + '      <div class="home-featwrap">'
        + '<div class="card-grid is-home6">'
        + "".join(v2_card(a, p, flags="new") for a in latest) + "</div>"
        # 右端には何も置かない。ここは正方形のバナーを想定した枠で、
        # article_side（120x600の縦長）を入れていたため列の幅と
        # 合わず、並びが崩れていた（2026-09-28、ユーザー指摘で撤去）。
        # 「最近見た記事」は区画の外＝右サイドバー（v2_home_side）へ移した。
        + '</div>\n'
        + v2_sec_more(f"{p}new.html", cls="has-feat-ad has-side-ad"), tinted=True,
        cls="is-section-frame home-new")

    # ランキングの並びは、ランキングのページ（assets/main.js）と同じ規則で
    # 決める。直近の閲覧数があればそれを、無ければ累計を使い、同数なら
    # 新しい順。ここを PUBLISHED の頭から取ると、新着と同じ並びになる。
    # ホームのランキングは「週間」で並べる（ランキングのページの既定タブと同じ）
    rank_base = RANKING_HOME
    # 新着と同じく、のぞかせる1行ぶんを足して15件渡す
    top = sorted(PUBLISHED,
                 key=lambda a: (rank_base.get(a["slug"], 0), a.get("date", "")),
                 reverse=True)[:15]

    # スマホでは横並びのカルーセルにする（最大10件・左右見切れ・送りボタン）。
    # PCはこれまでどおり card-grid の並び（is-rail JS はスマホ幅のときだけ
    # ボタンを出す＝track が overflow-x:auto のときだけ）。
    main_html += v2_section(
        v2_sec_head("RANKING", "よく読まれている記事", cls="has-feat-ad has-side-ad")
        + '      <div class="home-featwrap">'
        + '<div class="card-rail" data-rail>\n'
        + '        <button type="button" class="rail-btn is-prev" '
        'aria-label="前の記事" hidden><span aria-hidden="true"></span></button>\n'
        + '        <div class="card-grid is-rank is-home6">'
        + "".join(v2_card(a, p, no=i + 1) for i, a in enumerate(top))
        + "</div>\n"
        + '        <button type="button" class="rail-btn is-next" '
        'aria-label="次の記事" hidden><span aria-hidden="true"></span></button>\n'
        + '      </div>'
        + '</div>\n'
        + v2_sec_more(f"{p}ranking.html", cls="has-feat-ad has-side-ad"),
        cls="is-section-frame")

    # 予算で探す枠はホームには置かない（2026-09-27、ユーザー判断）。
    # ホームは全カテゴリーが母数になり、価格帯が「安い/高い」以上の
    # 意味を持たない（カメラの2万円とパソコンの2万円を同じ帯にまとめても
    # 読者の探し方に合わない）。カテゴリー・サブ区分の一覧では引き続き
    # 使う（v2_budget、build_category / build_subcategory）ほか、
    # 記事側にはカテゴリー→予算の順で選べる v2_article_finder を置いた。
    # 代わりに、カテゴリーをまたいでも単位がそろう「口コミ件数・評価」
    # を軸にした帯を置く（v2_review_rank）。「今日のおすすめ」タブに
    # 旧・今日のピックアップの中身を吸収したので、ピックアップ単独の
    # 区画はここでは作らない（2026-09-27、ユーザー判断）。
    review_rank = v2_review_rank(
        p, html.escape(json.dumps(pool, ensure_ascii=False), quote=True), picks)
    if review_rank:
        main_html += v2_section(
            v2_sec_head("PICK", "口コミ・おすすめで探す",
                        cls="has-feat-ad has-side-ad")
            + review_rank,
            cls="is-section-frame")

    # スマホのホームは「新着記事」「ランキング」が横並び（.home-featwrap）に
    # ならず広告を置く余地が無いので、ピックアップの下に広告を3件挟む。
    # 周りが記事タイル（.card-grid）なので、一覧末尾の横長の行
    # （promo_row_slot）ではなく、記事と同じ正方形寄りのタイルで
    # そろえる（promo_slot と同じ card-grid.is-3）。他の段と同じく
    # 見出し（PR ----）を立て、PCは左にバナーを1本添える。
    home_ad = promo_slot("list_end", count=5)
    if home_ad.strip():
        main_html += v2_section(
            v2_sec_head("PR", "気になる商品・キャンペーン",
                        cls="has-feat-ad has-side-ad")
            + '      <div class="home-featwrap">'
            + home_ad + '</div>\n', cls="is-ad-only is-section-frame")

    # 横長バナーの帯はホームに置かない（promo_band は残してある）。
    # サイトの顔にあたる場所で、古い規格のバナーが浮くため。
    slots = ad_slot("top")
    if slots.strip():
        main_html += v2_section(slots)

    # 見出し・ボタンは、新着記事などと同じく広告ぶんを差し引いた幅に
    # そろえる（この区画に広告は無いが、縦に並べたときの左右をそろえる）。
    main_html += v2_section(
        v2_sec_head("CATEGORY", "カテゴリーから探す",
                    cls="has-feat-ad has-side-ad")
        + v2_cat_carousel(p)
        + v2_sec_more(f"{p}categories.html", cls="has-feat-ad has-side-ad"),
        cls="is-section-frame")

    # サイトそのものの構造化データ。検索結果にサイト名と検索窓を出す材料。
    # alternateName は「人がこのサイトを呼ぶときの別表記」を並べる
    # （Googleのサイト名・指名検索の手がかり）。キャッチコピー付きの
    # 題名を入れていた頃は、英字表記の MONOBASE が伝わっていなかった。
    alt_names = ["MONOBASE", "monobase", "monobase.site"]
    site_ld = [
        {"@context": "https://schema.org", "@type": "WebSite",
         "name": NAME, "alternateName": alt_names,
         "url": BASE_URL + "/",
         "inLanguage": "ja",
         "description": f"{SUBTITLE}。{SITE['description']}",
         "potentialAction": {
             "@type": "SearchAction",
             "target": {"@type": "EntryPoint",
                        "urlTemplate": f"{BASE_URL}/search?q={{search_term_string}}"},
             "query-input": "required name=search_term_string"}},
        {"@context": "https://schema.org", "@type": "Organization",
         "name": NAME, "alternateName": alt_names,
         "slogan": SUBTITLE, "url": BASE_URL + "/",
         "description": f"{SUBTITLE}。{SITE['description']}",
         "logo": {"@type": "ImageObject",
                  "url": f"{BASE_URL}/assets/img/apple-touch-icon.png",
                  "width": 180, "height": 180},
         "email": SITE.get("email", "")},
    ]
    ld_js = "".join('<script type="application/ld+json">'
                    + json.dumps(x, ensure_ascii=False) + "</script>\n"
                    for x in site_ld)
    body += ('  <div class="home-body">\n'
             '    <div class="home-body-main">\n'
             + main_html
             + '    </div>\n'
             + v2_home_side(p)
             + '  </div>\n')

    # 最近見た記事は、スマホではホーム本体の最後＝CATEGORYの下に置く。
    # PCでは引き続き右サイドバー版（v2_home_side）を使い、この区画はCSSで
    # 隠すため、PCの配置は変わらない。初訪問時はJSが履歴を見つけるまで
    # 枠ごと hidden のままにする。
    body += v2_recent_views(p)

    return page(f"{NAME}｜{SUBTITLE}", f"{SUBTITLE}。{SITE['description']}", "home", p, BASE_URL + "/", body,
                body_class="is-home", hero_slot=v2_hero(p), extra_js=ld_js,
                image="")


def v2_sub_nav(c, p, current_sub=""):
    """カテゴリー一覧の絞り込み。記事0件のサブ区分は出さない
       （押しても空の一覧になるため）。選択中は地を反転させて示す。"""
    subs = []
    for sc in c.get("sub", []):
        n = len([a for a in PUBLISHED if listed_in(a, c["key"], sc["key"])])
        if n:
            subs.append((sc, n))
    if not subs:
        return ""
    total = len([a for a in PUBLISHED if listed_in(a, c["key"])])
    items = [f'<a class="sub-chip{"" if current_sub else " is-on"}" '
             f'href="{p}category-{c["key"]}.html">すべて<span class="n">{total}</span></a>']
    for sc, n in subs:
        on = " is-on" if current_sub == sc["key"] else ""
        items.append(f'<a class="sub-chip{on}" '
                     f'href="{p}category-{c["key"]}-{sc["key"]}.html">'
                     f'{e(sc["label"])}<span class="n">{n}</span></a>')
    # 開閉ボタンとパネルの器は v2_list_controls が付ける（2026-12-13圧縮）。
    # ここでは選択肢（サブ区分の札）だけを返す。
    return f'<div class="sub-chips">{"".join(items)}</div>'


# 一覧の区画の余白。下を80pxも取ると、すぐ下に続くAmazonの案内との間が
# 開きすぎる（スマホで、最後の広告からボタンまで152pxあった）。
LIST_PAD = "padding:40px 0 28px"


def v2_list_tools(items):
    """一覧の並び替え・絞り込み（2026-12-12追加）。
    並び替えは評価・口コミ件数・価格、絞り込みはデメリット記載の
    有無と「向いている人」タグ。実処理は assets/main.js が行い、
    JSが無ければ元の並びのまま全件出る。"""
    if len(items) < 3:
        return ""
    present = [k for k, _l, _p in AUDIENCE_TAGS
               if any(k in audience_keys(a) for a in items)]
    aud_opts = "".join(
        f'<option value="{k}">{e(AUDIENCE_LABEL[k])}</option>' for k in present)
    aud = (f'<label class="lt-field"><span>向いている人</span>'
           f'<select data-lt-audience><option value="">すべて</option>'
           f'{aud_opts}</select></label>') if present else ""
    # 開閉ボタンとパネルの器は v2_list_controls が付ける（2026-12-13圧縮）。
    # 件数はページタイトル行の右寄せ表示をJSが更新するので、ここには出さない。
    return (
        '<label class="lt-field"><span>並び替え</span>'
        '<select data-lt-sort>'
        '<option value="new">新しい順</option>'
        '<option value="rating">評価が高い順</option>'
        '<option value="reviews">口コミが多い順</option>'
        '<option value="price-asc">価格が安い順</option>'
        '<option value="price-desc">価格が高い順</option>'
        '</select></label>'
        + aud
        + '<label class="lt-check"><input type="checkbox" data-lt-cons>'
          '<span>デメリット記載あり</span></label>')


def v2_list_controls(filter_html="", sort_html=""):
    """一覧上部の「絞り込み」「並び替え」開閉ボタン（2026-12-13圧縮）。

    普段はボタン2つだけを横並びで出し、押した側の選択肢を下に開く。
    開いているボタンは黒地で示す（assets/main.js が is-on を付ける）。
    JSが無ければ選択肢を出したままにする（noscript の上書き）。"""
    if not filter_html and not sort_html:
        return ""
    btns, panels = "", ""
    if filter_html:
        btns += ('<button type="button" class="list-toggle" data-list-toggle '
                 'aria-expanded="false" aria-controls="list-filter-panel">'
                 '絞り込み<span class="lt-arrow" aria-hidden="true"></span></button>')
        panels += (f'<div class="list-panel" id="list-filter-panel" hidden>'
                   f'<p class="list-panel-label">絞り込み</p>{filter_html}</div>')
    if sort_html:
        btns += ('<button type="button" class="list-toggle" data-list-toggle '
                 'aria-expanded="false" aria-controls="list-sort-panel">'
                 '並び替え<span class="lt-arrow" aria-hidden="true"></span></button>')
        panels += (f'<div class="list-panel list-tools" id="list-sort-panel" '
                   f'data-list-tools hidden>{sort_html}</div>')
    return ('<div class="list-controls">' + btns + panels +
            '<noscript><style>.list-panel[hidden]{display:block}</style></noscript>'
            '</div>\n')


def build_compare():
    p = "./"
    body = v2_page_head(
        "商品を比較する",
        crumbs=[("ホーム", f"{p}index.html"), ("商品を比較する", None)],
        lead="一覧のカードで「比較」にチェックした商品（最大3件）を、"
             "価格・評価・口コミ件数・良い点と気になる点で横並びに比べられます。"
             "データが無い項目は「—」と表示します。")
    body += v2_section(
        '<div data-compare-root><p class="empty-state">比較する商品が'
        'まだ選ばれていません。一覧のカードにある「比較」ボタンで'
        '2〜3件選んでください。</p></div>',
        style=LIST_PAD)
    return page(f"商品を比較する - {NAME}",
                f"{NAME}の商品比較ページです。気になる商品を最大3件まで横並びで比べられます。",
                "", p, f"{BASE_URL}/compare.html", body,
                body_class="is-listing", noindex=True,
                crumbs=[("ホーム", f"{p}index.html"), ("商品を比較する", None)])


def build_favorites():
    p = "./"
    body = v2_page_head(
        "お気に入り",
        crumbs=[("ホーム", f"{p}index.html"), ("お気に入り", None)],
        lead="カードのハートで保存した記事の一覧です。"
             "保存先はこのブラウザの中だけ（ログイン不要）で、"
             "外部に送信されることはありません。")
    body += v2_section(
        '<div data-favorites-root><p class="empty-state">お気に入りは'
        'まだありません。一覧のカードにあるハートボタンで保存できます。</p></div>',
        style=LIST_PAD)
    return page(f"お気に入り - {NAME}",
                f"{NAME}のお気に入り一覧です。保存した記事をこのブラウザで見返せます。",
                "", p, f"{BASE_URL}/favorites.html", body,
                body_class="is-listing", noindex=True,
                crumbs=[("ホーム", f"{p}index.html"), ("お気に入り", None)])


def build_audience():
    p = "./"
    counts = {k: sum(1 for a in PUBLISHED if k in audience_keys(a))
              for k, _l, _pat in AUDIENCE_TAGS}
    chips = "".join(
        f'<button type="button" class="chip" data-audience-chip="{k}">'
        f'{e(label)}<span class="n">{counts[k]}</span></button>'
        for k, label, _pat in AUDIENCE_TAGS if counts[k])
    body = v2_page_head(
        "向いている人で探す",
        crumbs=[("ホーム", f"{p}index.html"), ("向いている人で探す", None)],
        lead="各記事の結論に書かれた「向いている人」を切り口に、"
             "記事を探せます。タグは記事本文に実際に書かれている"
             "内容から付けています。")
    inner = ('<div class="search-panel"><div class="chip-group is-open">'
             '<p class="chip-label en-label">FOR YOU</p>'
             f'<div class="chips" data-audience-chips>{chips}</div></div>'
             '<p class="search-status" data-audience-status aria-live="polite"></p></div>'
             '<div class="row-list" data-audience-results></div>'
             '<p class="empty-state" data-audience-empty>上の切り口を選ぶと、'
             '当てはまる記事がここに出ます。</p>')
    body += v2_section(inner, style="padding:36px 0 80px")
    return page(f"向いている人で探す - {NAME}",
                f"{NAME}の記事を「向いている人」の切り口で探せるページです。",
                "", p, f"{BASE_URL}/audience.html", body,
                body_class="is-listing",
                crumbs=[("ホーム", f"{p}index.html"), ("向いている人で探す", None)],
                extra_js=breadcrumb_ld([
                    ("ホーム", f"{BASE_URL}/"),
                    ("向いている人で探す", f"{BASE_URL}/audience.html")]))


def build_category(c):
    p = "./"
    items = [a for a in PUBLISHED if listed_in(a, c["key"])]
    body = v2_page_head(c["label"] + "の記事",
                        crumbs=[("ホーム", f"{p}index.html"), (c["label"], None)],
                        lead=c["lead"], count=len(items),
                        extra=v2_list_controls(v2_sub_nav(c, p),
                                               v2_list_tools(items)))
    # 予算で探す枠。ホームは全記事対象だが、ここはこのカテゴリーの記事
    # だけに絞る。「このカテゴリーの中で、自分の予算で買える物」を
    # 探す入口が無かった（絞り込みは絞り込み＝サブ区分しか無かった）。
    budget = v2_budget(items, p, min_priced=BUDGET_MIN_PRICED_SCOPED,
                       min_band=BUDGET_MIN_BAND_SCOPED)
    if budget:
        body += v2_section(v2_sec_head("BUDGET", "予算で探す") + budget,
                           cls="is-budget-section")
    # 一覧の末尾に広告を置く。新着・ランキングには入れていたが、
    # カテゴリーは入れ忘れていた（41ページあり、取りこぼしが大きい）。
    # 上に「予算で探す」があるときは、ここに見出しを立てる。見出しが無いと
    # 予算の3枚とこの一覧が同じ形のタイルで続き、区画の境目が「一覧の途中の
    # 謎の隙間」に見えていた（2026-09-30、ユーザー指摘）。
    all_head = v2_sec_head("ALL", "すべての記事") if budget else ""
    all_note = ('<p class="all-note">このカテゴリーの記事をすべて'
                '並べています。並び替え・絞り込みはページ上部のボタンから'
                'できます。</p>\n'
                if budget else "")
    body += v2_section(all_head + all_note
                       + v2_rows(items, p, detail=True,
                                 feature_list=c["key"] == "feature")
                       + promo_row_slot(),
                       style=LIST_PAD, cls="is-all-section")
    return page(f'{c["label"]}の記事一覧 - {NAME}',
                c["lead"][:110], c["key"], p,
                f'{BASE_URL}/category-{c["key"]}.html', body,
                body_class="is-listing",
                crumbs=[("ホーム", f"{p}index.html"), (c["label"], None)],
                image="",
                extra_js=breadcrumb_ld([
                    ("ホーム", f"{BASE_URL}/"),
                    (c["label"], f'{BASE_URL}/category-{c["key"]}.html')]))


SUBCAT_NOINDEX_MIN = 3   # これ未満の一覧ページは実質1〜2件の中身しかなく、
                         # AdSenseの審査で「有用性の低いコンテンツ」として
                         # サイト全体の評価を引き下げる薄いページになりやすい
                         # （2026-09-18、審査不合格を受けて追加）。
                         # noindex,follow にしてインデックスからは外すが、
                         # リンクは辿らせるのでクロール自体は妨げない。
                         # 数えるのは index する記事だけ（2026-09-29）。
                         # 掲載本数で数えていた頃は、9本載っていても全部
                         # noindex の記事、という一覧が index されていた。


def subcat_indexable(key, sub):
    """サブ区分の一覧を index するか。sitemap 側もこれを使う
       （ずらすと「noindex なのに sitemap にある」ページが生まれる）。"""
    return sum(1 for a in PUBLISHED
               if listed_in(a, key, sub)
               and indexable(a)) >= SUBCAT_NOINDEX_MIN


def build_subcategory(c, sc):
    """サブカテゴリーの一覧ページ。記事が1本以上あるときだけ作る。
       記事数が少ないページは noindex にして、検索結果や審査からは隠す。"""
    p = "./"
    items = [a for a in PUBLISHED if listed_in(a, c["key"], sc["key"])]
    body = v2_page_head(sc["label"],
                        crumbs=[("ホーム", f"{p}index.html"),
                                (c["label"], f'{p}category-{c["key"]}.html'),
                                (sc["label"], None)],
                        lead=f'{c["label"]}のうち、{sc["label"]}に分類した記事です。',
                        count=len(items),
                        extra=v2_list_controls(v2_sub_nav(c, p, sc["key"]),
                                               v2_list_tools(items)))
    budget = v2_budget(items, p, min_priced=BUDGET_MIN_PRICED_SCOPED,
                       min_band=BUDGET_MIN_BAND_SCOPED)
    if budget:
        body += v2_section(v2_sec_head("BUDGET", "予算で探す") + budget,
                           cls="is-budget-section")
    all_head = v2_sec_head("ALL", "すべての記事") if budget else ""   # build_category と同じ
    all_note = ('<p class="all-note">この区分の記事をすべて'
                '並べています。並び替え・絞り込みはページ上部のボタンから'
                'できます。</p>\n'
                if budget else "")
    body += v2_section(all_head + all_note
                       + v2_rows(items, p,
                                 feature_list=c["key"] == "feature"),
                       style="padding:40px 0 80px", cls="is-all-section")
    return page(f'{sc["label"]}の記事一覧 - {NAME}',
                f'{NAME}の{sc["label"]}に関する記事一覧です。利用者の声と仕様をもとに整理しています。',
                c["key"], p,
                f'{BASE_URL}/category-{c["key"]}-{sc["key"]}.html', body,
                body_class="is-listing", current_sub=sc["key"],
                crumbs=[("ホーム", f"{p}index.html"),
                        (c["label"], f'{p}category-{c["key"]}.html'),
                        (sc["label"], None)],
                image="", noindex=not subcat_indexable(c["key"], sc["key"]),
                extra_js=breadcrumb_ld([
                    ("ホーム", f"{BASE_URL}/"),
                    (c["label"], f'{BASE_URL}/category-{c["key"]}.html'),
                    (sc["label"], f'{BASE_URL}/category-{c["key"]}-{sc["key"]}.html')]))


def build_categories():
    """カテゴリーの一覧ページ。ヘッダーの CATEGORY と、トップの
       CATEGORY 区画の「VIEW ALL」の行き先。以前はサイトマップへ
       送っていたが、押した先が別物の画面に見えるのでここを用意した。"""
    p = "./"
    body = v2_page_head("カテゴリー",
                        lead="扱っている分野の一覧です。気になる分野からお進みください。",
                        count=len(CATS), count_unit="CATEGORIES")
    body += v2_section(v2_cat_grid(p, "is-all"), style="padding:40px 0 80px")
    return page(f"カテゴリー一覧 - {NAME}",
                f"{NAME}のカテゴリー一覧です。家電・パソコン・美容・キッチンなど{len(CATS)}分野に分けて、利用者の声と公式仕様をもとにした記事をまとめています。",
                "", p, f"{BASE_URL}/categories.html", body, body_class="is-listing",
                crumbs=[("ホーム", f"{p}index.html"), ("カテゴリー", None)],
                extra_js=breadcrumb_ld([("ホーム", f"{BASE_URL}/"),
                                        ("カテゴリー", f"{BASE_URL}/categories.html")]))


def build_new():
    """新着一覧。トップの NEW からの行き先。
       掲載から1週間以内の記事だけを出す。「新着」という名前のページに
       何ヶ月も前の記事まで並ぶと、更新が止まっているサイトに見える。"""
    p = "./"
    cutoff = (datetime.date.fromisoformat(today_jst()) - datetime.timedelta(days=7)).isoformat()
    items = sorted(
        [a for a in PUBLISHED
         if a.get("date", "") >= cutoff and not is_feature_article(a)],
        key=lambda a: a.get("date", ""), reverse=True)
    body = v2_page_head("新着記事",
                        lead="掲載から1週間以内の記事を、新しい順に並べています。", count=len(items),
                        extra=v2_list_controls("", v2_list_tools(items)))
    body += v2_section(v2_rows(items, p, flags="new") + promo_row_slot(),
                       style=LIST_PAD)
    return page(f"新着記事 - {NAME}", f"{NAME}の新着記事一覧です。利用者の声と公式仕様を突き合わせた商品レビュー・選び方ガイドを、公開の新しい順に並べています。", "new", p,
                f"{BASE_URL}/new.html", body, body_class="is-listing",
                crumbs=[("ホーム", f"{p}index.html"), ("新着記事", None)],
                extra_js=breadcrumb_ld([("ホーム", f"{BASE_URL}/"),
                                        ("新着記事", f"{BASE_URL}/new.html")]))


def build_ranking():
    """よく読まれている記事のページ。"""
    p = "./"
    body = v2_page_head("よく読まれている記事",
                        crumbs=[("ホーム", f"{p}index.html"), ("よく読まれている記事", None)],
                        lead="読まれている順に並べています。")
    # 広告は一覧と同じ器（.rank-page）の中に入れる。外に出すと、
    # ランキングの枠だけ幅が狭いぶん、広告の行だけ横に広くなってしまう。
    body += v2_section('      <div class="rank-page">\n'
                       + rank_panel(p, 10, promo_row_slot("is-rank"), tabs=True)
                       + '      </div>\n',
                       style=LIST_PAD)
    return page(f"よく読まれている記事 - {NAME}",
                f"{NAME}でよく読まれている記事のランキングです。実際に読まれている順に並べているので、いま関心の集まっている商品から探せます。", "ranking", p,
                f"{BASE_URL}/ranking.html", body, body_class="is-listing",
                # 一覧は assets/main.js が後から入れるので、HTML の時点では
                # 見出しだけの空ページ。中身の無いページとして評価されない
                # よう index から外す（リンクは辿らせる）。2026-09-29
                noindex=True,
                crumbs=[("ホーム", f"{p}index.html"), ("よく読まれている記事", None)],
                extra_js=breadcrumb_ld([
                    ("ホーム", f"{BASE_URL}/"),
                    ("よく読まれている記事", f"{BASE_URL}/ranking.html")]))


def build_sitemap():
    """人が読むサイトマップ。ヘッダーの CATEGORY と引き出しメニューからの行き先。
       検索エンジン向けの sitemap.xml とは別物で、こちらは
       「どこに何があるか」を一枚で見渡すための一覧。"""
    p = "./"

    # sitemap.xml と同じ判定で内訳を算出し、閲覧者にも「261件」の意味が
    # 分かるようにする。記事数と sitemap のURL数を混同させないため、
    # noindex の記事・小分類は件数に含めない。
    sitemap_article_count = sum(1 for a in PUBLISHED if indexable(a))
    sitemap_main_count = sum(
        1 for c in CATS
        if any(a["category"] == c["key"] for a in PUBLISHED)
    )
    sitemap_sub_count = sum(
        1 for c in CATS for sc in c.get("sub", [])
        if subcat_indexable(c["key"], sc["key"])
    )
    sitemap_entry_count = 4  # ホーム・新着記事・カテゴリー一覧・向いている人
    sitemap_entry_count += 6  # 運営者情報等の固定ページ
    if FEAT.get("contact_form"):
        sitemap_entry_count += 1
    sitemap_url_count = (sitemap_entry_count + sitemap_main_count
                         + sitemap_sub_count + sitemap_article_count)

    def links(items):
        return "".join(f'<li><a href="{e(u)}">{e(t)}</a></li>' for t, u in items)

    main_links = [("ホーム", f"{p}index.html"), ("新着記事", f"{p}new.html"),
                  ("よく読まれている記事", f"{p}ranking.html")]
    if FEAT.get("search"):
        main_links.append(("サイト内検索", f"{p}search.html"))
    if FEAT.get("contact_form"):
        main_links.append(("お問い合わせ", f"{p}contact.html"))
    about_links = [("運営者情報", f"{p}about.html"),
                   ("記事作成方針", f"{p}editorial-policy.html"),
                   ("広告掲載について", f"{p}advertising.html"),
                   ("プライバシーポリシー", f"{p}privacy.html"),
                   ("免責事項", f"{p}disclaimer.html")]

    inner = ('      <div class="sitemap-cols">\n'
             '        <div class="sitemap-block"><h2 class="en-label">MAIN</h2>\n'
             f'          <ul class="sitemap-list">{links(main_links)}</ul></div>\n'
             '        <div class="sitemap-block"><h2 class="en-label">ABOUT</h2>\n'
             f'          <ul class="sitemap-list">{links(about_links)}</ul></div>\n'
             '      </div>\n')

    # ---- カテゴリー。サブ区分は記事のあるものだけ出す ----
    cat_rows = ""
    for c in CATS:
        n = len([a for a in PUBLISHED if a["category"] == c["key"]])
        cat_rows += (f'<li><a href="{p}category-{c["key"]}.html">{e(c["label"])}'
                     f'<span class="n">{n}</span></a></li>')
    inner += ('      <div class="sitemap-block is-wide"><h2 class="en-label">CATEGORY</h2>\n'
              f'        <ul class="sitemap-list is-cols">{cat_rows}</ul></div>\n')

    for c in CATS:
        arts = [a for a in PUBLISHED if a["category"] == c["key"]]
        if not arts:
            continue
        subs = ""
        for sc in c.get("sub", []):
            n = len([a for a in arts if a.get("sub") == sc["key"]])
            if n:
                subs += (f'<li><a href="{p}category-{c["key"]}-{sc["key"]}.html">'
                         f'{e(sc["label"])}<span class="n">{n}</span></a></li>')
        rows = "".join(
            f'<li><a href="{p}articles/{e(a["slug"])}.html">'
            f'{e(a.get("list_title") or a["title"])}'
            f'<span class="n">{e(a.get("date",""))}</span></a></li>' for a in arts)
        inner += ('      <div class="sitemap-block is-wide">'
                  f'<h2 class="en-label">{e(c["label"])}</h2>\n'
                  + (f'        <ul class="sitemap-list is-cols">{subs}</ul>\n' if subs else "")
                  + f'        <ul class="sitemap-list is-cols">{rows}</ul></div>\n')

    sitemap_lead = (
        f"検索エンジン向け sitemap.xml は {sitemap_url_count} URL です。"
        f"内訳は公開記事 {sitemap_article_count} 本、"
        f"大分類 {sitemap_main_count} ページ、索引対象の小分類 {sitemap_sub_count} ページ、"
        f"入口・固定ページ {sitemap_entry_count} ページです。"
    )
    body = v2_page_head("サイトマップ",
                        crumbs=[("ホーム", f"{p}index.html"), ("サイトマップ", None)],
                        lead=sitemap_lead)
    body += v2_section(inner, style="padding:40px 0 80px")
    return page(f"サイトマップ - {NAME}",
                f"{NAME}のサイトマップです。sitemap.xml は {sitemap_url_count} URL（公開記事 {sitemap_article_count} 本、大分類 {sitemap_main_count} ページ、索引対象の小分類 {sitemap_sub_count} ページ、入口・固定ページ {sitemap_entry_count} ページ）です。", "", p,
                f"{BASE_URL}/sitemap.html", body, body_class="is-listing",
                crumbs=[("ホーム", f"{p}index.html"), ("サイトマップ", None)],
                extra_js=breadcrumb_ld([("ホーム", f"{BASE_URL}/"),
                                        ("サイトマップ", f"{BASE_URL}/sitemap.html")]))


def build_search():
    p = "./"
    tags = sorted({t for a in PUBLISHED for t in a.get("tags", [])})
    chips = "".join(f'<button type="button" class="chip" data-tag="{e(t)}">{e(t)}</button>'
                    for t in tags)
    # カテゴリーごとの「そのカテゴリーの記事に付いているタグ」。カテゴリーを
    # 選んだら、タグはこれだけに絞って高さの制限を外し、スクロールなしで
    # 全部出す（2026-09-29、ユーザー指摘：内部スクロールは見にくい）。
    # 並びは記事数の多い順（同数は名前順）。1本にしか付いていないタグが
    # 大半なので、よく使われるものを上に出す。
    by_cat = {}
    for a in PUBLISHED:
        cnt = by_cat.setdefault(a.get("category", ""), {})
        for t in a.get("tags", []):
            cnt[t] = cnt.get(t, 0) + 1
    # 値は [タグ, 記事数] の組。2本以上の記事に付いたタグだけを先に出し、
    # 残り（1本にしか付いていないもの）は「もっと見る」で開く（2026-09-29、
    # ユーザー判断。パソコンは279個あり、全部出すとスマホで約4,500pxになった）。
    cat_tags = {k: [[t, n] for t, n in sorted(v.items(), key=lambda x: (-x[1], x[0]))]
                for k, v in by_cat.items()}
    cat_tags_attr = e(json.dumps(cat_tags, ensure_ascii=False, separators=(",", ":")))
    catchips = "".join(f'<button type="button" class="chip" data-cat="{c["key"]}">'
                       f'{e(c["label"])}</button>' for c in CATS)
    inner = f'''      <div class="search-panel">
        <form class="search-field" role="search" onsubmit="return false;">
          <span class="ic" aria-hidden="true">{IC_SEARCH_V2}</span>
          <input type="search" id="searchInput" placeholder="キーワードを入力" aria-label="サイト内検索" autocomplete="off">
          <button type="button" id="searchClear">クリア</button>
        </form>

        <div class="chip-group is-open" id="catGroup">
          <p class="chip-label en-label">CATEGORY</p>
          <div class="chips" id="catChips">{catchips}</div>
        </div>

        <div class="chip-group is-open" id="tagGroup" hidden>
          <p class="chip-label en-label">TAG</p>
          <div class="chips is-scroll" id="tagChips" data-cat-tags="{cat_tags_attr}">{chips}</div>
          <button type="button" class="tag-more" id="tagMore" aria-controls="tagChips" hidden></button>
        </div>

        <p class="search-status" id="searchStatus" aria-live="polite"></p>
      </div>

      <div class="row-list" id="searchResults"></div>
      <p class="empty-state" id="searchEmpty" hidden>該当する記事が見つかりませんでした。<br>
        キーワードを短くするか、カテゴリー・タグの選択を外してみてください。</p>
'''
    body = v2_page_head("サイト内検索",
                        crumbs=[("ホーム", f"{p}index.html"), ("サイト内検索", None)],
                        lead="キーワード・カテゴリー・タグから記事を探せます。"
                             "検索はすべてブラウザの中で動くので、入力した内容が送信されることはありません。")
    body += v2_section(inner, style="padding:36px 0 80px")
    return page(f"サイト内検索 - {NAME}", f"{NAME}のサイト内検索。キーワードとタグで記事を絞り込めます。",
                "search", p, BASE_URL + "/search.html", body,
                extra_js=f'<script src="./assets/search.min.js?v={ASSET_V}"></script>\n',
                body_class="is-listing", noindex=True,
                crumbs=[("ホーム", f"{p}index.html"), ("サイト内検索", None)])


# ============================================================ Worker
def worker_js(maintenance):
    """Cloudflare Workers の入口。中身は tools/worker.template.js。
       やっていることは2つ。

       1. 管理画面の入口をそろえる
          /admin.html を /admin に寄せる。保護は Cloudflare Access が
          /admin を見張って行うので、入口を1つにしておかないと
          片方だけ素通りしてしまう。
       2. メンテナンス表示
          有効なあいだ、全ページを 503 の「準備中」に差し替える。"""
    tpl = io.open(os.path.join(ROOT, "tools", "worker.template.js"),
                  encoding="utf-8").read()
    return tpl.replace("__MAINTENANCE__", "true" if maintenance else "false")


# ============================================================ 固定ページ
def static_pages():
    p = "./"
    # 「最終更新」はビルド日ではなく、規約の文面を変えた日を出す。
    # ビルドのたびに日付が動くと、生成物が毎日変わってしまう。
    today = jp_date(SITE.get("legal_updated")
                    or datetime.date.today().isoformat())
    out = []

    # 実際に動いているものだけを書く。設定を切ったら記述も消える。
    _ep = (FEAT.get("contact_form_endpoint") or "").strip()
    form_note = ""
    if FEAT.get("contact_form") and _ep:
        _host = urllib.parse.urlparse(_ep).netloc or _ep
        form_note = ('\n      <p>お問い合わせフォームの送信内容は、外部のフォーム受付サービス'
                     f'（{e(_host)}）を経由して当サイトの連絡先メールアドレスへ転送されます。'
                     '当サイトはサーバー側の処理を持たないため、送信内容の一時的な保管は'
                     '当該サービスの管理下で行われます。詳細は各サービスのプライバシーポリシーをご確認ください。</p>')

    # AdSense は読み込みタグを置いた時点で Cookie を使うため、
    # 「利用する場合があります」ではなく、使っていると書く。
    if ads_on():
        ad_note = ('      <p>当サイトでは、第三者配信の広告サービスとして Google AdSense を利用しています。'
                   'Google を含む第三者配信事業者は、Cookie を使用して、ユーザーが当サイトや他のサイトに'
                   '過去にアクセスした際の情報に基づいて広告を配信することがあります。'
                   'Google が広告 Cookie を使用することにより、ユーザーは'
                   '<a href="https://adssettings.google.com/" target="_blank" rel="noopener">広告設定</a>'
                   'でパーソナライズ広告を無効にできます。'
                   'また <a href="https://www.aboutads.info/choices/" target="_blank" rel="noopener">www.aboutads.info</a>'
                   'から、第三者配信事業者の Cookie を無効にすることもできます。</p>\n')
    else:
        ad_note = ('      <p>第三者配信の広告サービスを利用する場合、広告配信事業者がユーザーの興味に応じた広告を'
                   '表示するために Cookie を使用することがあります。Cookie を無効にする設定および'
                   'パーソナライズ広告の詳細については、各配信事業者のサイトをご確認ください。</p>\n')

    privacy = f'''      <h2>個人情報の利用目的</h2>
      <p>当サイトでは、お問い合わせをいただく際に、氏名・メールアドレス等の個人情報をご入力いただく場合があります。取得した個人情報は、お問い合わせに対する回答や必要な情報を電子メールでご連絡する場合にのみ利用し、それ以外の目的では利用いたしません。</p>{form_note}

      <h2>個人情報の第三者への開示</h2>
      <p>取得した個人情報は適切に管理し、次のいずれかに該当する場合を除き、第三者に開示することはありません。</p>
      <ul>
        <li>本人のご同意がある場合</li>
        <li>法令に基づき開示が必要となる場合</li>
        <li>人の生命・身体または財産の保護のために必要があり、本人の同意を得ることが困難な場合</li>
      </ul>

      <h2>アクセス解析ツールについて</h2>
      <p>当サイトでは、サイトの利用状況を把握するために Google Analytics を利用しています。このツールはトラフィックデータの収集のために Cookie を使用しますが、このデータは匿名で収集されており、個人を特定するものではありません。この機能はブラウザの設定で Cookie を無効にすることで収集を拒否できます。</p>

      <h2>広告・アフィリエイトについて</h2>
      <p>Amazonのアソシエイトとして、{e(NAME)}は適格販売により収入を得ています。当サイトは、Amazonアソシエイト・プログラムのほか、楽天アフィリエイト、およびバリューコマース（Yahoo!ショッピング）に参加しています。記事内の商品リンクを経由して購入いただいた場合、当サイトに紹介料が入ることがあります。</p>
      <p>これらのアフィリエイトリンクをクリックすると、成果の計測のために各プログラムの提供事業者が Cookie を設定することがあります。Cookie に個人を特定する情報は含まれません。取り扱いの詳細は各事業者のプライバシーポリシーをご確認ください。</p>
{ad_note}      <p>広告・アフィリエイトの詳細な方針は<a href="{p}advertising.html">広告掲載について</a>に記載しています。</p>

      <h2>著作権について</h2>
      <p>当サイトに掲載されている文章・画像等の著作権は、当サイトまたはそれぞれの権利者に帰属します。引用の範囲を超えた無断転載を禁止します。掲載内容に問題がある場合はお問い合わせよりご連絡ください。速やかに対応いたします。</p>

      <h2>免責事項</h2>
      <p>当サイトの掲載内容については、<a href="{p}disclaimer.html">免責事項</a>のページをご確認ください。</p>

      <h2>プライバシーポリシーの変更</h2>
      <p>当サイトは、法令の変更等に応じて本ポリシーの内容を予告なく変更することがあります。変更後のプライバシーポリシーは、当ページに掲載した時点から効力を生じるものとします。</p>

      <p class="updated">最終更新：{today}</p>'''

    disclaimer = f'''      <h2>掲載情報の正確性について</h2>
      <p>当サイトのコンテンツや情報は、可能な限り正確な情報を掲載するよう努めていますが、誤情報が含まれたり、情報が古くなっている場合があります。当サイトに掲載された内容によって生じた損害等について、一切の責任を負いかねますので、あらかじめご了承ください。</p>

      <h2>商品の価格・仕様について</h2>
      <p>記事内に掲載している価格・スペック・在庫状況は、執筆または更新時点のものです。これらは予告なく変更される場合がありますので、購入前に必ず販売ページにて最新の情報をご確認ください。</p>

      <h2>記事の作り方と、その限界について</h2>
      <p>当サイトの記事は、メーカーが公表している仕様と、販売ページ等で公開されている利用者の声を突き合わせて整理・分析したものです。実機を用いた検証を行っていない記事について、当サイトが実際に使用したかのように記述することはありません。使用環境・体格・好みによって感じ方は異なり、効果や満足度を保証するものではありません。</p>
      <p>参照している利用者の声は、販売ページに掲載されている一般利用者の意見であり、その正確性を当サイトが保証するものではありません。当サイトが記事内で示す評価は、公開情報にもとづく当サイト独自の見解であり、メーカー・販売店・Amazon等による評価ではありません。</p>

      <h2>美容・健康に関する情報について</h2>
      <p>当サイトの美容・ヘルスケア関連の記事は、商品の特徴やメーカーの公表内容、公開されている利用者の評価を紹介するものであり、疾病の診断・治療・予防を目的としたものではありません。医薬品医療機器等法上の効能効果を保証するものでもありません。</p>
      <p>体質・肌質・持病等によって適否は異なります。健康状態に不安のある方、治療中の方は、購入・使用の前に医師・薬剤師等の専門家にご相談ください。</p>

      <h2>リンク先のコンテンツについて</h2>
      <p>当サイトからリンクやバナーによって他のサイトに移動した場合、移動先サイトで提供される情報・サービス等について一切の責任を負いません。</p>

      <h2>アフィリエイトプログラムについて</h2>
      <p>Amazonのアソシエイトとして、{e(NAME)}は適格販売により収入を得ています。当サイトは、Amazonアソシエイト・プログラムをはじめとする各種アフィリエイトプログラムに参加しており、商品を紹介することで紹介料を得ています。ただし、紹介料の有無が記事の評価内容に影響を与えることはありません。</p>
      <p>当サイトはAmazonアソシエイト・プログラムの参加者であり、Amazonの公式サイトではありません。Amazon.com, Inc. およびその関連会社が当サイトを運営・監修・推薦しているものではなく、記事の内容についてAmazonは一切の責任を負いません。楽天市場・Yahoo!ショッピングについても同様です。</p>

      <p class="updated">最終更新：{today}</p>'''

    about = f'''      <p>{e(NAME)} は、「{e(TAGLINE)}」をコンセプトに、暮らしと作業を快適にするアイテムを紹介するメディアです。何を基準に記事を作っているかは<a href="{p}editorial-policy.html">記事作成方針</a>のページにまとめています。</p>

      <h2>運営者について</h2>
      <ul>
        <li>サイト名：{e(NAME)}</li>
        <li>運営者：{e(SITE["author"])}</li>
        <li>開設：{e(SITE["founded"])}年</li>
        <li>扱うジャンル：PC・スマホ周辺機器、生活家電、デスク環境の家具、日用品など</li>
        <li>連絡先：<a href="mailto:{e(SITE["email"])}">{e(SITE["email"])}</a>（記事の誤り・仕様の指摘も歓迎します）</li>
      </ul>

      <h2>このサイトの目的</h2>
      <p>買ってから「思っていたものと違った」と気づく状況を減らすことを目的にしています。そのために、良い点だけでなく、合わない使い方・合わない環境まで同じ分量で書きます。すべての人に勧められる商品はないという前提に立ち、「誰に向くか」と「誰には向かないか」を並べて示します。</p>

      <h2>商品の選び方</h2>
      <p>記事にする商品は、運営者が実際に購入した履歴のある商品を優先して選んでいます。ただし、購入履歴のある商品だけを扱っているわけではなく、購入履歴のない商品も取り上げます。購入履歴の有無にかかわらず、仕様はメーカー公式情報で確認し、利用者の声と当サイトの見解を分けて書きます。</p>
      <p>良い評価だけでなく不満点も調べ、向いている人と向いていない人の両方を明記します。確認できていない数値や割合は載せず、広告収益や紹介料の有無・料率によって評価内容や掲載可否を変えることはありません。</p>

      <h2>商品情報の調べ方</h2>
      <p>記事に書く仕様は、メーカーが公表している情報を一次情報として扱い、可能な範囲で複数の情報を照合します。参照する順序は次のとおりです。</p>
      <ol>
        <li>メーカー公式サイト・製品ページ</li>
        <li>メーカー公式のマニュアル・仕様表</li>
        <li>正規販売店の商品情報</li>
        <li>Amazon・楽天市場・Yahoo!ショッピング等の販売ページ</li>
      </ol>
      <p>公式の情報が確認できない項目は、推測で埋めずに省くか、確認できていないことを記事内に明記します。型番・世代・容量が特定できない商品については、仕様表や評価点を掲載しません。</p>

      <h2>口コミの扱い</h2>
      <p>利用者の声は<strong>参考情報</strong>として扱い、メーカー公表の仕様や当サイトの分析とは区別して書きます。当サイトが実機で検証していない商品について、使用体験として記述することはありません。存在しない口コミを作ることはせず、確認できていない件数や割合を数字で書くこともしません。</p>

      <h2>記事の更新について</h2>
      <p>公開後の記事は定期的に見回り、販売リンクの生存と情報の鮮度を確認しています。販売が終了した商品は該当リンクを外し、すべての販売先が終了した記事は公開を停止します。仕様変更・後継機の登場を確認した場合は、記事を修正または追記します。</p>

      <h2>広告・アフィリエイトについて</h2>
      <p>Amazonのアソシエイトとして、{e(NAME)}は適格販売により収入を得ています。当サイトはAmazonアソシエイト・プログラム等の参加者であり、Amazonの公式サイトではありません。広告収益の有無によって評価内容や掲載可否を変えることはありません。詳細は<a href="{p}advertising.html">広告掲載について</a>をご覧ください。</p>

      <h2>関連ページ</h2>
      <ul>
        <li><a href="{p}editorial-policy.html">記事作成方針</a></li>
        <li><a href="{p}advertising.html">広告掲載について</a></li>
        <li><a href="{p}privacy.html">プライバシーポリシー</a></li>
        <li><a href="{p}disclaimer.html">免責事項</a></li>
      </ul>

      <p class="updated">最終更新：{today}</p>'''

    policy_items = ""
    for num, head, text in POLICY:
        policy_items += ('        <div class="policy-item">\n'
                          f'          <span class="policy-num">{num}</span>\n'
                          '          <div class="policy-body">\n'
                          f'            <h3>{e(head)}</h3>\n'
                          f'            <p>{e(text)}</p>\n'
                          '          </div>\n'
                          '        </div>\n')

    editorial_policy = f'''      <h2>このサイトの読み方</h2>
      <p>利用者の声と製品仕様を突き合わせ、良い点だけでなく「合わない場面」まで整理しています。</p>
      <div class="policy">
{policy_items}      </div>

      <h2>サイトの方針</h2>
      <p>{e(NAME)} は、「{e(TAGLINE)}」をコンセプトに、暮らしと作業を快適にするアイテムを紹介するメディアです。ガジェットやPC周辺機器から、デスク環境を整える家具、毎日使う生活家電・日用品まで、ジャンルを限定せずに扱っています。</p>
      <p>読んだ人が「買って後悔した」を減らせることを目的にしているため、良い点だけでなく、気になった点や向いていない人についても必ず記載しています。</p>

      <h2>記事の作り方</h2>
      <dl>
        <dt>仕様を確認する</dt>
        <dd>メーカー公表の仕様を確認し、数値や機能の有無を裏取りしたうえで記載します。</dd>
        <dt>使われ方を調べる</dt>
        <dd>実際の使用場面や、どんな環境で満足・不満につながりやすいかを調べ、繰り返し挙がる内容を整理します。</dd>
        <dt>デメリットを必ず書く</dt>
        <dd>不満点は省かずに記載し、可能な限り対処法もあわせて提示します。</dd>
        <dt>比較する</dt>
        <dd>同価格帯の代替候補と並べ、どんな人にどちらが向くかを明示します。</dd>
        <dt>更新する</dt>
        <dd>後継製品の発売や仕様変更があった場合は、記事を更新または追記します。</dd>
      </dl>

      <p>掲載している内容は購入判断の参考としてご利用いただき、最終的な仕様・価格は必ず販売ページでご確認ください。</p>

      <h2>情報源と、その優先順位</h2>
      <p>数値や機能の有無は、次の順序で確認します。上位で確認できたものを優先し、下位の情報が上位と食い違う場合は上位を採ります。</p>
      <ol>
        <li>メーカー公式サイト・製品ページ</li>
        <li>メーカー公式のマニュアル・仕様表</li>
        <li>正規販売店の商品情報</li>
        <li>Amazon・楽天市場・Yahoo!ショッピング等の販売ページ</li>
        <li>その他の信頼できる公開情報</li>
      </ol>
      <p>記事の中では、<strong>「メーカー公表の仕様」「利用者の声から読み取れること」「当サイトの分析」</strong>の3つを、読者が読み分けられる書き方で分けています。分析や見通しを事実として断定することはしません。</p>
      <p>メーカー公式サイトが存在しない商品や、公式ページから型番を特定できない商品もあります。その場合は仕様表や評価点を無理に埋めず、確認できた範囲だけで記事を構成します。</p>

      <h2>記事で行わないこと</h2>
      <ul>
        <li>確認できない情報を、推測で補って書かない</li>
        <li>公式仕様と利用者の声を混ぜて書かない</li>
        <li>当サイトの分析を、事実として断定しない</li>
        <li>実際に使用していない商品を、使用したかのように書かない（「実機レビュー」「使ってみた」といった表現は用いず、「メーカー仕様と口コミから分析」と表記します）</li>
        <li>存在しない口コミを作らない</li>
        <li>確認していない数値・件数・割合を書かない</li>
        <li>型番・世代・容量が特定できないまま、仕様を断定しない</li>
        <li>割引率や在庫の煽り、閲覧者数の演出など、判断を急がせる表示をしない</li>
      </ul>
      <p>公開後も、販売リンクの生存と情報の鮮度を定期的に確認し、仕様変更や後継機の登場を確認した場合は記事を修正・追記します。すべての販売先が終了した記事は公開を停止します。</p>

      <h2>評価の基準</h2>
      <dl>
        <dt>複数の情報源を突き合わせる</dt>
        <dd>ひとつの情報だけを根拠にしません。良い評価と悪い評価の両面を突き合わせ、メーカー公表の仕様と整合するかを確認します。</dd>
        <dt>スコアの内訳を示す</dt>
        <dd>総合評価だけでなく、どの観点で加点・減点したのかを記事内に明示します。</dd>
        <dt>向かない人を必ず書く</dt>
        <dd>すべての人に勧められる商品はありません。期待や設置環境が合わない場合は、その条件をはっきり書きます。</dd>
        <dt>代替候補と比較する</dt>
        <dd>同価格帯の他の選択肢と並べ、どんな人にどちらが向くかを示します。</dd>
        <dt>金銭的な関係を評価に持ち込まない</dt>
        <dd>アフィリエイト報酬の有無や料率は、掲載可否や評価内容に影響させません。</dd>
        <dt>公開後も更新する</dt>
        <dd>仕様変更・後継機の登場・価格傾向の変化があれば、記事を追記・修正します。</dd>
      </dl>

      <h2>なぜこのサイトを作ったか</h2>
      <p>ネット上の商品紹介は、良い点だけを並べたものか、逆に欠点をあげつらうだけのものに偏りがちです。どちらも、実際に買うかどうかを決めるときには役に立ちません。</p>
      <p>{e(NAME)} は、<strong>「この環境の自分なら効くか」を読者が自分で判断できる材料</strong>をそろえることを目的にしています。だからこそ、良い点は生活の場面まで踏み込んで具体的に書き、注意点は「誰に・どんな環境で当てはまるか」を絞って書きます。</p>

      <h2>関連ページ</h2>
      <ul>
        <li><a href="{p}about.html">運営者情報</a></li>
        <li><a href="{p}advertising.html">広告掲載について</a></li>
      </ul>

      <p class="updated">最終更新：{today}</p>'''

    ad_kind = ""
    if ads_on():
        ad_kind = ('        <dt>ディスプレイ広告（Google AdSense）</dt>\n'
                   '        <dd>Google が配信する広告枠です。何が表示されるかは Google 側が決めるため、'
                   '当サイトが表示内容を選ぶことはできません。記事の内容とは無関係で、'
                   '購入ボタンの近くには置きません。広告枠には「'
                   + e(str(ADS.get("label") or "スポンサーリンク")) +
                   '」と表示します。</dd>\n')
    asp_kind = ""
    if [x for x in (PROMOS.get("items") or []) if (x.get("html") or "").strip()]:
        asp_kind = ('        <dt>ASP経由の広告リンク</dt>\n'
                    '        <dd>アフィリエイト・サービス・プロバイダから提供された広告です。'
                    '枠の上に「' + e(str(PROMOS.get("label") or "PR")) + '」と表示します。</dd>\n')

    contact_href = f"{p}contact.html" if FEAT.get("contact_form") else f'mailto:{e(SITE["email"])}'

    advertising = f'''      <h2>当サイトの収益について</h2>
      <p>Amazonのアソシエイトとして、{e(NAME)}は適格販売により収入を得ています。当サイトは、記事内の商品リンクを経由した購入や、ページ内の広告表示によって運営費を得ています。どこが広告なのかを読者が判別できるよう、下記のとおり種類を分けて開示しています。</p>

      <h2>掲載している広告の種類</h2>
      <dl>
        <dt>Amazonアソシエイト</dt>
        <dd>Amazon.co.jpを宣伝しリンクすることによってサイトが紹介料を獲得できる手段を提供することを目的に設定されたアフィリエイトプログラムです。記事内の「Amazonで見る」ボタンおよび商品リンクが該当します。</dd>
        <dt>その他のアフィリエイト</dt>
        <dd>楽天市場へのリンクは楽天アフィリエイト、Yahoo!ショッピングへのリンクはバリューコマースを経由しています。記事内の各ショップのボタンが該当します。</dd>
{ad_kind}{asp_kind}      </dl>
      <p>アフィリエイトリンクを含む記事には、本文の冒頭に広告を含む旨を表示しています。リンクには広告リンクであることを示す属性（rel="sponsored nofollow"）を付与し、検索エンジンに対しても広告リンクであることを示しています。</p>

      <h2>広告と、記事の内容の関係</h2>
      <p>広告収益の有無や紹介料率の高さによって、商品の評価内容や掲載可否を変えることはありません。紹介料が高い商品を優先して取り上げることも、低い商品の欠点を強調することもしません。評価は公開されている仕様と利用者の声にもとづいて行い、その考え方は<a href="{p}editorial-policy.html">記事作成方針</a>に記載しています。</p>
      <p>当サイトはAmazonアソシエイト・プログラムの参加者であり、Amazonの公式サイトではありません。Amazon.com, Inc. およびその関連会社が当サイトを運営・監修・推薦しているものではありません。</p>

      <h2>商品提供・スポンサー記事について</h2>
      <p>現時点で、メーカー・販売店から商品の提供を受けて執筆した記事、および対価を受け取って掲載したスポンサー記事はありません。掲載しているすべての記事は、公開情報にもとづいて当サイトが独自に作成したものです。</p>
      <p>今後、商品提供やスポンサーによる記事を掲載する場合は、<strong>該当記事にその旨を明記し、通常の記事と区別できるように表示します</strong>。</p>

      <h2>メーカー・販売店の方へ</h2>
      <p>掲載・レビューのご依頼は<a href="{contact_href}">お問い合わせ</a>から受け付けています。ご依頼をいただいた場合も、記事の内容は当サイトが独立して判断します。良い点だけを掲載するご依頼、内容の事前確認や修正指示を条件とするご依頼はお受けできません。提供を受けて執筆する場合は、その旨を記事内に明記します。</p>

      <p class="updated">最終更新：{today}</p>'''

    for fname, title, desc, content in [
        ("privacy.html", "プライバシーポリシー",
         f"{NAME}のプライバシーポリシー。アクセス解析・広告配信・個人情報の取り扱いについて記載しています。", privacy),
        ("disclaimer.html", "免責事項",
         f"{NAME}の免責事項。掲載情報の正確性、商品情報、リンク先の内容についての責任範囲を記載しています。", disclaimer),
        ("about.html", "運営者情報",
         f"{NAME}の運営者情報です。運営者・連絡先のほか、どんな考えでこのサイトを作り、商品情報をどう調べているかを記載しています。", about),
        ("editorial-policy.html", "記事作成方針",
         f"{NAME}の記事作成方針です。利用者の声と公式仕様をどう突き合わせ、どんな基準で評価し、何を書かないと決めているかをまとめています。", editorial_policy),
        ("advertising.html", "広告掲載について",
         f"{NAME}の広告・アフィリエイトプログラムについて、およびレビュー・掲載のご依頼について記載しています。", advertising),
    ]:
        body = v2_page_head(title,
                            crumbs=[("ホーム", f"{p}index.html"), (title, None)])
        # 運営者情報・記事作成方針・プライバシーポリシーは、箇条書きを
        # ページの中央に置く（行の字は左で揃えたまま、まとまりを中央へ）。
        wcls = ("static-wrap is-list-center"
                if fname in ("about.html", "editorial-policy.html", "privacy.html")
                else "static-wrap")
        body += (f'  <div class="container">\n    <div class="{wcls}">\n'
                 f'{content}\n    </div>\n  </div>\n')
        cur = "POLICY" if fname == "editorial-policy.html" else ""
        out.append((fname, page(f"{title} - {NAME}", desc, cur, p,
                                f"{BASE_URL}/{fname}", body,
                                crumbs=[("ホーム", f"{p}index.html"), (title, None)])))

    # メンテナンス画面（features.maintenance が true のときだけ表示される）
    mnote = SITE.get("maintenance_message") or "ただいまサイトの準備・調整を行っています。"
    bodym = v2_page_head("ただいま準備中です", lead=mnote)
    bodym += f'''  <div class="container">
    <div class="static-wrap" style="text-align:center;margin:0 auto;">
      <p>もうしばらくお待ちください。準備が整いしだい公開します。</p>
      <p class="updated">お急ぎのご用件は <a href="mailto:{e(SITE["email"])}">{e(SITE["email"])}</a> までお願いします。</p>
    </div>
  </div>
'''
    out.append(("maintenance.html",
                page(f"準備中 - {NAME}", "ただいま準備中です。", "", p,
                     f"{BASE_URL}/maintenance.html", bodym,
                     extra_head='<meta name="robots" content="noindex,nofollow">\n')))

    # 404
    # 記事のないカテゴリーは出さない。行き止まりから空の一覧へ送っても仕方がない
    nf_cats = "".join(
        f'<a class="nf-cat" href="{p}category-{c["key"]}.html">'
        f'<span class="l">{e(c["label"])}</span><span class="n">{n}</span></a>'
        for c, n in ((c, len([a for a in PUBLISHED if a["category"] == c["key"]]))
                     for c in CATS) if n)
    body404 = f'''  <div class="notfound">
    <div class="container">
      <p class="nf-code en-label">404 / NOT FOUND</p>
      <h1>ページが見つかりませんでした</h1>
      <p class="nf-lead">お探しのページは移動または削除された可能性があります。<br>
        キーワードで探すか、下のカテゴリーからお進みください。</p>
      <form class="search-field is-center" role="search" action="{p}search.html">
        <span class="ic" aria-hidden="true">{IC_SEARCH_V2}</span>
        <input type="search" name="q" placeholder="キーワードを入力" aria-label="サイト内検索">
        <button type="submit">検索</button>
      </form>
      <p class="nf-back"><a class="btn-line" href="{p}index.html">トップページへ戻る</a></p>
    </div>
  </div>
'''
    body404 += v2_section(v2_sec_head("CATEGORY", "カテゴリーから探す")
                          + f'      <div class="nf-cats">{nf_cats}</div>\n',
                          style="padding:56px 0 0")
    body404 += v2_section(v2_sec_head("NEW", "新着記事")
                          + '      <div class="card-grid">'
                          + "".join(v2_card(a, p) for a in
                                   [a for a in PUBLISHED if not is_feature_article(a)][:6])
                          + "</div>\n"
                          + v2_sec_more(f"{p}new.html"),
                          style="padding:56px 0 88px")
    out.append(("404.html", page(f"ページが見つかりません - {NAME}",
                                 "お探しのページは見つかりませんでした。キーワード検索やカテゴリーから、目的の記事をお探しください。", "", p,
                                 f"{BASE_URL}/404.html", body404, noindex=True)))

    # お問い合わせフォーム（features.contact_form が true のときだけ生成）
    if FEAT.get("contact_form"):
        endpoint = FEAT.get("contact_form_endpoint", "").strip()
        body = v2_page_head("お問い合わせ",
                            crumbs=[("ホーム", f"{p}index.html"), ("お問い合わせ", None)],
                            lead="記事内容の誤りのご指摘、掲載・レビューのご依頼、その他のご連絡はこちらからお願いします。"
                                 "内容を確認のうえ、通常3営業日以内にご返信します。")
        body += f'''  <div class="container">
    <div class="contact-wrap">
      <form class="v2-form contact-form" id="contactForm"
            data-endpoint="{e(endpoint)}" data-mailto="{e(SITE["email"])}"
            action="{e(endpoint) or "mailto:" + e(SITE["email"])}" method="POST" novalidate>

        <div class="field">
          <label for="cf-topic">ご用件</label>
          <select id="cf-topic" name="topic">
            <option>記事内容についてのご指摘・ご質問</option>
            <option>掲載・レビューのご依頼</option>
            <option>取材・執筆のご依頼</option>
            <option>広告・提携について</option>
            <option>その他</option>
          </select>
        </div>

        <div class="field">
          <label for="cf-name">お名前 <span class="req">必須</span></label>
          <input type="text" id="cf-name" name="name" autocomplete="name"
                 required maxlength="80" placeholder="山田 太郎">
          <p class="field-error" id="cf-name-err" hidden></p>
        </div>

        <div class="field">
          <label for="cf-email">メールアドレス <span class="req">必須</span></label>
          <input type="email" id="cf-email" name="email" autocomplete="email"
                 required maxlength="120" placeholder="you@example.com">
          <p class="hint">ご返信先です。お間違いのないようご確認ください。</p>
          <p class="field-error" id="cf-email-err" hidden></p>
        </div>

        <div class="field">
          <label for="cf-url">該当ページのURL</label>
          <input type="url" id="cf-url" name="page_url" maxlength="300"
                 placeholder="https://{e(SITE["domain"])}/articles/…">
          <p class="hint">記事へのご指摘の場合にご記入ください。</p>
        </div>

        <div class="field">
          <label for="cf-body">お問い合わせ内容 <span class="req">必須</span></label>
          <textarea id="cf-body" name="message" rows="9" required maxlength="2000"
                    placeholder="お問い合わせの内容をご記入ください。"></textarea>
          <p class="hint is-count"><span id="cf-count">0</span> / 2000 文字</p>
          <p class="field-error" id="cf-body-err" hidden></p>
        </div>

        <!-- 迷惑送信よけ。人には見えない欄で、埋まっていたら送らない -->
        <div class="cf-trap" aria-hidden="true">
          <label for="cf-company">会社名（入力しないでください）</label>
          <input type="text" id="cf-company" name="_gotcha" tabindex="-1" autocomplete="off">
        </div>

        <p class="form-note">送信をもって<a href="{p}privacy.html">プライバシーポリシー</a>に同意いただいたものとみなします。
        いただいた個人情報は、ご返信の目的以外には利用しません。</p>

        <button type="submit" class="btn-solid" id="cfSubmit">送信する</button>
        <p class="form-status" id="cfStatus" role="status" aria-live="polite" hidden></p>
      </form>

      <aside class="contact-side">
        <div class="side-tile">
          <p class="side-heading">広告の掲載について</p>
          <p>メーカー・販売店の方からの掲載・レビューのご依頼を歓迎します。
          受け付けている内容や当サイトの方針は、下記のページにまとめています。</p>
          <p class="tile-cta"><a class="btn-line" href="{p}advertising.html">広告掲載について見る</a></p>
        </div>
        <div class="side-tile">
          <p class="side-heading">お答えできないこと</p>
          <ul class="tile-list">
            <li>個別の商品購入・返品に関するお問い合わせ（Amazonカスタマーサービスへご連絡ください）</li>
            <li>製品の故障・修理に関するご相談（メーカーの窓口をご利用ください）</li>
            <li>掲載を確約するご依頼</li>
          </ul>
        </div>
      </aside>
    </div>
  </div>
'''
        out.append(("contact.html", page(f"お問い合わせ - {NAME}",
                                         f"{NAME}へのお問い合わせフォームです。記事内容のご指摘、掲載のご依頼などを受け付けています。", "", p,
                                         f"{BASE_URL}/contact.html", body,
                                         extra_js=f'<script src="{p}assets/contact.js?v={ASSET_V}" defer></script>\n',
                                         crumbs=[("ホーム", f"{p}index.html"),
                                                 ("お問い合わせ", None)])))
    return out

# ============================================================ 出力

# サイト内リンクの href から .html を落とすための目印。
# 外部URL（http/https）・mailto・プロトコル相対・アンカーだけのものは触らない。
INTERNAL_HTML_HREF = re.compile(
    r'href="(?!https?:|mailto:|tel:|//|#)([^"]*?)\.html((?:#|\?)[^"]*)?"')


def clean_links(html):
    """サイト内リンクを拡張子なしの正規URLに揃える。

       worker.js は /foo.html を /foo へ恒久301で寄せている（canonical と
       sitemap を拡張子なしの1本に統一するため）。ところが生成HTMLのリンクは
       .html 付きのままだったので、Googlebot はサイト内を辿るたびに必ず301を
       踏み、Search Console の「ページにリダイレクトがあります」が
       いつまでも消えなかった（2026-09-17に修正リクエストが未解決で返った）。
       リンク自体を最初から正規URLで出して、301を踏ませない。

       出力するファイル名は .html のまま。変えるのはリンクの書き方だけ。"""
    if not SITE.get("hosting", {}).get("clean_urls", True):
        return html

    def sub(m):
        base, tail = m.group(1), m.group(2) or ""
        if base.endswith("index") and (base == "index" or base.endswith("/index")):
            base = base[: -len("index")] or "./"
        return f'href="{base}{tail}"'

    return INTERNAL_HTML_HREF.sub(sub, html)


def write(path, content):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    if path.endswith(".html"):
        content = clean_links(content)
        content = externalize_promos(content)
    io.open(path, "w", encoding="utf-8").write(content)


# ASPのバナー候補は、ページには参照キーだけを残し、中身は promos.json に
# まとめて置く（2026-09-29）。候補を <template> で全ページに埋め込んで
# いたため、記事1本のHTMLにバナー候補144個・A8のリンク261本が入り、
# 327KBあった。画面に出るのは数枚でも、ソースを読むクローラには
# 「アフィリエイトリンクの塊」に見える（AdSense が「有用性の低い
# コンテンツ」で2度落ちた）。assets/main.js が promos.json を読んで
# 中身を戻してから、今までどおり選んで差し込む。
# /assets/* は1年キャッシュなので、置き場所はサイト直下（search.json と同じ）。
PROMO_POOL = {}
PROMO_POOL_FILE = "promos.json"
_PROMO_TPL_RE = re.compile(
    r'<template class="promo-item"((?: data-for="[^"]*")?)>(.*?)</template>', re.S)
_PROMO_POOL_RE = re.compile(
    r'(<script type="application/json" class="home-feat-ad-pool" '
    r'data-for="[^"]*">)(.*?)(</script>)', re.S)


def _promo_ref(html_):
    k = hashlib.sha1(html_.encode("utf-8")).hexdigest()[:12]
    PROMO_POOL[k] = html_
    return k


def externalize_promos(content):
    content = _PROMO_TPL_RE.sub(
        lambda m: (f'<template class="promo-item"{m.group(1)} '
                   f'data-ref="{_promo_ref(m.group(2))}"></template>'),
        content)

    def pool(m):
        items = json.loads(m.group(2).replace("<\\/", "</"))
        refs = ["@" + _promo_ref(h) for h in items]
        return m.group(1) + json.dumps(refs) + m.group(3)
    return _PROMO_POOL_RE.sub(pool, content)

LD_RE = re.compile(
    r'<script type="application/ld\+json">(.*?)</script>', re.S)

def _ld_nodes(v):
    """入れ子も含めて、@type を持つ辞書を全部たどる。"""
    if isinstance(v, dict):
        if v.get("@type"):
            yield v
        for x in v.values():
            yield from _ld_nodes(x)
    elif isinstance(v, list):
        for x in v:
            yield from _ld_nodes(x)

def validate_articles():
    """中身の無い見出しや、書きかけの記述が残っていないか調べる。
       見出しだけ立てて本文が空のまま公開すると、目次には出るのに
       開いても何も無い節ができる。実際に本文へ「{}」が出ていた。"""
    ng = []
    for a in PUBLISHED:
        for i, sec in enumerate(a.get("sections") or []):
            body = [p for p in (sec.get("paras") or [])
                    if isinstance(p, str) and p.strip()]
            junk = [p for p in (sec.get("paras") or []) if not isinstance(p, str)]
            head = (sec.get("heading") or "").strip()
            if junk:
                ng.append(f'{a["slug"]}: sections[{i}]「{head}」の paras に'
                          f"文字列でない値が入っています（{junk!r}）")
            elif not body and not sec.get("aside") and not sec.get("point"):
                ng.append(f'{a["slug"]}: sections[{i}]「{head or "(見出しなし)"}」'
                          "の本文が空です")
            if not head and body:
                ng.append(f'{a["slug"]}: sections[{i}] に見出しがありません')
    return ng


def feature_expected_count(a):
    """特集タイトルに書いた選定数を取り出す。

    「3選」「5点」のような明示が無い選び方特集は、feature_covers の
    件数を期待値にする。タイトルと本文の画像付き商品リンク数を別々に
    管理すると今回のような見た目の欠落を見逃すため、公開前に必ず照合
    する。
    """
    for value in (a.get("title"), a.get("list_title")):
        m = re.search(r"(?<!\d)(\d+)\s*(?:選|点|本|商品)",
                      str(value or ""))
        if m:
            return int(m.group(1))
    return len(a.get("feature_covers") or [])


def validate_feature_cards(paths):
    """特集の選定数と、本文内の商品画像リンク数を照合する。

    商品カードがFAQやまとめ欄へ流れても、HTML全体のカード数だけを数える
    と不備を見逃す。そこで、特集の個別説明見出し（sections）内に、各
    feature_covers が1件ずつ、実物画像を持つカードとして置かれているかを
    検査する。失敗した記事はビルドを止め、公開物へ進ませない。
    """
    ng = []
    path_set = set(paths)
    section_re = re.compile(r"<h2[^>]*>(.*?)</h2>", re.S | re.I)
    card_re = re.compile(
        r'<div class="prod-card"[^>]*data-product-slug="([^"]+)"', re.S | re.I)
    for a in PUBLISHED:
        if a.get("category") != "feature":
            continue
        slug = str(a.get("slug") or "")
        path = f"articles/{slug}.html"
        covers = list(a.get("feature_covers") or [])
        expected = feature_expected_count(a)
        if len(covers) != expected:
            ng.append(f"{slug}: タイトルの選定数 {expected} 件に対して "
                      f"feature_covers が {len(covers)} 件です")
        if len(set(covers)) != len(covers):
            ng.append(f"{slug}: feature_covers に重複した商品があります")
        if path not in path_set or not os.path.exists(path):
            ng.append(f"{slug}: 特集HTMLが生成されていません")
            continue
        html = io.open(path, encoding="utf-8").read()
        headings = {str(sec.get("heading") or "").strip()
                    for sec in (a.get("sections") or [])}
        section_chunks = []
        for chunk in re.split(r"(?=<h2[\s>])", html):
            hs = section_re.search(chunk)
            heading = re.sub(r"<[^>]+>", "", hs.group(1)).strip() if hs else ""
            if heading and heading in headings:
                section_chunks.append(chunk)
        section_cards = []
        invalid_cards = 0
        for chunk in section_chunks:
            matches = list(card_re.finditer(chunk))
            for i, match in enumerate(matches):
                end = matches[i + 1].start() if i + 1 < len(matches) else len(chunk)
                body = chunk[match.start():end]
                if re.search(r'<a class="prod-thumb\b[^>]*>.*?<img\b',
                             body, flags=re.S | re.I):
                    section_cards.append(match.group(1))
                else:
                    invalid_cards += 1
        if invalid_cards:
            ng.append(f"{slug}: 実物画像リンクでない商品カードが "
                      f"{invalid_cards} 件あります")
        if len(section_cards) != expected:
            ng.append(f"{slug}: 本文の個別説明内に実物画像リンクが "
                      f"{len(section_cards)} 件しかありません（期待値 {expected} 件）")
        for cover in covers:
            count = section_cards.count(cover)
            if count != 1:
                ng.append(f"{slug}: 商品 {cover} の本文内画像リンクが "
                          f"{count} 件です（期待値 1 件）")
    return ng


def validate_ld(paths):
    """書き出した HTML の JSON-LD を読み直して、Google が弾く形を探す。"""
    ng = []
    for path in paths:
        if not path.endswith(".html") or not os.path.exists(path):
            continue
        html = io.open(path, encoding="utf-8").read()
        for raw in LD_RE.findall(html):
            try:
                data = json.loads(raw)
            except ValueError as ex:
                ng.append(f"{path}: JSON-LD が壊れています（{ex}）")
                continue
            for node in _ld_nodes(data):
                # 楽天・Yahoo!等の口コミ評価を当サイト自身の集計評価として
                # 出さない。独自評価は Review 1件としてだけ出す。
                if "aggregateRating" in node:
                    ng.append(f"{path}: aggregateRating は使わないでください")
                # 古い価格・在庫を構造化データに残さないため offers は出さない。
                if "offers" in node:
                    ng.append(f"{path}: offers（価格・在庫）は構造化データに入れないでください")
                t = node.get("@type")
                types = t if isinstance(t, list) else [t]
                if "Article" in types:
                    if str(node.get("dateModified") or "") < str(node.get("datePublished") or ""):
                        ng.append(f"{path}: Article の dateModified が datePublished より前です")
                if "FAQPage" in types:
                    questions = [x.get("name") for x in node.get("mainEntity") or []
                                 if isinstance(x, dict)]
                    if len(questions) != len(set(questions)):
                        ng.append(f"{path}: FAQPage の質問が重複しています")
                if "Product" not in types:
                    continue
                if not node.get("review"):
                    ng.append(
                        f"{path}: Product「{node.get('name', '(名前なし)')}」に "
                        "review がありません")
        # スニペット制限が意図せず入っていないかも読み直す。
        for bad in ("nosnippet", "noarchive"):
            if bad in html:
                ng.append(f"{path}: {bad} が入っています")
        for value in re.findall(r"max-snippet:(-?\d+)", html):
            if int(value) != -1:
                ng.append(f"{path}: max-snippet:{value} でスニペットが制限されています")
    return ng


def _strip_block_comments(text):
    """文字列リテラルの外にある /* */ コメントだけを取り除く。"""
    out, i, n, quote = [], 0, len(text), ""
    while i < n:
        c = text[i]
        if quote:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1]); i += 2; continue
            if c == quote:
                quote = ""
            i += 1; continue
        if c in ("'", '"'):
            quote = c; out.append(c); i += 1; continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")
            continue
        out.append(c); i += 1
    return "".join(out)


def minify_css(text):
    """見た目を変えない範囲でCSSを圧縮する（2026-12-12 軽量化）。
    文字列の中身、calc() 内の +/- 前後の空白、子孫セレクタの
    空白（例 .card > :not(...)）は壊さない。"""
    import re as _re
    text = _strip_block_comments(text)
    parts = _re.split(r'("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')', text)
    for k in range(0, len(parts), 2):
        t = _re.sub(r"\s+", " ", parts[k])
        t = _re.sub(r"\s*([{};,>])\s*", r"\1", t)
        t = _re.sub(r":\s+", ":", t)
        t = t.replace(";}", "}")
        parts[k] = t
    return "".join(parts).strip()


def minify_js(text):
    """コメントと行頭・行末の空白だけを取り除く保守的な圧縮。
    行の結合や識別子の短縮はしない（2026-12-12 軽量化）。"""
    text = _strip_block_comments(text)
    lines = [ln.strip() for ln in text.split("\n")]
    return "\n".join(ln for ln in lines if ln) + "\n"


def write_minified_assets():
    """assets の原本から圧縮版 (.min) を生成する。原本は編集用に残す。"""
    for src, dst, fn in (("assets/style-v2.css", "assets/style-v2.min.css", minify_css),
                         ("assets/main.js", "assets/main.min.js", minify_js),
                         ("assets/search.js", "assets/search.min.js", minify_js)):
        try:
            raw = io.open(src, encoding="utf-8").read()
        except FileNotFoundError:
            continue
        io.open(dst, "w", encoding="utf-8").write(fn(raw))


def main():
    write_minified_assets()
    written = []

    # アイキャッチ自動生成（実写真が無い記事のぶんだけ作る）
    auto_dir = "assets/img/auto"
    os.makedirs(auto_dir, exist_ok=True)
    made = 0
    # 一覧に出すのはモールの実物写真だけなので、それが無い記事には
    # ここで作る絵が出る。AIのアイキャッチがあっても関係ない。
    # 題名は「｜」の前を大きく、後ろを補足として小さく入れる。
    # 分野名はサブ区分まで出す（「カメラ」より「見守り・防犯カメラ」の方が
    # 何の記事か伝わる）。特集は束ねているサブ区分の名前を出す。
    for a in PUBLISHED:
        if not shop_thumb(a)[0]:
            cat, sub = a["category"], a.get("sub", "")
            if a.get("feature_of"):
                cat, _, sub = a["feature_of"].partition("/")
            # 季節特集などは thumb_label で分野名を指定できる（2026-12-12）
            label = a.get("thumb_label") or SUB_LABEL.get((cat, sub)) or CAT_LABEL.get(cat, "")
            # 特集・まとめは、束ねているカテゴリーのサムネイル画像
            # （site.json の categories[].image）をぼかして背景に敷く
            # （2026-09-29、ユーザー判断）。束ねる先が無い選び方・セール
            # などは「特集・まとめ」自身の画像を使う。
            # 他のカテゴリーに置いた選び方・比較（kind が guide / roundup）も
            # 同じ扱いにする（2026-10-01、ユーザー指摘。pc に置いた選び方
            # ガイドだけ紺の地のままだった）。
            bg_photo = ""
            if a["category"] == "feature" or kind_of(a) in ("guide", "roundup"):
                # 記事ごとの背景写真指定（thumb_photo）があれば優先する。
                # ファイルが無い場合はカテゴリ画像へ戻す（2026-12-12、季節特集用）。
                cand = str(a.get("thumb_photo") or "").strip()
                bg_photo = cand if cand and os.path.isfile(cand) else (
                    CAT_IMAGE.get(cat) or CAT_IMAGE.get("feature", ""))
            # 特集・選び方は横長サムネイル（B案「写真主役」2026-12-12）
            wide = (a["category"] == "feature"
                    or kind_of(a) in ("guide", "roundup"))
            path = make_visual(a["slug"], a.get("title") or a.get("list_title"),
                               a["category"], label, "MONOBASE", auto_dir,
                               kind_label=KIND_LABEL.get(kind_of(a), ""),
                               bg_photo=bg_photo, wide=wide)
            auto_version(a["slug"], path)
            made += 1
    keep_svg = {a["slug"] + ".svg" for a in PUBLISHED if not shop_thumb(a)[0]}
    for f in os.listdir(auto_dir):
        if f.endswith(".svg") and f not in keep_svg:
            os.remove(os.path.join(auto_dir, f))

    # 記事ページ（下書きは出力しない＆既存ファイルは削除）
    os.makedirs("articles", exist_ok=True)
    keep = set()
    for a in PUBLISHED:
        f = f'articles/{a["slug"]}.html'
        write(f, render_article(a)); written.append(f); keep.add(os.path.basename(f))
    for f in os.listdir("articles"):
        if f.endswith(".html") and f not in keep:
            os.remove("articles/" + f)
            print("  removed (非公開):", f)

    write("index.html", build_index()); written.append("index.html")
    write("new.html", build_new()); written.append("new.html")
    write("categories.html", build_categories()); written.append("categories.html")
    write("ranking.html", build_ranking()); written.append("ranking.html")
    write("compare.html", build_compare()); written.append("compare.html")
    write("favorites.html", build_favorites()); written.append("favorites.html")
    write("audience.html", build_audience()); written.append("audience.html")
    for c in CATS:
        f = f'category-{c["key"]}.html'
        write(f, build_category(c)); written.append(f)
        # サブカテゴリーは記事があるものだけページを作る
        for sc in c.get("sub", []):
            if not any(listed_in(a, c["key"], sc["key"]) for a in PUBLISHED):
                continue
            f = f'category-{c["key"]}-{sc["key"]}.html'
            write(f, build_subcategory(c, sc)); written.append(f)

    # カテゴリーを組み替えたときに、古いカテゴリーページが残らないようにする
    live = {os.path.basename(f) for f in written if f.startswith("category-")}
    import glob as _glob
    for old in _glob.glob("category-*.html"):
        if os.path.basename(old) not in live:
            os.remove(old)
            print(f"   🗑  {old}（古いカテゴリー）")
    if FEAT.get("search"):
        write("search.html", build_search()); written.append("search.html")
    write("sitemap.html", build_sitemap()); written.append("sitemap.html")
    for f, c in static_pages():
        write(f, c); written.append(f)

    # contact_form を切ったときに残骸を消す
    if not FEAT.get("contact_form") and os.path.exists("contact.html"):
        os.remove("contact.html"); print("  removed: contact.html")

    # 検索インデックス
    idx = [{"slug": a["slug"], "title": a.get("list_title") or a["title"],
            "excerpt": a.get("excerpt", ""), "desc": a.get("description", ""),
            "cat": a["category"], "catLabel": CAT_LABEL.get(a["category"], ""),
            "icon": a.get("icon", "📦"),
            "thumb": shop_thumb(a)[0] or auto_svg(a),
            "tags": a.get("tags", []), "date": a["date"],
            "score": a.get("rating", {}).get("score") or 0,
            "st": card_stats_data(a),
            "proof": bool(card_proof(a)),
            "pros": (a.get("pros") or [])[:3],
            "cons": (a.get("cons") or [])[:3],
            "goodFor": [it.get("title", "") for it in
                        ((a.get("good_for") or {}).get("items") or [])][:3],
            "audience": audience_keys(a),
            "url": f'articles/{a["slug"]}'} for a in PUBLISHED]
    write("search.json", json.dumps(idx, ensure_ascii=False, separators=(",", ":")))
    written.append("search.json")

    # sitemap / robots / Cloudflare 用の設定ファイル
    def mod(a):
        return a.get("updated") or a.get("date") or ""

    # 一覧ページの更新日は、そこに載っている記事の最新日にする。
    # ビルドした日を入れると「毎日全ページが更新された」という嘘になり、
    # 生成物も日替わりで変わってしまう。
    newest = max((mod(a) for a in PUBLISHED), default=datetime.date.today().isoformat())

    def cat_mod(key, sub=None):
        ds = [mod(a) for a in PUBLISHED
              if a["category"] == key and (sub is None or a.get("sub") == sub)]
        return max(ds, default=newest)

    urls = [(BASE_URL + "/", "1.0", newest)]
    urls += [(f'{BASE_URL}/new.html', "0.7", newest),
             (f'{BASE_URL}/categories.html', "0.8", newest),
             (f'{BASE_URL}/audience.html', "0.7", newest)]
    # カテゴリーページは、記事が十分に載っているものだけ載せる。
    #
    # サイトマップは「ここを見に来てほしい」という申告なので、
    # 記事1本しかない一覧ページまで並べると、クロールがそちらへ分散する。
    # 実際、記事33本に対してカテゴリーページが37本あり、うち20本は
    # 記事1本以下だった（2026-09-04）。記事が増えれば、この判定で
    # 自動的にサイトマップへ戻る。
    #
    # 載せないだけで、ページは今までどおり作られ、ヘッダーからも辿れる。
    # 検索エンジンが見に来ることも妨げない（noindex にはしない）。
    SITEMAP_MIN_MAIN = 1      # 大分類は1本でも載せる（サイトの骨格のため）
    # 小分類は subcat_indexable() と同じ判定で載せる。ずらすと「noindex なのに sitemap に
    # 載っている」ページが生まれ、Search Console の登録リクエストが
    # 「ライブテスト中に問題が見つかりました」で失敗し続ける（2026-09-21）。

    def n_arts(key, sub=None):
        return sum(1 for a in PUBLISHED
                   if a["category"] == key and (sub is None or a.get("sub") == sub))

    urls += [(f'{BASE_URL}/category-{c["key"]}.html', "0.8", cat_mod(c["key"]))
             for c in CATS if n_arts(c["key"]) >= SITEMAP_MIN_MAIN]
    urls += [(f'{BASE_URL}/category-{c["key"]}-{sc["key"]}.html', "0.6",
              cat_mod(c["key"], sc["key"]))
             for c in CATS for sc in c.get("sub", [])
             if subcat_indexable(c["key"], sc["key"])]
    # noindex の記事は載せない（載せると「noindex なのに sitemap にある」になる）。
    # worker.template.js で旧記事URLからカテゴリ・統合先へ301転送する記事も
    # 転送元をサイトマップへ載せない。転送元を掲載すると、Search Consoleで
    # 「ページにリダイレクトがあります」として扱われ、正規URLの評価を遅らせる。
    sitemap_redirect_slugs = REDIRECT_SLUGS
    urls += [(f'{BASE_URL}/articles/{a["slug"]}.html', "0.9", mod(a))
             for a in PUBLISHED
             if indexable(a) and a.get("slug") not in sitemap_redirect_slugs]
    static = ["about.html", "editorial-policy.html", "advertising.html",
              "privacy.html", "disclaimer.html", "sitemap.html"]
    if FEAT.get("contact_form"):
        static.append("contact.html")
    urls += [(f"{BASE_URL}/{f}", "0.3", newest) for f in static]
    urls = [(public_url(u), pr, d) for u, pr, d in urls]
    sm = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    for u, pr, d in urls:
        sm += f"  <url>\n    <loc>{u}</loc>\n    <lastmod>{d}</lastmod>\n    <priority>{pr}</priority>\n  </url>\n"
    sm += "</urlset>\n"
    write("sitemap.xml", sm); written.append("sitemap.xml")
    # 管理画面は拡張子ありでも無しでも開けるので、両方を止める
    # 管理画面は build.py が生成しないので、資産のURLだけ版を打ち直す。
    # これをしないと、直したCSSがブラウザのキャッシュに阻まれて反映されない。
    apath = os.path.join(ROOT, "admin.html")
    if os.path.exists(apath):
        a = io.open(apath, encoding="utf-8").read()
        a2 = re.sub(r'(\./assets/admin\.(?:css|js))(\?v=[a-f0-9]+)?',
                    lambda m: f"{m.group(1)}?v={ASSET_V}", a)
        if a2 != a:
            io.open(apath, "w", encoding="utf-8").write(a2)
            print("   admin.html の資産URLを更新しました")

    write("robots.txt",
          "User-agent: *\n"
          "Allow: /\n"
          "Disallow: /admin.html\n"
          "Disallow: /admin\n"
          f"\nSitemap: {BASE_URL}/sitemap.xml\n")
    written.append("robots.txt")

    # IndexNow の鍵ファイル。
    # 更新を通知したとき、相手（Bing・Yandex など）がこのファイルを読んで
    # 「本当にこのサイトの持ち主からの通知か」を確かめる。
    # 中身は鍵そのもの1行。公開される値で、秘密ではない。
    inkey = str((SITE.get("indexnow") or {}).get("key") or "").strip()
    if re.fullmatch(r"[A-Za-z0-9\-]{8,128}", inkey or ""):
        write(f"{inkey}.txt", inkey + "\n")
        written.append(f"{inkey}.txt")

    # feed.xml：更新を知らせるフィード。
    # 読者の購読だけでなく、検索エンジンやニュース系のクローラが
    # 新着を見つける手がかりにもなる（sitemap より更新に敏感）。
    def rfc822(iso):
        try:
            y, m, d = str(iso)[:10].split("-")
            wd = datetime.date(int(y), int(m), int(d)).strftime("%a")
            mo = datetime.date(int(y), int(m), int(d)).strftime("%b")
            return f"{wd}, {int(d):02d} {mo} {y} 00:00:00 +0900"
        except (ValueError, TypeError):
            return ""

    items = ""
    for a in PUBLISHED[:20]:
        link = public_url(f'{BASE_URL}/articles/{a["slug"]}.html')
        items += (f"  <item>\n"
                  f"    <title>{e(a.get('list_title') or a['title'])}</title>\n"
                  f"    <link>{e(link)}</link>\n"
                  f"    <guid isPermaLink=\"true\">{e(link)}</guid>\n"
                  f"    <description>{e(a.get('excerpt') or a.get('description',''))}</description>\n"
                  f"    <category>{e(CAT_LABEL.get(a['category'],''))}</category>\n"
                  f"    <pubDate>{rfc822(a.get('updated') or a['date'])}</pubDate>\n"
                  f"  </item>\n")
    write("feed.xml",
          '<?xml version="1.0" encoding="UTF-8"?>\n'
          '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">\n'
          '<channel>\n'
          f"  <title>{e(NAME)}</title>\n"
          f"  <link>{BASE_URL}/</link>\n"
          f"  <description>{e(SITE['description'])}</description>\n"
          "  <language>ja</language>\n"
          f'  <atom:link href="{BASE_URL}/feed.xml" rel="self" type="application/rss+xml"/>\n'
          + items +
          "</channel>\n</rss>\n")
    written.append("feed.xml")

    # ads.txt：この広告枠を売ってよいのは誰か、をドメインの持ち主が宣言する。
    # 置いていないと AdSense 側で「要注意」と警告が出て、収益にも響く。
    # 中身は AdSense が配る1行をそのまま書く（pub-… はアカウント固有）。
    client = (ADS.get("client") or "").strip()
    if client:
        pub = client[3:] if client.startswith("ca-") else client
        write("ads.txt", f"google.com, {pub}, DIRECT, f08c47fec0942fa0\n")
        written.append("ads.txt")

    # ---- Cloudflare Pages 用の設定ファイル -------------------------------

    # wrangler.jsonc：Cloudflare Workers（静的アセット配信）の設定。
    #   デプロイは `npx wrangler deploy` が読む。これが無いと
    #   「デプロイするものが分からない」としてビルドが失敗する。
    hs = SITE.get("hosting", {})
    maint = bool(FEAT.get("maintenance"))
    assets = {
        # リポジトリ直下がそのまま公開ディレクトリ。
        # 配信したくないファイルは .assetsignore で除く。
        "directory": "./",
        # 見つからないURLでは 404.html を返す（真っ白なページを出さない）
        "not_found_handling": "404-page",
        # /foo.html を /foo に寄せる既定の挙動。canonical と sitemap も
        # これに合わせて拡張子なしで出している（public_url を参照）。
        "html_handling": "auto-trailing-slash",
    }
    # Worker は常に置く。管理画面のログイン判定をサーバー側で行うため。
    assets["binding"] = "ASSETS"
    # すべてのリクエストを Worker に通す。
    # 経路ごとの指定（配列）は Cloudflare 側のバージョンによって
    # 解釈が変わることがあるため、単純な true にしておく。
    assets["run_worker_first"] = True
    wrangler = {
        "name": hs.get("worker_name") or SITE["domain"].split(".")[0],
        "compatibility_date": hs.get("compatibility_date", "2026-08-24"),
        "main": "worker.js",
        "assets": assets,
    }
    write("worker.js", worker_js(maint))
    written.append("worker.js")
    write("wrangler.jsonc",
          "// このファイルは build.py が生成します。直接編集しないでください。\n"
          "// 設定を変えるときは content/site.json の hosting を編集します。\n"
          + json.dumps(wrangler, ensure_ascii=False, indent=2) + "\n")
    written.append("wrangler.jsonc")

    # .assetsignore：配信しないもの。ソースや作業用ファイルを公開しない。
    #   content/ は管理画面が読むので残す（公開リポジトリなので秘密は無い）。
    write(".assetsignore", "\n".join([
        "# ここに書いたものは配信されない（build.py が生成）",
        ".git",
        ".github",
        ".gitignore",
        ".DS_Store",
        ".assetsignore",
        "wrangler.jsonc",
        "build.py",
        "README.md",
        "package.json",
        "package-lock.json",
        "AmazonExport",
        "docs",
        "tools",
        "node_modules",
        ".npm-cache",
        "__pycache__",
        ".wrangler",
        # tools/check_layout.py が --keep で残す検査用の一時ページ。
        # 中身は検査した実ページの複製なので、配信すると同じ内容が
        # 別のURLで検索エンジンに拾われる。.gitignore にも入れてある。
        "_layout_check.html",
        "articles/_layout_check.html",
        # デザイン更改案の確認用（.gitignore と同じ理由）。
        # コミットしない＝デプロイに乗せない、という前提が git 連携の
        # 自動デプロイでは成立していたが、`wrangler deploy` は手元の
        # ディスクをそのまま配るため、この一覧に無いと漏れる。
        "preview",
        # A8.net／バリューコマースの作業ファイル置き場。
        # 広告コードに自分のアカウント固有のトークンが入るため、
        # 実際に `wrangler deploy` で公開されて閲覧できる状態になった
        # ことがある（2026-09-09）。
        "_a8",
        "_vc",
        # Amazon注文履歴CSVなど、個人情報を含む可能性があるファイル。
        "*.csv",
        "Retail.OrderHistory*",
        "orders*.json",
        ".amazon-titles.json",
        ".dev.vars",
        "",
    ]))
    written.append(".assetsignore")

    # _headers：ハッシュ付きの資産は長期キャッシュ、HTMLは毎回確認。
    #   あわせて最低限の防御ヘッダーを付ける。
    write("_headers", "\n".join([
        "/*",
        "  X-Content-Type-Options: nosniff",
        "  Referrer-Policy: strict-origin-when-cross-origin",
        "  X-Frame-Options: SAMEORIGIN",
        "  Permissions-Policy: geolocation=(), microphone=(), camera=()",
        "",
        "# URLに ?v= が付くので、中身が変われば別のURLになる。",
        "# 管理画面の admin.css / admin.js にも build.py が版を打つ。",
        "/assets/*",
        "  Cache-Control: public, max-age=31536000, immutable",

        "",
        "/*.html",
        "  Cache-Control: public, max-age=0, must-revalidate",
        "",
        "# 管理画面は Worker 側でも止めているが、念のため二重に掛ける",
        "/admin.html",
        "  X-Robots-Tag: noindex, nofollow",
        "",
        "/admin",
        "  X-Robots-Tag: noindex, nofollow",
        "",
    ]))
    written.append("_headers")

    # HTMLを全部書き終えてから、そこで集めたバナー候補を書き出す
    write(PROMO_POOL_FILE, json.dumps(dict(sorted(PROMO_POOL.items())),
                                      ensure_ascii=False, separators=(",", ":")))
    written.append(PROMO_POOL_FILE)

    # 構造化データの検算。Google は入れ子の Product も1アイテムとして見るので、
    # offers / review / aggregateRating のどれも持たない Product があると
    # 「無効なアイテム」になりリッチリザルトから外れる。過去に一度やらかして
    # いるので、書き出した HTML を読み直して機械的に止める。
    ng = (validate_articles() + validate_feature_cards(written) +
          validate_ld(written))
    if ng:
        print("\n❌ 公開前の検査で不備が見つかりました")
        for line in ng:
            print(f"   ・{line}")
        sys.exit(1)

    print(f"\n✅ ビルド完了：{len(written)} ファイル（アイキャッチ自動生成 {made} 枚）")
    print(f"   公開記事 {len(PUBLISHED)} 本 / 下書き {len(ARTICLES)-len(PUBLISHED)} 本")
    th, ready = feature_ready()
    if ready:
        print(f"   📌 特集を作る段（{th}本ごと）に達したジャンル:")
        for label, n, stage in ready:
            print(f"      ・{label}（{n}本 → {stage}段目）")
        print("      $ python3 tools/feature_plan.py --write で下書きを作れます")
    print(f"   ドメイン {SITE['domain']} / GA {'設定済' if GA else '未設定'} / GSC {'設定済' if GSC else '未設定'}")
    print(f"   お問い合わせフォーム: {'ON' if FEAT.get('contact_form') else 'OFF（メールリンクのみ）'}")

if __name__ == "__main__":
    main()
