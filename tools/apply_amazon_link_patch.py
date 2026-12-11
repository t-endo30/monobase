#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Amazonリンク付き記事を確実に出すためのパッチ適用（2026-12-11）。

全置換箇所を先に検証し、1つでも特定できなければ何も書き込まずに中止する。
適用済みの置換はスキップする（冪等）。
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

# (path, old, new) replacements; marker = first distinctive line of new
PATCHES = []

def P(path, old, new):
    PATCHES.append((path, old, new))

# ---------- enrich_candidates.py ----------
P("tools/enrich_candidates.py",
"""import subprocess
import sys
import tempfile""",
"""import subprocess
import sys
import tempfile
import time""")

P("tools/enrich_candidates.py",
'''def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        raw = res.read(1_500_000)
        return res.status, res.geturl(), raw.decode("utf-8", errors="replace")
''',
'''def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        raw = res.read(1_500_000)
        return res.status, res.geturl(), raw.decode("utf-8", errors="replace")


def fetch_retry(url, timeout=25, attempts=3):
    """503/429・一時的な通信失敗だけ間隔を空けて再試行する。

    楽天は短時間の連続取得で503を返すことがあり、1回で諦めると
    レビュー本文が取れる候補まで証拠不足で落ちていた。
    """
    last = None
    for i in range(attempts):
        try:
            return fetch(url, timeout=timeout)
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code not in (429, 500, 502, 503, 504):
                raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = exc
        if i + 1 < attempts:
            time.sleep(2 * (i + 1) ** 2)
    raise last
''')

P("tools/enrich_candidates.py",
'''def rakuten_review_texts(item_url):
    status, final_url, page = fetch(item_url.split("?")[0])
    links = sorted(set(re.findall(
        r"https://review\\.rakuten\\.co\\.jp/item/1/\\d+_\\d+", page)))
    if not links:
        return [], ""
    review_url = links[0] + "/1.1/"
    status, final_url, rpage = fetch(review_url)
    return extract_review_texts(rpage), review_url
''',
'''def rakuten_review_texts(item_url):
    status, final_url, page = fetch_retry(item_url.split("?")[0])
    page = page.replace("\\\\/", "/")
    links = sorted(set(re.findall(
        r"(?:https:)?//review\\.rakuten\\.co\\.jp/item/1/\\d+_\\d+", page)))
    if not links:
        links = sorted(set(re.findall(
            r"/item/1/\\d+_\\d+", page)))
        links = ["https://review.rakuten.co.jp" + x for x in links]
    if not links:
        return [], ""
    review_url = links[0]
    if review_url.startswith("//"):
        review_url = "https:" + review_url
    review_url += "/1.1/"
    status, final_url, rpage = fetch_retry(review_url)
    return extract_review_texts(rpage), review_url
''')

P("tools/enrich_candidates.py",
'''def yahoo_review_texts(item_url):
    m = re.match(r"https://store\\.shopping\\.yahoo\\.co\\.jp/([^/]+)/([^/?#]+?)(?:\\.html)?$",
                 item_url.split("?")[0])
    if not m:
        return [], ""
    store, key = m.group(1), m.group(2)
    review_url = (f"https://shopping.yahoo.co.jp/review/item/list"
                  f"?page_key={key}&store_id={store}")
    status, final_url, rpage = fetch(review_url)
    return extract_review_texts(rpage), review_url
''',
'''def yahoo_review_texts(item_url):
    base = item_url.split("?")[0].split("#")[0]
    m = re.match(r"https://store\\.shopping\\.yahoo\\.co\\.jp/([^/]+)/([^/]+?)(?:\\.html)?$",
                 base)
    if not m:
        return [], ""
    store, key = m.group(1), m.group(2)
    review_url = (f"https://shopping.yahoo.co.jp/review/item/list"
                  f"?page_key={key}&store_id={store}")
    status, final_url, rpage = fetch_retry(review_url)
    return extract_review_texts(rpage), review_url
''')

P("tools/enrich_candidates.py",
'''def collect_reviews(item):
    for key, fn in (("rakuten_url", rakuten_review_texts),
                    ("yahoo_url", yahoo_review_texts)):
        url = str(item.get(key) or "").strip()
        if not url:
            continue
        try:
            texts, src = fn(url)
        except (urllib.error.URLError, urllib.error.HTTPError,
                TimeoutError, OSError) as exc:
            print(f"  レビュー取得失敗({key}): {exc}")
            continue
        if texts and len("".join(texts)) >= 60:
            mall = "楽天市場" if key == "rakuten_url" else "Yahoo!ショッピング"
            return ([{"source": mall, "url": src, "text": t} for t in texts], src)
    return [], ""
''',
'''def collect_reviews(item):
    """レビュー件数の多いモールから試し、片方が失敗・不足ならもう片方も使う。

    以前は楽天→Yahoo!の固定順で、楽天が503だとYahoo!側に本文があっても
    順序と単独判定で取りこぼしていた。本文は出典ごとに分けて保持する。
    """
    shops = item.get("shops") or {}
    order = [("rakuten_url", rakuten_review_texts, "楽天市場", "rakuten"),
             ("yahoo_url", yahoo_review_texts, "Yahoo!ショッピング", "yahoo")]
    order.sort(key=lambda x: -int((shops.get(x[3]) or {}).get("reviews") or 0))
    collected, seen, first_src = [], set(), ""
    for key, fn, mall, _shop in order:
        url = str(item.get(key) or "").strip()
        if not url:
            continue
        try:
            texts, src = fn(url)
        except (urllib.error.URLError, urllib.error.HTTPError,
                TimeoutError, OSError) as exc:
            print(f"  レビュー取得失敗({key}): {exc}")
            continue
        for t in texts:
            if t not in seen:
                seen.add(t)
                collected.append({"source": mall, "url": src, "text": t})
                first_src = first_src or src
        if len("".join(x["text"] for x in collected)) >= 60:
            break
    if collected and len("".join(x["text"] for x in collected)) >= 60:
        return collected[:5], first_src
    return [], ""
''')

P("tools/enrich_candidates.py",
'''    if float(result.get("confidence") or 0) < 0.5:
        return None
    try:
        status, final_url, page = fetch(url)
''',
'''    if float(result.get("confidence") or 0) < 0.5:
        return None
    host = re.sub(r"^www\\.", "", (re.match(r"https?://([^/]+)", url) or [None, ""])[1].lower())
    if any(x in host for x in ("rakuten.co.jp", "yahoo.co.jp", "amazon.co.jp")):
        print("  公式URLがモールURLのため不採用")
        return None
    try:
        status, final_url, page = fetch_retry(url)
''')

P("tools/enrich_candidates.py",
'''    name = str(item.get("name") or "")
    codes = model_codes(name)
    head = page[:120_000]
    if codes:
        if not any(c.lower() in head.lower() for c in codes):
            print("  公式ページに型番が見つからず不採用")
            return None
    else:
        brand = re.split(r"[\\s　]", name)[0]
        if len(brand) >= 2 and brand.lower() not in head.lower():
            print("  公式ページにブランド名が見つからず不採用")
            return None
    return {"official_url": url, "official_title": page_title.strip()[:120],
            "facts": facts[:8],
            "source_notes": str(result.get("source_notes") or "")[:500]}
''',
'''    name = str(item.get("name") or "")
    codes = model_codes(name)
    # まず title / og:title で照合し、無ければページ全体を見る。
    # 型番はハイフン・空白の有無が公式ページと候補名で違うことがあるため、
    # 記号を落とした形でも比べる（JS描画で本文が薄い公式ページ対策）。
    def squash(text):
        return re.sub(r"[^0-9a-zぁ-んァ-ヶ一-龥]+", "", str(text or "").lower())
    title_sq, page_sq, name_sq = squash(page_title), squash(page), squash(name)
    if codes:
        if not any(squash(c) and (squash(c) in title_sq or squash(c) in page_sq)
                   for c in codes):
            print("  公式ページに型番が見つからず不採用")
            return None
    else:
        brand = re.split(r"[\\s　]", name)[0]
        if len(brand) >= 2 and squash(brand) not in title_sq \\
                and squash(brand) not in page_sq:
            print("  公式ページにブランド名が見つからず不採用")
            return None
    return {"official_url": url, "official_title": page_title.strip()[:120],
            "facts": facts[:8],
            "source_notes": (str(result.get("source_notes") or "").strip()
                             or "公式ページを取得し、型番またはブランド名の一致を確認")[:500]}
''')

P("tools/enrich_candidates.py",
'''    targets = [x for x in items if isinstance(x, dict) and not has_evidence(x)]
    print(f"証拠補完の対象: {len(targets)} 件（上限 {args.limit} 件）")
''',
'''    targets = [x for x in items if isinstance(x, dict) and not has_evidence(x)]
    # ASIN確定（購入履歴）で、レビュー件数が多く、証拠が半分そろっている
    # 候補から補う。上限を、そろう見込みの低い候補で使い切らないため。
    def enrich_priority(x):
        partial = bool(x.get("review_texts")) + bool(x.get("official_url") and x.get("facts"))
        return (-(1 if x.get("asin") else 0), -partial,
                -int(x.get("reviews") or 0), -float(x.get("rating") or 0))
    targets.sort(key=enrich_priority)
    print(f"証拠補完の対象: {len(targets)} 件（上限 {args.limit} 件）")
''')

P("tools/enrich_candidates.py",
'''        if not (item.get("official_url") and item.get("facts")):
''',
'''        # レビュー本文が無い候補に公式調査（Codex）を使っても、その回は
        # 証拠ゲートを通れない。レビューが取れた候補へ公式調査を集中する。
        if item.get("review_texts") and not (item.get("official_url") and item.get("facts")):
''')

# ---------- gpt_select_products.py ----------
P("tools/gpt_select_products.py",
"ORDER_PAGE_SIZE = 10",
"ORDER_PAGE_SIZE = 30")

P("tools/gpt_select_products.py",
'''def refresh_order_candidates(limit, offset=0):''',
'''def _evidence_score(item):
    return (bool(item.get("official_url") and item.get("facts"))
            + bool(item.get("review_texts")))


def merge_candidate_pool(new_items):
    """候補プールを上書きせず、証拠補完済みの候補を次バッチへ残す。

    以前はバッチごとに candidates.json を丸ごと置き換えていたため、
    enrich でそろえた公式資料・レビュー本文が次の候補取得で消え、
    同じ候補の証拠補完を繰り返していた。ASIN（無ければ個別URL）で
    突き合わせ、証拠の多い方を残す。
    """
    path = os.path.join(ROOT, "content", "candidates.json")
    existing = []
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        existing = data.get("items") or []
    except (OSError, ValueError):
        existing = []
    merged = {}
    for item in list(existing) + list(new_items):
        if not isinstance(item, dict):
            continue
        key = (str(item.get("asin") or "").upper()
               or item.get("rakuten_url") or item.get("yahoo_url")
               or item.get("name"))
        if not key:
            continue
        old = merged.get(key)
        if old is None or _evidence_score(item) >= _evidence_score(old):
            merged[key] = item
    items = sorted(
        merged.values(),
        key=lambda x: (-_evidence_score(x),
                       -(1 if x.get("asin") else 0),
                       -int(x.get("reviews") or 0)))
    return items[:80]


def refresh_order_candidates(limit, offset=0):''')

P("tools/gpt_select_products.py",
'''        page_size = max(ORDER_PAGE_SIZE, limit * 4)''',
'''        page_size = max(ORDER_PAGE_SIZE, limit)''')

P("tools/gpt_select_products.py",
'''        shutil.copy2(source, os.path.join(ROOT, "content", "candidates.json"))
        print(f"購入履歴由来の照合済み候補 {len(items)} 件を取得しました")''',
'''        pooled = merge_candidate_pool(items)
        with open(os.path.join(ROOT, "content", "candidates.json"), "w",
                  encoding="utf-8") as handle:
            json.dump({"generated": time.strftime("%Y-%m-%dT%H:%M:%S+09:00"),
                       "count": len(pooled), "items": pooled},
                      handle, ensure_ascii=False, indent=1)
        print(f"購入履歴由来の照合済み候補 {len(items)} 件を取得し、"
              f"候補プールは {len(pooled)} 件になりました")''')

P("tools/gpt_select_products.py",
'''        with open(source, encoding="utf-8") as handle:
            json.load(handle)
        shutil.copy2(source, os.path.join(ROOT, "content", "candidates.json"))
    return 0''',
'''        with open(source, encoding="utf-8") as handle:
            data = json.load(handle)
        pooled = merge_candidate_pool(data.get("items") or [])
        with open(os.path.join(ROOT, "content", "candidates.json"), "w",
                  encoding="utf-8") as handle:
            json.dump({"generated": time.strftime("%Y-%m-%dT%H:%M:%S+09:00"),
                       "count": len(pooled), "items": pooled},
                      handle, ensure_ascii=False, indent=1)
    return 0''')

P("tools/gpt_select_products.py",
'''    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()''',
'''    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--require-amazon", action="store_true",
                    help="ASINまたはAmazon個別商品URLのある候補だけ下書き化")
    args = ap.parse_args()''')

P("tools/gpt_select_products.py",
'''    run(["tools/enrich_candidates.py", "--limit", "12"])
    draft = ["tools/make_drafts.py", "--take", str(args.take)]''',
'''    run(["tools/enrich_candidates.py", "--limit", "24"])
    draft = ["tools/make_drafts.py", "--take", str(args.take)]
    if args.require_amazon:
        draft.append("--require-amazon")''')

# ---------- make_drafts.py ----------
P("tools/make_drafts.py",
'''    if c.get("asin"):
        a["asin"] = c["asin"]''',
'''    # ASINは購入履歴・候補照合で確定した値をそのまま記事へ引き継ぐ。
    # amazon_url しか無い候補はURLからASINを取り出し、asin しか無い
    # 候補は個別商品URLを補う（タグ付きリンク生成は asin が起点）。
    asin = str(c.get("asin") or "").strip().upper()
    if not ASIN_RE.fullmatch(asin):
        m = re.search(r"/(?:dp|gp/product|gp/aw/d)/([A-Z0-9]{10})(?:[/?#]|$)",
                      str(c.get("amazon_url") or ""), re.I)
        asin = m.group(1).upper() if m else ""
    if asin:
        a["asin"] = asin
        if not has_amazon_product(a.get("amazon_url")):
            a["amazon_url"] = f"https://www.amazon.co.jp/dp/{asin}"''')

P("tools/make_drafts.py",
'''    ap.add_argument("--fill-existing", action="store_true",
                    help="Amazon個別商品導線が無い既存記事を報告する")''',
'''    ap.add_argument("--fill-existing", action="store_true",
                    help="Amazon個別商品導線が無い既存記事を報告する")
    ap.add_argument("--require-amazon", action="store_true",
                    help="site.jsonの設定によらずASIN/Amazon個別URLを必須にする")''')

P("tools/make_drafts.py",
'''    made = []
    unidentifiable = []
    for c in cands:''',
'''    # 証拠がそろい、ASINが確定している候補から下書き化する。
    # 以前は候補JSONの並び順のまま選び、証拠不足の購入履歴候補を
    # 生成・レビューまで進めて落とし、通常候補へ逃げていた。
    def candidate_priority(c):
        evidence = bool(c.get("official_url") and c.get("facts")
                        and c.get("review_texts"))
        amazon = (has_amazon_product(c.get("asin"))
                  or has_amazon_product(c.get("amazon_url")))
        return (-(1 if evidence else 0),
                -(1 if c.get("source") == "amazon_order_history" and amazon else 0),
                -(1 if amazon else 0),
                -int(c.get("reviews") or 0),
                -float(c.get("rating") or 0))
    cands = sorted(cands, key=candidate_priority)
    seen_asin = {str(a.get("asin") or "").upper() for a in arts if a.get("asin")}
    made = []
    unidentifiable = []
    for c in cands:''')

P("tools/make_drafts.py",
'''        if require_amazon_product() and not has_amazon:''',
'''        if (args.require_amazon or require_amazon_product()) and not has_amazon:''')

P("tools/make_drafts.py",
'''        has_evidence = bool(
            c.get("official_url") and c.get("facts") and
            c.get("source_notes") and c.get("review_texts"))
        # 購入履歴経路はモール照合段階でASIN・個別URL・画像・レビュー条件を
        # 満たしている。公式ページとレビュー本文はGPT生成前の調査で補い、
        # 最終公開時の article_evidence / GPTレビューで必ず再判定する。
        # ここで証拠ゲートを緩めるのはこの専用sourceに限定し、通常候補は
        # 従来どおり本文生成前に落とす。
        order_history_candidate = c.get("source") == "amazon_order_history"
        if normal_candidates and not has_evidence and not order_history_candidate:
            print(f"公式資料・レビュー本文不足のため事前スキップ: {name[:50]}")
            continue''',
'''        has_evidence = bool(
            c.get("official_url") and c.get("facts") and
            c.get("review_texts"))
        # 購入履歴候補も例外にしない。以前は証拠不足のまま下書き化して
        # 生成・レビューで落とし、時間を消費したうえ通常候補へ切り替わり、
        # ASINの無い記事が公開されていた。証拠がそろった候補だけを
        # 本文生成へ送り、不足分は次の候補ページの証拠補完へ回す。
        if normal_candidates and not has_evidence:
            print(f"公式資料・レビュー本文不足のため事前スキップ: {name[:50]}")
            continue''')

P("tools/make_drafts.py",
'''        candidate_models = model_codes(name)
        if c.get("jan") and str(c["jan"]) in seen_jan:
            continue''',
'''        candidate_models = model_codes(name)
        cand_asin = str(c.get("asin") or "").strip().upper()
        if cand_asin and cand_asin in seen_asin:
            continue
        if c.get("jan") and str(c["jan"]) in seen_jan:
            continue''')

P("tools/make_drafts.py",
'''        seen_name.add(name[:20])
        seen_models |= candidate_models''',
'''        seen_name.add(name[:20])
        seen_models |= candidate_models
        if cand_asin:
            seen_asin.add(cand_asin)''')

# ---------- run_gpt_article_pipeline.py ----------
P("tools/run_gpt_article_pipeline.py",
"ORDER_PAGE_SIZE = 10",
"ORDER_PAGE_SIZE = 30")

P("tools/run_gpt_article_pipeline.py",
'''    ap.add_argument("--jev", action="store_true")
    args = ap.parse_args()''',
'''    ap.add_argument("--jev", action="store_true")
    ap.add_argument("--require-amazon", action="store_true",
                    help="ASIN/Amazon個別URLのある候補だけ記事化する")
    args = ap.parse_args()''')

P("tools/run_gpt_article_pipeline.py",
'''        if args.publish:
            order_cmd.append("--publish")
        if args.jev:
            order_cmd.append("--jev")
        published_before = published_slugs()''',
'''        if args.publish:
            order_cmd.append("--publish")
        if args.jev:
            order_cmd.append("--jev")
        # Amazonアソシエイト審査向けに、購入履歴（ASIN確定）を本線とし、
        # 通常候補へ切り替わる場合もASINのある候補だけを記事化する。
        order_cmd.append("--require-amazon")
        published_before = published_slugs()''')

P("tools/run_gpt_article_pipeline.py",
'''        if args.publish:
            normal_cmd.append("--publish")
        if args.jev:
            normal_cmd.append("--jev")
        return subprocess.run(normal_cmd, cwd=ROOT, check=False).returncode''',
'''        if args.publish:
            normal_cmd.append("--publish")
        if args.jev:
            normal_cmd.append("--jev")
        normal_cmd.append("--require-amazon")
        return subprocess.run(normal_cmd, cwd=ROOT, check=False).returncode''')

P("tools/run_gpt_article_pipeline.py",
'''        if order_refresh:
            order_page_size = ORDER_PAGE_SIZE
            max_order_pages = max(1, (order_history_rows() + order_page_size - 1)
                                  // order_page_size)
            max_batches = max(5, max_order_pages)''',
'''        if order_refresh:
            order_page_size = ORDER_PAGE_SIZE
            max_order_pages = max(1, (order_history_rows() + order_page_size - 1)
                                  // order_page_size)
            # 1回の実行で購入履歴全体を走査すると数時間かかる。候補プールに
            # 証拠補完済み候補が残るので、1回あたり10ページ（300件）で区切り、
            # 次回枠へ繰り越す。
            max_batches = max(5, min(10, max_order_pages))''')

P("tools/run_gpt_article_pipeline.py",
'''            selection = [sys.executable, "tools/gpt_select_products.py", "--take", str(batch)]''',
'''            selection = [sys.executable, "tools/gpt_select_products.py", "--take", str(batch)]
            if args.require_amazon:
                selection.append("--require-amazon")''')

P("tools/run_gpt_article_pipeline.py",
'''        rejected.append({"title": article.get("title"), "jan": article.get("jan"),''',
'''        rejected.append({"title": article.get("title"), "jan": article.get("jan"),
                         "asin": article.get("asin"),''')

# ---------- pick_order_products.py ----------
P("tools/pick_order_products.py",
'''        "price": min(int(v.get("price") or 0) for v in chosen.values() if v.get("price")),''',
'''        "price": min([int(v.get("price") or 0) for v in chosen.values()
                      if v.get("price")] or [0]),''')

P("tools/pick_order_products.py",
'''        # 片方の個別商品ページで条件を満たせば十分。楽天で一致した
        # 商品はYahoo!を呼ばず、API待ちを半分にする。
        if not rk_match:
            time.sleep(1)
            try:
                if yh_id:
                    yh_match = best(yahoo_search(yh_id, query=query), name, category)
                    if yh_match:
                        shops["yahoo"] = yh_match
            except Exception as exc:  # noqa: BLE001
                print(f"Yahoo照合失敗: {exc}", file=sys.stderr)''',
'''        # 楽天・Yahoo!の両方を照合する。証拠補完でレビュー本文を取る際、
        # 片方が503でももう片方へ切り替えられるようにするため。
        time.sleep(1)
        try:
            if yh_id:
                yh_match = best(yahoo_search(yh_id, query=query), name, category)
                if yh_match:
                    shops["yahoo"] = yh_match
        except Exception as exc:  # noqa: BLE001
            print(f"Yahoo照合失敗: {exc}", file=sys.stderr)''')

P("tools/pick_order_products.py",
'''        candidate = make_candidate(item, shops)
        if candidate:
            out.append(candidate)
        if len(out) >= args.limit:
            break
        time.sleep(1)''',
'''        candidate = make_candidate(item, shops)
        if candidate:
            out.append(candidate)
        time.sleep(1)
    # レビュー件数が多い（証拠がそろいやすい）候補を先に渡す。
    out.sort(key=lambda x: (-int(x.get("reviews") or 0),
                            -float(x.get("rating") or 0)))
    out = out[:args.limit]''')

# ---------- backfill_amazon_asin.py ----------
P("tools/backfill_amazon_asin.py",
'''BACKUP_PATH = ROOT / "logs" / "articles.json.before-amazon-asin.bak"''',
'''BACKUP_PATH = ROOT / "logs" / "articles.json.before-amazon-asin.bak"
STATE_PATH = ROOT / "logs" / "asin-backfill-state.json"''')

P("tools/backfill_amazon_asin.py",
'''    def sort_key(article):
        date_value = parse_date(article.get("date"))
        ordinal = date_value.toordinal() if date_value else 0
        return (0 if date_value == today else 1, -ordinal, str(article.get("slug") or ""))

    candidates.sort(key=sort_key)''',
'''    # 直近14日に試して見送った記事は後回しにし、ASINなし185本を
    # 回転させる。以前は新しい順の同じ数本を毎回試していた。
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    def recently_tried(article):
        tried = parse_date(state.get(str(article.get("slug") or "")))
        return bool(tried and (today - tried).days < 14)
    def body_chars(article):
        return sum(len(p) for s in article.get("sections") or []
                   for p in s.get("paras") or [])
    def sort_key(article):
        date_value = parse_date(article.get("date"))
        ordinal = date_value.toordinal() if date_value else 0
        return (1 if recently_tried(article) else 0,
                0 if date_value == today else 1,
                0 if model_candidates(article) else 1,
                0 if body_chars(article) >= 1300 else 1,
                -ordinal, str(article.get("slug") or ""))

    candidates.sort(key=sort_key)''')

P("tools/backfill_amazon_asin.py",
'''    changed = False
    for article in selected:
        try:
            changed = process_article(article, args.dry_run, args.timeout) or changed
        except Exception as exc:  # 最後の保険: 1件の想定外エラーで全体を止めない
            log(f"{article.get('slug')}: 見送り（想定外エラー: {exc}）")
''',
'''    changed = False
    for article in selected:
        try:
            changed = process_article(article, args.dry_run, args.timeout) or changed
        except Exception as exc:  # 最後の保険: 1件の想定外エラーで全体を止めない
            log(f"{article.get('slug')}: 見送り（想定外エラー: {exc}）")
    if not args.dry_run:
        try:
            state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        for article in selected:
            if article.get("slug"):
                state[str(article["slug"])] = today.isoformat()
        try:
            STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
        except OSError as exc:
            log(f"ASIN後付け: 試行記録を保存できませんでした: {exc}")
''')

P("tools/backfill_amazon_asin.py",
'''    parser.add_argument("--limit", type=int, default=6, help="処理する最大記事数（既定6）")''',
'''    parser.add_argument("--limit", type=int, default=12, help="処理する最大記事数（既定12）")''')

# ---------- runners ----------
P("run-auto-gpt.sh",
"python3 tools/backfill_amazon_asin.py --limit 6",
"python3 tools/backfill_amazon_asin.py --limit 12")
P("test-one-article.command",
"python3 tools/backfill_amazon_asin.py --limit 6",
"python3 tools/backfill_amazon_asin.py --limit 12")


def main():
    pending = {}
    applied = skipped = 0
    for path, old, new in PATCHES:
        target = ROOT / path
        try:
            text = pending.get(path)
            if text is None:
                text = target.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"エラー: {path} を読めません: {exc}", file=sys.stderr)
            return 1
        if new in text:
            skipped += 1
            pending[path] = text
            continue
        if text.count(old) != 1:
            print(f"エラー: {path} の置換箇所が特定できません"
                  f"（{text.count(old)}件）。無変更で中止します", file=sys.stderr)
            return 1
        pending[path] = text.replace(old, new)
        applied += 1
    for path, text in pending.items():
        target = ROOT / path
        if target.read_text(encoding="utf-8") != text:
            target.write_text(text, encoding="utf-8")
    print(f"パッチ適用: {applied}件 / 適用済みスキップ: {skipped}件")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
