#!/bin/bash
# MonoBase テスト実行: 記事1本だけ作成→公開→build→push（run-auto-gpt.sh の1本版）
set -u
# ターミナルを閉じても Hangup で止まらないようにする
trap '' HUP
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export TZ="Asia/Tokyo"
mkdir -p logs
LOG="logs/test-one-$(date +%Y%m%d-%H%M%S).log"
exec >>"$LOG" 2>&1
echo "===== MonoBase test-one start: $(date '+%Y-%m-%d %H:%M:%S %Z') ====="
echo "ログ: $LOG"

# 同時実行防止（自動実行と同じロックを使う）
LOCK="logs/auto.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
  echo "別の実行が進行中のため終了します"
  exit 0
fi
trap 'rmdir "$LOCK" 2>/dev/null' EXIT

git fetch -q origin main || echo "警告: git fetch に失敗"
if [ -z "$(git status --porcelain)" ]; then
  git pull --rebase -q origin main || { git rebase --abort 2>/dev/null; echo "警告: pull --rebase に失敗。取り込みなしで続行します"; }
else
  echo "警告: 作業ツリーに未コミットの変更があるため pull はしません"
  git status --short
fi

# 記事作成: 1本だけ。85点ゲート＋証拠ゲート合格分だけ published:true になる
python3 tools/run_gpt_article_pipeline.py --orders-first --take 1 --publish --timeout 300
PIPE_RC=$?
echo "pipeline exit code: $PIPE_RC"

# 薄い記事の本文増強（1本。失敗しても公開は止めない）
python3 tools/rewrite_thin_articles.py --limit 1 || echo "警告: 薄い記事の増強で問題がありましたが続行します"

# Amazon ASIN後付け（失敗しても公開は止めない）
python3 tools/backfill_amazon_asin.py --limit 12 || echo "警告: ASIN後付けで問題がありましたが続行します"

if ! python3 build.py; then
  echo "エラー: build.py が失敗したため push しません"
  exit 1
fi
python3 tools/check_articles.py || echo "警告: check_articles で指摘あり"
python3 tools/check_text.py || echo "警告: check_text で指摘あり"
python3 tools/check_images.py || echo "警告: check_images で指摘あり"

git add content/articles.json content/candidates.json content/candidates.rejected.json articles assets/img/auto assets/img/gen 'category-*.html' 2>/dev/null
git add -u -- articles assets '*.html'
if git diff --cached --quiet; then
  echo "出すものはありません（新規公開なし、または差分なし）"
  echo "===== end: $(date '+%H:%M:%S') ====="
  exit 0
fi
git diff --cached --stat
git -c user.name="monobase-bot" -c user.email="monobase.site@gmail.com" commit -q -m "記事を自動公開（GPT経路・テスト1本）" || exit 1

for i in 1 2 3; do
  if git push origin main; then
    echo "push 完了"
    echo "===== end: $(date '+%H:%M:%S') ====="
    exit 0
  fi
  echo "push が弾かれました（${i}回目）。取り込んで出し直します"
  git rebase --abort 2>/dev/null || true
  git fetch -q origin main
  if ! git rebase --autostash -X theirs origin/main; then
    git rebase --abort 2>/dev/null || true
    continue
  fi
  python3 build.py >/dev/null || continue
  git add content/articles.json articles assets/img/auto assets/img/gen 'category-*.html' 2>/dev/null
  git add -u -- articles assets '*.html'
  git diff --cached --quiet || git commit -q --amend --no-edit
done
echo "エラー: push できませんでした"
exit 1
