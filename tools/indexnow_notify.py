#!/usr/bin/env python3
# IndexNow 通知（Bing・Yandex などへ更新URLを知らせる）
#
# apply-claude-runner.sh が push 成功後にバックグラウンドで呼ぶ。
# Cloudflare のデプロイが終わる前に通知すると相手が古いページ（や404）を
# 見るため、鍵ファイルと対象記事URLが本番で200になるまで待ってから送る。
# 通知に失敗しても公開処理は失敗させない（呼び出し側で握りつぶし、ここでは
# ログに残すだけ）。手動実行も可:
#   python3 tools/indexnow_notify.py <slug> [<slug> ...]
#   python3 tools/indexnow_notify.py --slugs-file logs/indexnow-slugs.txt
#   python3 tools/indexnow_notify.py --dry-run <slug>   # 送信せず内容だけ表示
import argparse
import datetime
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENDPOINT = "https://api.indexnow.org/indexnow"
MAX_URLS = 100


def log(msg):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] indexnow: {msg}", flush=True)


def http_status(url, timeout=15):
    req = urllib.request.Request(
        url, headers={"User-Agent": "monobase-indexnow-notify/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, res.read(4096).decode("utf-8", "replace")
    except urllib.error.HTTPError as err:
        return err.code, ""
    except Exception as err:  # DNS・接続エラー等は「まだ」とみなして待つ
        log(f"check failed {url}: {err}")
        return 0, ""


def wait_live(key_url, key, probe_url, initial_wait, deadline_sec):
    """鍵ファイル（中身が鍵と一致）と対象URLが本番で200になるまで待つ。"""
    if initial_wait > 0:
        log(f"waiting {initial_wait}s for deploy...")
        time.sleep(initial_wait)
    deadline = time.time() + deadline_sec
    while True:
        status, body = http_status(key_url)
        key_ok = status == 200 and body.strip() == key
        probe_ok = True
        if probe_url:
            probe_ok = http_status(probe_url)[0] == 200
        if key_ok and probe_ok:
            log(f"live check ok (key={key_url} probe={probe_url or '-'})")
            return True
        if time.time() >= deadline:
            log(f"live check timeout (key_status={status} key_ok={key_ok} "
                f"probe_ok={probe_ok}); skip notify")
            return False
        log(f"not live yet (key_status={status} key_ok={key_ok} "
            f"probe_ok={probe_ok}); retry in 15s")
        time.sleep(15)


def post(payload):
    data = json.dumps(payload).encode("utf-8")
    for attempt in range(1, 4):
        req = urllib.request.Request(
            ENDPOINT, data=data, method="POST",
            headers={"Content-Type": "application/json; charset=utf-8",
                     "User-Agent": "monobase-indexnow-notify/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                log(f"POST {ENDPOINT} -> {res.status} "
                    f"({len(payload['urlList'])} urls)")
                return res.status in (200, 202)
        except urllib.error.HTTPError as err:
            body = err.read(512).decode("utf-8", "replace")
            log(f"POST {ENDPOINT} -> {err.code} {body.strip()}")
            if err.code not in (429, 500, 502, 503, 504) or attempt == 3:
                return False
        except Exception as err:
            log(f"POST {ENDPOINT} failed: {err}")
            if attempt == 3:
                return False
        wait = 30 * attempt
        log(f"retry in {wait}s ({attempt}/3)")
        time.sleep(wait)
    return False


def main():
    ap = argparse.ArgumentParser(description="IndexNowへ更新URLを通知する")
    ap.add_argument("slugs", nargs="*", help="更新した記事のslug")
    ap.add_argument("--slugs-file", help="1行1slugのファイル")
    ap.add_argument("--dry-run", action="store_true",
                    help="待機も送信もせず、送る内容だけ表示する")
    ap.add_argument("--daemonize", action="store_true",
                    help="fork+setsidで切り離してから実行する"
                         "（launchdのジョブ終了で殺されないため）")
    ap.add_argument("--initial-wait", type=int,
                    default=int(os.environ.get("INDEXNOW_INITIAL_WAIT", "20")),
                    help="デプロイ待ちの初回待機秒数（既定20）")
    ap.add_argument("--deadline", type=int, default=300,
                    help="本番200確認の上限秒数（既定300）")
    args = ap.parse_args()

    if args.daemonize and not args.dry_run:
        # launchd はジョブ終了時にプロセスグループごと止めるため、
        # 新しいセッションへ移ってから本処理に入る。親はすぐ戻るので
        # 呼び出し側（ランナー）は同期実行でも待たされない。
        if os.fork() > 0:
            return 0
        os.setsid()
        if os.fork() > 0:
            os._exit(0)
        sys.stdin.close()
        log_path = os.path.join(ROOT, "logs", "indexnow.log")
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        os.dup2(fd, 1)
        os.dup2(fd, 2)
        if fd > 2:
            os.close(fd)

    site = json.load(open(os.path.join(ROOT, "content", "site.json"),
                          encoding="utf-8"))
    base = str(site.get("base_url") or "").rstrip("/")
    key = str((site.get("indexnow") or {}).get("key") or "").strip()
    if not base or not re.fullmatch(r"[A-Za-z0-9\-]{8,128}", key or ""):
        log("no valid indexnow key in content/site.json; skip")
        return 1
    host = urllib.parse.urlparse(base).netloc
    key_url = f"{base}/{key}.txt"

    slugs = list(args.slugs)
    if args.slugs_file and os.path.exists(args.slugs_file):
        slugs += [ln.strip() for ln in
                  open(args.slugs_file, encoding="utf-8") if ln.strip()]
    slugs = [s for s in dict.fromkeys(slugs)
             if re.fullmatch(r"[A-Za-z0-9\-_]+", s)]

    # 記事URLは canonical と同じ拡張子なしの形。トップと新着一覧も
    # 新規・更新のたびに中身が変わるので一緒に知らせる。
    urls = [f"{base}/articles/{s}" for s in slugs]
    if slugs:
        urls += [f"{base}/", f"{base}/new"]
    else:
        urls = [f"{base}/"]
    urls = list(dict.fromkeys(urls))[:MAX_URLS]
    payload = {"host": host, "key": key, "keyLocation": key_url,
               "urlList": urls}
    log(f"urls={urls}")

    if args.dry_run:
        log(f"dry-run payload={json.dumps(payload, ensure_ascii=False)}")
        return 0

    probe = urls[0] if slugs else None
    if not wait_live(key_url, key, probe, args.initial_wait, args.deadline):
        return 1
    return 0 if post(payload) else 1


if __name__ == "__main__":
    sys.exit(main())
