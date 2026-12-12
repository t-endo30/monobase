#!/bin/bash
# MonoBase Claude生成記事の自動反映ランナー（launchd QueueDirectories から起動）
# logs/apply-queue/ にトリガーファイルが置かれると起動する。
# トリガーファイルの中身: 反映する記事JSONの相対パス（1行1ファイル、複数行可）
# 空なら content/claude-articles-*.json の最新を使う。
# 注意: 追加記事は新しいファイル名で置き、トリガーにそのパスを書くこと。
# 古いファイル名を指すトリガーを置くと古い内容だけがマージされる（2026-12-11発生）。
# 処理: キュー消費 → ロック → マージ → build → 指定パスのみコミット → push
set -u
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "$HOME/Documents/muse/monobase" || exit 1
QUEUE="$HOME/Library/Application Support/monobase-apply/queue"
PROCESSED="$HOME/Library/Application Support/monobase-apply/processed"
mkdir -p logs "$QUEUE" "$PROCESSED"

# ガード: キューが空なら即終了（消費時の再発火ループ防止）
shopt -s nullglob
QUEUE_FILES=("$QUEUE"/* logs/apply-queue/*)
if [ ${#QUEUE_FILES[@]} -eq 0 ]; then
  exit 0
fi

# 二重実行防止ロック（残留ロックは30分で失効とみなす）
LOCK="logs/apply-claude.lock"
if [ -d "$LOCK" ]; then
  if [ -n "$(find "$LOCK" -maxdepth 0 -mmin +30 2>/dev/null)" ]; then
    rmdir "$LOCK" 2>/dev/null || true
  fi
fi
if ! mkdir "$LOCK" 2>/dev/null; then
  echo "apply-claude already running, skip" >> logs/apply-claude-launchd.out.log
  exit 0
fi
trap 'rmdir "$LOCK" 2>/dev/null || true' EXIT

LOG="logs/apply-claude-$(date +%Y%m%d-%H%M%S).log"
exec >>"$LOG" 2>&1
echo "=== apply-claude-runner $(date) ==="

# キューを先に消費する（処理済みへ移動）。これで再発火してもガードで即終了する。
SRC_LIST=""
for f in "${QUEUE_FILES[@]}"; do
  [ -f "$f" ] || continue
  while IFS= read -r line || [ -n "$line" ]; do
    line="$(printf '%s' "$line" | tr -d '[:space:]')"
    if [ -n "$line" ]; then SRC_LIST="${SRC_LIST}${line}
"; fi
  done < "$f"
  mv "$f" "$PROCESSED/$(basename "$f").$(date +%Y%m%d-%H%M%S)" 2>/dev/null || rm -f "$f"
done
if [ -z "$SRC_LIST" ]; then
  SRC_LIST="$(ls -t content/claude-articles-*.json 2>/dev/null | head -n 1)"
fi
echo "sources:"
printf '%s' "$SRC_LIST"
SRC_OK=0
for SRC in $SRC_LIST; do
  if [ -f "$SRC" ]; then SRC_OK=1; else echo "WARNING source not found: $SRC"; fi
done
if [ "$SRC_OK" -eq 0 ]; then
  echo "no source file found, abort"
  exit 1
fi
# トリガーで指定されていない新しい記事JSONが残っていたら警告する（取りこぼし検知）
for cand in content/claude-articles-*.json; do
  [ -f "$cand" ] || continue
  case "$SRC_LIST" in
    *"$cand"*) ;;
    *) echo "WARNING unmerged candidate file exists (not in trigger): $cand" ;;
  esac
done

# Codex経路の定期ジョブ停止（利用上限のため。失敗しても続行）
launchctl bootout "gui/$(id -u)/site.monobase.auto-gpt" 2>/dev/null \
  && echo "codex launchd job stopped" \
  || echo "codex launchd job already stopped or not loaded"
if [ -f "$HOME/Library/LaunchAgents/site.monobase.auto-gpt.plist" ]; then
  mv "$HOME/Library/LaunchAgents/site.monobase.auto-gpt.plist" \
     "$HOME/Library/LaunchAgents/site.monobase.auto-gpt.plist.disabled" \
    && echo "codex plist disabled"
fi
# Codex経路が実行中だった場合、その終了（auto.lock消滅）を待ってから進む。
# bootout済みなので通常はすぐ消える。最大5分待ち、残れば残留ロックとして掃除する。
for i in $(seq 1 60); do
  [ -d logs/auto.lock ] || break
  echo "waiting for auto-gpt to stop... ($i)"
  sleep 5
done
rmdir logs/auto.lock 2>/dev/null || true

# 最新化（作業ツリーが汚れていても autostash で退避）
git fetch origin main || echo "fetch failed (continue)"
git rebase --autostash -X theirs origin/main || { echo "rebase failed"; git rebase --abort 2>/dev/null; }
echo "git stash list:"
git stash list 2>/dev/null || true
if git rev-parse -q --verify 'stash@{0}' >/dev/null 2>&1; then
  echo "stash@{0} files:"
  git stash show --name-only 'stash@{0}' 2>/dev/null || true
fi

# 記事マージ:
#  - 新規slugは追加
#  - 既存slugで "_replace": true なら置換（薄い記事増強用。フラグは除去）
#  - 既存slugで "_patch": {...} なら指定フィールドだけ上書き（ASIN後付け用）
#  - それ以外の既存slugはスキップ（既存記事を壊さない）
SRC_LIST="$SRC_LIST" python3 - <<'PYEOF'
import json, os, shutil, sys
dst = "content/articles.json"
new = []
for src in os.environ["SRC_LIST"].split():
    if not os.path.exists(src):
        print("skip missing source:", src)
        continue
    data = json.load(open(src))
    if isinstance(data, dict):
        data = [data]
    print("source:", src, "entries:", len(data))
    new.extend(data)
arts = json.load(open(dst))
index = {a.get("slug"): i for i, a in enumerate(arts)}
added, replaced, patched, skipped = [], [], [], []
for a in new:
    slug = a.get("slug")
    if not slug:
        skipped.append("(no slug)")
        continue
    if slug not in index:
        a.pop("_replace", None)
        a.pop("_patch", None)
        index[slug] = len(arts)
        arts.append(a)
        added.append(slug)
    elif a.get("_replace"):
        a.pop("_replace", None)
        a.pop("_patch", None)
        arts[index[slug]] = a
        replaced.append(slug)
    elif isinstance(a.get("_patch"), dict):
        arts[index[slug]].update(a["_patch"])
        patched.append(slug)
    else:
        skipped.append(slug)
print("added:", added)
print("replaced:", replaced)
print("patched:", patched)
print("skipped:", skipped)
# IndexNow通知用に、今回変わった記事slugを残す（push成功後に使う）
open("logs/indexnow-slugs.txt", "w").write(
    "\n".join(added + replaced + patched))
if not (added or replaced or patched):
    print("no changes")
    sys.exit(0)
shutil.copy(dst, "logs/articles.json.before-claude-apply.bak")
json.dump(arts, open(dst, "w"), ensure_ascii=False, indent=1)
print("total:", len(arts), "published:", sum(1 for a in arts if a.get("published")))
# build.py の公開対象条件（画像・証拠・レビュー）から外れる公開記事を警告する
for a in arts:
    if not a.get("published") or a.get("category") == "feature":
        continue
    imgs = a.get("shop_images") or {}
    has_img = bool(str(a.get("official_product_image") or "").startswith("http")
                   or str(imgs.get("rakuten") or "").startswith("http")
                   or str(imgs.get("yahoo") or "").startswith("http"))
    ev = (a.get("evidence_audit") or {}).get("status")
    score = ((a.get("reviewed") or {}).get("score") or {}).get("total")
    if not has_img or ev != "pass" or not (isinstance(score, (int, float)) and score >= 85):
        print("WARNING not publishable (no HTML will be generated):",
              a.get("slug"), "image:", has_img, "evidence:", ev, "score:", score)
PYEOF
MERGE_RC=$?
if [ $MERGE_RC -ne 0 ]; then echo "merge failed rc=$MERGE_RC"; exit 1; fi

# ビルド（失敗したらpushしない）
python3 build.py || { echo "build failed"; exit 1; }

# 指定パスのみコミット（git add -A 禁止、content/site.json 除外）
git add content/articles.json
for SRC in $SRC_LIST; do [ -f "$SRC" ] && git add -- "$SRC"; done
git add -u -- . ':!content/site.json'
# ビルド時に生成される圧縮版アセット（未追跡）を追加する（2026-12-12 軽量化）
for f in assets/style-v2.min.css assets/main.min.js assets/search.min.js content/sales.json tools/indexnow_notify.py apply-claude-runner.sh; do
  [ -f "$f" ] && git add -- "$f"
done
# 特集サムネイルの背景写真と新規生成SVG（未追跡）を追加する（2026-12-12）
for f in assets/img/feature-*.jpg assets/img/feature-*.webp assets/img/auto/*.svg; do
  [ -f "$f" ] && git add -- "$f"
done
# 新規生成HTML/XML（未追跡）だけ追加する
git ls-files --others --exclude-standard -- '*.html' '*.xml' | while IFS= read -r p; do
  [ -n "$p" ] && git add -- "$p"
done
git -c user.name="monobase-bot" -c user.email="monobase.site@gmail.com" \
  commit -m "Claude生成記事を追加（$(date +%Y-%m-%d)）" || echo "nothing to commit"

# push（競合時は rebase --autostash -X theirs、最大3回）
PUSH_OK=0
for i in 1 2 3; do
  if git push origin main; then
    echo "push ok (${i}回目)"
    PUSH_OK=1
    break
  fi
  echo "push failed (${i}回目), rebase and retry"
  git fetch origin main
  git rebase --autostash -X theirs origin/main || { echo "rebase failed"; git rebase --abort 2>/dev/null; break; }
  if [ "$i" = "3" ]; then echo "push failed after 3 retries"; exit 1; fi
done
# IndexNow通知（Bing等へ更新URLを知らせる）。デプロイ完了待ちで公開処理を
# 止めないようバックグラウンド実行し、失敗しても公開は失敗させない。
# 結果は logs/indexnow.log に残る。
if [ "$PUSH_OK" = "1" ] && [ -f tools/indexnow_notify.py ]; then
  SLUGS_COPY="logs/indexnow-slugs-$(date +%Y%m%d-%H%M%S).txt"
  cp logs/indexnow-slugs.txt "$SLUGS_COPY" 2>/dev/null || : > "$SLUGS_COPY"
  echo "indexnow: notify started (slugs: $SLUGS_COPY)"
  # --daemonize で切り離す（launchd終了時に子プロセスごと止められないため）。
  # 親はすぐ戻るので公開処理は待たされない。
  python3 tools/indexnow_notify.py --daemonize --slugs-file "$SLUGS_COPY" >> logs/indexnow.log 2>&1 || echo "indexnow: start failed" 
else
  echo "indexnow: skipped (push_ok=$PUSH_OK)"
fi
echo "=== done $(date) ==="
