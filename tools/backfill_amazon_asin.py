#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MonoBase記事へ Amazon ASIN を後付けする補助ツール。

探索は ChatGPT サブスクリプション経路の Codex CLI に任せ、採用可否は
web-price.info の商品名との決定的な照合で決める。APIキーは使わない。
個別記事で失敗しても例外を外へ出さず、見送りとして処理する。
"""

import argparse
import datetime as dt
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ARTICLES_PATH = ROOT / "content" / "articles.json"
BACKUP_PATH = ROOT / "logs" / "articles.json.before-amazon-asin.bak"
STATE_PATH = ROOT / "logs" / "asin-backfill-state.json"
WEB_PRICE_URL = "https://web-price.info/app/amazon_db_system/product_history.php?asin={asin}&days=30"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
ASIN_RE = re.compile(r"^[A-Z0-9]{10}$")
GENERIC_LATIN = {
    "amazon", "co", "jp", "the", "and", "for", "with", "new", "pro",
    "plus", "mini", "type", "model", "official", "product", "review",
}
MODEL_STOP = {
    "usb", "hdmi", "wifi", "ipx7", "ip67", "ipx5", "led", "usb-c",
}


class CodexError(RuntimeError):
    pass


def log(message):
    print(message, flush=True)


def normalize(text):
    return unicodedata.normalize("NFKC", str(text or "")).lower()


def latin_tokens(text):
    """英数字トークンと、ハイフン/アンダースコアでつないだ構成要素を返す。"""
    found = set()
    for raw in re.findall(r"[a-z0-9]+(?:[-_][a-z0-9]+)*", normalize(text)):
        if raw not in GENERIC_LATIN:
            found.add(raw)
        for part in re.split(r"[-_]", raw):
            if len(part) >= 2 and part not in GENERIC_LATIN:
                found.add(part)
    return found


def japanese_bigrams(text):
    found = set()
    for seq in re.findall(r"[\u3040-\u30ff\u3400-\u9fff]+", normalize(text)):
        for i in range(len(seq) - 1):
            found.add(seq[i:i + 2])
    return found


def identity_text(article):
    parts = [
        article.get("title"),
        article.get("list_title"),
        article.get("description"),
        article.get("excerpt"),
    ]
    tags = article.get("tags")
    if isinstance(tags, list):
        parts.extend(str(tag) for tag in tags)
    return "\n".join(str(part) for part in parts if part)


def brand_candidates(article):
    brands = set()
    for source in (article.get("title"), article.get("list_title")):
        tokens = re.findall(r"[a-z][a-z0-9&.-]{2,}", normalize(source))
        if tokens:
            brands.add(tokens[0])
    tags = article.get("tags")
    if isinstance(tags, list):
        for tag in tags:
            tokens = re.findall(r"[a-z][a-z0-9&.-]{2,}", normalize(tag))
            if tokens:
                brands.add(tokens[0])
    slug = normalize(article.get("slug"))
    if slug:
        brands.add(slug.split("-", 1)[0])
    return {brand for brand in brands if brand not in GENERIC_LATIN and len(brand) >= 3}


def model_candidates(article):
    """型番らしいトークンだけを抜く（E26のような規格表記は型番扱いしない）。"""
    models = set()
    text = "\n".join([
        str(article.get("title") or ""),
        str(article.get("list_title") or ""),
        " ".join(str(tag) for tag in article.get("tags") or []),
    ])
    for raw in re.findall(r"[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*", normalize(text)):
        parts = re.split(r"[-_]", raw)
        has_digit = any(char.isdigit() for char in raw)
        has_alpha = any(char.isalpha() for char in raw)
        if not (has_digit and has_alpha) or raw in MODEL_STOP:
            continue
        if len(parts) >= 3 and len(raw) >= 7:
            models.add(raw)
        for part in parts:
            if len(part) >= 4 and any(c.isdigit() for c in part) and any(c.isalpha() for c in part):
                models.add(part)
        if len(parts) == 1 and len(raw) >= 4:
            models.add(raw)
    return models


def fetch_web_price_title(asin, timeout=25):
    url = WEB_PRICE_URL.format(asin=asin)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read().decode("utf-8", "ignore")
    match = re.search(r"<title>(.*?)</title>", body, flags=re.I | re.S)
    if not match:
        raise ValueError("web-price.info のタイトルを取得できませんでした")
    title = html.unescape(re.sub(r"\s+", " ", match.group(1))).strip()
    title = re.sub(r"\s*\|\s*web-price\.info\s*$", "", title, flags=re.I)
    title = re.sub(r"の価格推移・過去最安・買い時\s*$", "", title)
    title = title.rstrip("…... ")
    if not title or title == "Amazon商品価格履歴":
        raise ValueError("web-price.info にそのASINの商品名がありませんでした")
    return title


def verify_candidate(article, asin):
    """ASINの商品名と記事の商品同定情報を照合する。書き込みはしない。"""
    asin = str(asin or "").strip().upper()
    if not ASIN_RE.match(asin):
        return {"accepted": False, "reason": "ASINの形式が不正です", "asin": asin}
    try:
        web_title = fetch_web_price_title(asin)
    except (OSError, urllib.error.URLError, ValueError) as exc:
        return {"accepted": False, "reason": f"web-price照合失敗: {exc}", "asin": asin}

    identity = identity_text(article)
    article_latin = latin_tokens(identity)
    web_latin = latin_tokens(web_title)
    article_jp = japanese_bigrams(identity)
    web_jp = japanese_bigrams(web_title)

    latin_overlap = (
        len(article_latin & web_latin) / min(len(article_latin), len(web_latin))
        if article_latin and web_latin else 0.0
    )
    jp_overlap = (
        len(article_jp & web_jp) / min(len(article_jp), len(web_jp))
        if article_jp and web_jp else 0.0
    )
    if article_jp and web_jp:
        similarity = 0.45 * latin_overlap + 0.55 * jp_overlap
    else:
        similarity = latin_overlap

    normalized_web = normalize(web_title)
    brands = brand_candidates(article)
    brand_match = any(brand in normalized_web for brand in brands)
    models = model_candidates(article)
    model_matches = sorted(model for model in models if model in normalize(web_title))

    if brand_match and model_matches:
        accepted, reason = True, "ブランドと型番が一致"
    elif brand_match and similarity >= 0.38:
        accepted, reason = True, "ブランド一致と言葉の重なりがしきい値以上"
    elif model_matches and similarity >= 0.30:
        accepted, reason = True, "型番一致と言葉の重なりがしきい値以上"
    elif similarity >= 0.62:
        accepted, reason = True, "言葉の重なりがしきい値以上"
    else:
        accepted, reason = False, "商品名の一致が不足"

    return {
        "accepted": accepted,
        "reason": reason,
        "asin": asin,
        "web_title": web_title,
        "similarity": round(similarity, 3),
        "brand_match": brand_match,
        "model_matches": model_matches,
    }


def find_codex():
    codex = shutil.which("codex")
    if codex:
        return codex
    bundled = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
    if os.path.exists(bundled):
        return bundled
    raise CodexError("Codex CLIが見つかりません")


def codex_request(article, timeout, use_search):
    codex = find_codex()
    schema = {
        "name": "amazon_asin_lookup",
        "schema": {
            "type": "object",
            "properties": {
                "asin": {"type": "string"},
                "product_title": {"type": "string"},
                "source_url": {"type": "string"},
                "confidence": {"type": "number"},
            },
            "required": ["asin", "product_title", "source_url", "confidence"],
            "additionalProperties": False,
        },
    }
    instructions = (
        "あなたは商品同定の調査担当です。Web検索を使い、指定商品と同一の "
        "amazon.co.jp 商品ページを1件だけ特定してください。色・容量・個数などの "
        "バリエーション違いは同一商品として扱わないでください。確証がなければ "
        "asin、product_title、source_url を空文字にし、confidence を 0 にしてください。"
        "ASINを推測で作らないでください。"
    )
    facts = article.get("facts") if isinstance(article.get("facts"), list) else []
    prompt_payload = {
        "slug": article.get("slug"),
        "title": article.get("title"),
        "list_title": article.get("list_title"),
        "description": article.get("description"),
        "tags": article.get("tags"),
        "facts": [str(item)[:300] for item in facts[:5]],
        "rakuten_url": article.get("rakuten_url"),
        "yahoo_url": article.get("yahoo_url"),
        "required_source_url": "ASINを含む https://www.amazon.co.jp/dp/<ASIN> 形式",
    }
    prompt = instructions + "\n\n対象商品:\n" + json.dumps(prompt_payload, ensure_ascii=False, indent=2)

    with tempfile.TemporaryDirectory(prefix="monobase-asin-codex-") as tmp:
        tmp_path = Path(tmp)
        schema_path = tmp_path / "schema.json"
        output_path = tmp_path / "last-message.txt"
        schema_path.write_text(json.dumps(schema["schema"], ensure_ascii=False), encoding="utf-8")

        source_home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        codex_home = tmp_path / "codex-home"
        codex_home.mkdir(mode=0o700)
        for name in ("auth.json", "config.toml"):
            source = source_home / name
            if source.is_file():
                destination = codex_home / name
                shutil.copyfile(source, destination)
                os.chmod(destination, 0o600)

        command = [codex, "exec", "--ephemeral", "--sandbox", "read-only"]
        if use_search:
            command.append("--search")
        command.extend(["--output-schema", str(schema_path), "--output-last-message", str(output_path)])
        model = os.environ.get("MONOBASE_ASIN_MODEL") or os.environ.get("OPENAI_ARTICLE_MODEL") or "gpt-5.6-luna"
        if model:
            command.extend(["--model", model])
        env = dict(os.environ, CODEX_HOME=str(codex_home))
        try:
            proc = subprocess.run(
                command, input=prompt, text=True, capture_output=True,
                cwd=str(ROOT), timeout=timeout, env=env, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise CodexError(f"Codex CLI実行失敗: {exc}") from exc
        if proc.returncode != 0:
            combined = (proc.stderr or "") + "\n" + (proc.stdout or "")
            detail = combined.strip()[-800:]
            if use_search and any(marker in combined.lower() for marker in (
                "--search", "unexpected argument", "unknown argument", "unrecognized",
                "found argument", "invalid value",
            )):
                raise CodexError(f"CODEX_SEARCH_UNSUPPORTED: {detail}")
            raise CodexError(f"Codex CLIが失敗しました: {detail}")
        if not output_path.exists():
            raise CodexError("Codex CLIの最終出力ファイルがありません")
        text = output_path.read_text(encoding="utf-8").strip()
        if text.startswith("```"):
            lines = text.splitlines()
            text = "\n".join(lines[1:-1] if lines and lines[-1].strip() == "```" else lines[1:])
        try:
            result = json.loads(text)
        except json.JSONDecodeError as exc:
            raise CodexError("Codexの最終出力をJSONとして解釈できません") from exc
        if not isinstance(result, dict):
            raise CodexError("Codexの最終出力の最上位がオブジェクトではありません")
        return result


def lookup_asin(article, timeout):
    """まず --search を試し、CLI引数として受け付けない場合だけ通常execへ落とす。"""
    try:
        return codex_request(article, timeout, use_search=True), "web検索"
    except CodexError as exc:
        message = str(exc).lower()
        search_rejected = "codex_search_unsupported" in message or any(marker in message for marker in (
            "--search", "unexpected argument", "unknown argument", "unrecognized",
            "found argument", "invalid value",
        ))
        if not search_rejected:
            raise
        log("  Codexの --search は使えなかったため、通常execの知識ベース候補に切り替えます（web-price照合は必須）")
        return codex_request(article, timeout, use_search=False), "知識ベース（要確認→web-price照合）"


def parse_date(value):
    try:
        return dt.date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def is_feature_article(article):
    slug = str(article.get("slug") or "")
    title = f"{article.get('title') or ''} {article.get('list_title') or ''}"
    return slug.startswith("feature-") or bool(re.search(r"おすすめ\s*\d+\s*選|比較記事|特集", title))


def select_articles(articles, limit, slug, today):
    if slug:
        return [
            article for article in articles
            if article.get("slug") == slug
            and article.get("published") is True
            and not str(article.get("asin") or "").strip()
        ]
    candidates = []
    skipped_features = []
    for article in articles:
        if article.get("published") is not True:
            continue
        if str(article.get("asin") or "").strip():
            continue
        if is_feature_article(article):
            skipped_features.append(article)
            continue
        candidates.append(article)

    # 直近14日に試して見送った記事は後回しにし、ASINなし185本を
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

    candidates.sort(key=sort_key)
    if skipped_features:
        skipped_slugs = ", ".join(str(article.get("slug") or "") for article in skipped_features)
        log(f"ASIN後付け: 特集・比較記事 {len(skipped_features)} 件は単一商品ASINの対象外として見送り（{skipped_slugs}）")
    return candidates[:limit]


def source_url_matches_asin(source_url, asin):
    url = normalize(source_url)
    return (
        url.startswith("https://www.amazon.co.jp/")
        and (f"/dp/{asin.lower()}" in url or f"/gp/product/{asin.lower()}" in url)
    )


def process_article(article, dry_run, timeout):
    slug = article.get("slug") or "(slugなし)"
    try:
        result, mode = lookup_asin(article, timeout)
    except Exception as exc:  # Codex側の失敗で全体を止めない
        log(f"{slug}: 見送り（ASIN探索失敗: {exc}）")
        return False

    asin = str(result.get("asin") or "").strip().upper()
    source_url = str(result.get("source_url") or "").strip()
    found_title = str(result.get("product_title") or "").strip()
    log(f"{slug}: Codex候補 ASIN={asin or 'なし'} / 方式={mode} / 候補タイトル={found_title or 'なし'}")
    if not asin:
        log(f"{slug}: 見送り（ASIN候補がありませんでした）")
        return False
    if not source_url_matches_asin(source_url, asin):
        log(f"{slug}: 見送り（出典URLがASINを含むAmazon商品URLではありません: {source_url or 'なし'}）")
        return False

    verification = verify_candidate(article, asin)
    if not verification.get("accepted"):
        log(
            f"{slug}: 見送り（{verification.get('reason')} / 類似度={verification.get('similarity')} / "
            f"web-priceタイトル={verification.get('web_title') or '取得失敗'}）"
        )
        return False

    log(
        f"{slug}: 採用 ASIN={asin}（{verification.get('reason')} / 類似度={verification.get('similarity')} / "
        f"web-priceタイトル={verification.get('web_title')}）"
    )
    if dry_run:
        log(f"{slug}: dry-runのため articles.json は変更しません")
        return False
    article["asin"] = asin
    article["amazon_url"] = f"https://www.amazon.co.jp/dp/{asin}"
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description="MonoBase記事にAmazon ASINを後付けします")
    parser.add_argument("--limit", type=int, default=12, help="処理する最大記事数（既定12）")
    parser.add_argument("--dry-run", action="store_true", help="articles.jsonを変更しない")
    parser.add_argument("--slug", default="", help="対象slugを1件だけ指定")
    parser.add_argument("--timeout", type=int, default=300, help="Codex探索1件あたりの制限秒数")
    args = parser.parse_args(argv)

    try:
        articles = json.loads(ARTICLES_PATH.read_text(encoding="utf-8"))
        if not isinstance(articles, list):
            raise ValueError("articles.json の最上位が配列ではありません")
    except Exception as exc:
        log(f"ASIN後付け: 見送り（articles.json を読めませんでした: {exc}）")
        return 0

    today = dt.datetime.now().date()
    selected = select_articles(articles, max(0, args.limit), args.slug.strip(), today)
    if args.slug and not selected:
        log(f"{args.slug}: 見送り（対象記事がない、公開済みでない、またはASIN設定済みです）")
        return 0
    if not selected:
        log("ASIN後付け: 対象記事はありません")
        return 0

    changed = False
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

    if changed and not args.dry_run:
        try:
            BACKUP_PATH.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ARTICLES_PATH, BACKUP_PATH)
            temporary = ARTICLES_PATH.with_suffix(".json.tmp")
            temporary.write_text(
                json.dumps(articles, ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            temporary.replace(ARTICLES_PATH)
            log(f"ASIN後付け: articles.json を更新しました（バックアップ: {BACKUP_PATH}）")
        except Exception as exc:
            log(f"ASIN後付け: 見送り（articles.json の書き込みに失敗: {exc}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
