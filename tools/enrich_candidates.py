#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""候補JSONに「公式資料」と「レビュー本文」の証拠を補う段。

購入履歴由来の候補（pick_order_products.py）は、楽天・Yahoo!の個別URLと
価格・口コミ件数までは持っているが、公式URL・facts・レビュー本文を
持たないため、公開前の証拠ゲート（tools/article_evidence.py）で止まる。
このスクリプトは下書き化の前に候補へ証拠を足す。

- レビュー本文: 楽天のレビューページ / Yahoo!のレビュー一覧ページを
  実際に取得し、本文テキストだけを抜き出す。取れなければ空のまま。
- 公式資料: Codex CLI に公式商品ページを特定させ、実際にそのURLを
  取得してタイトルと商品名の一致を確認できた場合だけ採用する。
  確認できなければ空のまま（推測で埋めない）。

個別の失敗はスキップ扱いで、終了コードは常に 0（選定を止めない）。
"""
import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CANDIDATES = ROOT / "content" / "candidates.json"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def fetch(url, timeout=25):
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


class TextCollector(HTMLParser):
    """class 名にキーワードを含む要素のテキストを集める。"""

    KEYS = ("revcontent", "review-body", "review_body", "reviewcomment",
            "comment-text", "commenttext", "rev-comment", "review__text",
            "reviewtext")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.buf = []
        self.texts = []

    def handle_starttag(self, tag, attrs):
        cls = " ".join(v for k, v in attrs if k == "class").lower()
        if self.depth > 0:
            self.depth += 1
        elif any(k in cls for k in self.KEYS):
            self.depth = 1
            self.buf = []

    def handle_endtag(self, tag):
        if self.depth > 0:
            self.depth -= 1
            if self.depth == 0:
                text = re.sub(r"\s+", " ", "".join(self.buf)).strip()
                if text:
                    self.texts.append(text)
                self.buf = []

    def handle_data(self, data):
        if self.depth > 0:
            self.buf.append(data)


def extract_review_texts(page_html):
    parser = TextCollector()
    try:
        parser.feed(page_html)
    except Exception:
        pass
    texts = []
    for t in parser.texts:
        t = html.unescape(t).strip()
        if 20 <= len(t) <= 1200 and t not in texts:
            texts.append(t)
    if len("".join(texts)) < 60:
        for m in re.finditer(r'"(?:comment|reviewText|body)"\s*:\s*"((?:[^"\\]|\\.){20,600})"',
                             page_html):
            try:
                t = json.loads('"' + m.group(1) + '"')
            except ValueError:
                continue
            t = re.sub(r"\s+", " ", str(t)).strip()
            if 20 <= len(t) <= 1200 and t not in texts:
                texts.append(t)
    return texts[:5]


def rakuten_review_texts(item_url):
    status, final_url, page = fetch_retry(item_url.split("?")[0])
    page = page.replace("\\/", "/")
    links = sorted(set(re.findall(
        r"(?:https:)?//review\.rakuten\.co\.jp/item/1/\d+_\d+", page)))
    if not links:
        links = sorted(set(re.findall(
            r"/item/1/\d+_\d+", page)))
        links = ["https://review.rakuten.co.jp" + x for x in links]
    if not links:
        return [], ""
    review_url = links[0]
    if review_url.startswith("//"):
        review_url = "https:" + review_url
    review_url += "/1.1/"
    status, final_url, rpage = fetch_retry(review_url)
    return extract_review_texts(rpage), review_url


def yahoo_review_texts(item_url):
    base = item_url.split("?")[0].split("#")[0]
    m = re.match(r"https://store\.shopping\.yahoo\.co\.jp/([^/]+)/([^/]+?)(?:\.html)?$",
                 base)
    if not m:
        return [], ""
    store, key = m.group(1), m.group(2)
    review_url = (f"https://shopping.yahoo.co.jp/review/item/list"
                  f"?page_key={key}&store_id={store}")
    status, final_url, rpage = fetch_retry(review_url)
    return extract_review_texts(rpage), review_url


def collect_reviews(item):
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


def find_codex():
    found = shutil.which("codex")
    if found:
        return found
    bundled = ("/Applications/ChatGPT.app/Contents/Resources/codex-cli/"
               "CodexCLI.app/Contents/MacOS/codex")
    if os.path.exists(bundled):
        return bundled
    raise RuntimeError("codex CLI が見つかりません")


def codex_official(item, timeout):
    codex = find_codex()
    schema = {
        "type": "object",
        "properties": {
            "official_url": {"type": "string"},
            "official_title": {"type": "string"},
            "facts": {"type": "array", "items": {"type": "string"}},
            "source_notes": {"type": "string"},
            "confidence": {"type": "number"},
        },
        "required": ["official_url", "official_title", "facts",
                     "source_notes", "confidence"],
        "additionalProperties": False,
    }
    instructions = (
        "あなたは商品の公式資料を特定する調査担当です。指定商品について、"
        "メーカー公式サイトのその商品ページを1件だけ特定してください。"
        "official_url には公式商品ページのURL、official_title にはそのページの"
        "タイトル、facts には公式ページで確認できる仕様・特徴を短い文で最大8件、"
        "source_notes には確認方法のメモを入れてください。"
        "公式ページが特定できなければ official_url と official_title を空文字、"
        "facts を空配列、confidence を 0 にしてください。"
        "仕様の数値を推測で作らないでください。")
    payload = {
        "name": item.get("name"),
        "asin": item.get("asin"),
        "rakuten_url": item.get("rakuten_url"),
        "yahoo_url": item.get("yahoo_url"),
    }
    prompt = instructions + "\n\n対象商品:\n" + json.dumps(payload, ensure_ascii=False)
    with tempfile.TemporaryDirectory(prefix="monobase-official-") as tmp:
        tmp_path = Path(tmp)
        schema_path = tmp_path / "schema.json"
        output_path = tmp_path / "out.json"
        schema_path.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")
        source_home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        codex_home = tmp_path / "codex-home"
        codex_home.mkdir(mode=0o700)
        for name in ("auth.json", "config.toml"):
            source = source_home / name
            if source.is_file():
                dest = codex_home / name
                shutil.copyfile(source, dest)
                os.chmod(dest, 0o600)
        command = [codex, "exec", "--ephemeral", "--sandbox", "read-only",
                   "--output-schema", str(schema_path),
                   "--output-last-message", str(output_path)]
        model = os.environ.get("MONOBASE_ENRICH_MODEL") or "gpt-5.6-luna"
        if model:
            command += ["--model", model]
        env = dict(os.environ, CODEX_HOME=str(codex_home))
        proc = subprocess.run(command, input=prompt, text=True,
                              capture_output=True, cwd=str(ROOT),
                              timeout=timeout, env=env, check=False)
        if proc.returncode != 0:
            detail = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()[-500:]
            raise RuntimeError(f"Codex CLIが失敗しました: {detail}")
        text = output_path.read_text(encoding="utf-8").strip()
        if text.startswith("```"):
            lines = text.splitlines()
            text = "\n".join(lines[1:-1] if lines and lines[-1].strip() == "```" else lines[1:])
        result = json.loads(text)
        if not isinstance(result, dict):
            raise RuntimeError("Codexの出力形式が不正です")
        return result


def model_codes(name):
    return set(re.findall(r"[A-Za-z][A-Za-z0-9]*[-_]?[0-9][A-Za-z0-9._-]*",
                          str(name or "")))


def verify_official(item, result):
    url = str(result.get("official_url") or "").strip()
    facts = [str(x).strip()[:200] for x in (result.get("facts") or [])
             if str(x).strip()]
    if not re.match(r"^https?://", url) or not facts:
        return None
    if float(result.get("confidence") or 0) < 0.5:
        return None
    host = re.sub(r"^www\.", "", (re.match(r"https?://([^/]+)", url) or [None, ""])[1].lower())
    if any(x in host for x in ("rakuten.co.jp", "yahoo.co.jp", "amazon.co.jp")):
        print("  公式URLがモールURLのため不採用")
        return None
    try:
        status, final_url, page = fetch_retry(url)
    except (urllib.error.URLError, urllib.error.HTTPError,
            TimeoutError, OSError) as exc:
        print(f"  公式URL取得失敗: {exc}")
        return None
    if status != 200:
        return None
    title_m = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
    og_m = re.search(r'property=["\']og:title["\'][^>]+content=["\']([^"\']+)', page, re.I)
    page_title = html.unescape(
        (og_m.group(1) if og_m else title_m.group(1) if title_m else ""))
    name = str(item.get("name") or "")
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
        brand = re.split(r"[\s　]", name)[0]
        if len(brand) >= 2 and squash(brand) not in title_sq \
                and squash(brand) not in page_sq:
            print("  公式ページにブランド名が見つからず不採用")
            return None
    return {"official_url": url, "official_title": page_title.strip()[:120],
            "facts": facts[:8],
            "source_notes": (str(result.get("source_notes") or "").strip()
                             or "公式ページを取得し、型番またはブランド名の一致を確認")[:500]}


def has_evidence(item):
    return bool(item.get("official_url") and item.get("facts")
                and item.get("review_texts"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=12)
    ap.add_argument("--timeout", type=int, default=240)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    try:
        data = json.loads(CANDIDATES.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"候補JSONを読めません: {exc}")
        return 0
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        print("候補JSONの形式が想定外です")
        return 0
    targets = [x for x in items if isinstance(x, dict) and not has_evidence(x)]
    # ASIN確定（購入履歴）で、レビュー件数が多く、証拠が半分そろっている
    # 候補から補う。上限を、そろう見込みの低い候補で使い切らないため。
    def enrich_priority(x):
        partial = bool(x.get("review_texts")) + bool(x.get("official_url") and x.get("facts"))
        return (-(1 if x.get("asin") else 0), -partial,
                -int(x.get("reviews") or 0), -float(x.get("rating") or 0))
    targets.sort(key=enrich_priority)
    print(f"証拠補完の対象: {len(targets)} 件（上限 {args.limit} 件）")
    done = 0
    changed = False
    for item in targets[:args.limit]:
        name = str(item.get("name") or "")[:60]
        print(f"- {name}")
        if not item.get("review_texts"):
            texts, _src = collect_reviews(item)
            if texts:
                print(f"  レビュー本文 {len(texts)} 件を取得")
                if not args.dry_run:
                    item["review_texts"] = texts
                    changed = True
            else:
                print("  レビュー本文は取得できませんでした")
        # レビュー本文が無い候補に公式調査（Codex）を使っても、その回は
        # 証拠ゲートを通れない。レビューが取れた候補へ公式調査を集中する。
        if item.get("review_texts") and not (item.get("official_url") and item.get("facts")):
            try:
                result = codex_official(item, args.timeout)
                verified = verify_official(item, result)
            except (RuntimeError, subprocess.TimeoutExpired, ValueError) as exc:
                print(f"  公式資料の特定に失敗: {exc}")
                verified = None
            if verified:
                print(f"  公式資料を採用: {verified['official_url']}")
                if not args.dry_run:
                    item["official_url"] = verified["official_url"]
                    if verified["official_title"]:
                        item["official_ogp_title"] = verified["official_title"]
                    item["facts"] = verified["facts"]
                    if verified["source_notes"]:
                        item["source_notes"] = verified["source_notes"]
                    changed = True
            else:
                print("  公式資料は採用できませんでした")
        if has_evidence(item):
            done += 1
    print(f"証拠がそろった候補: {done} 件")
    if changed and not args.dry_run:
        backup = ROOT / "logs" / "candidates.json.before-enrich.bak"
        backup.parent.mkdir(parents=True, exist_ok=True)
        if not backup.exists():
            shutil.copy2(CANDIDATES, backup)
        CANDIDATES.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print("候補JSONを更新しました")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
