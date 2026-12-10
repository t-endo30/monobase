#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本文が薄い公開記事を1本だけ書き直して厚くする段（2026-12-10 追加）。

背景: build.py の indexable() は sections の段落合計が1,300字未満の記事を
noindex にする（AdSense「有用性の低いコンテンツ」対策）。2026-12-10時点で
公開225本中43本が該当し、索引候補から外れている。この段は毎日1本ずつ
薄い順に書き直し、証拠ゲート＋レビュー（PUBLISH_SCORE点以上）を通って
本文が確実に増えた場合だけ差し替える。通らなければ元の記事は一切変えない。

- 生成・レビューは既存経路を再利用する（gpt_write_article の指示と
  write_article.build_prompt、gpt_review_article のレビュー指示と
  review_article の機械検査・修正適用）。LLMは gpt_llm 経由の Codex CLI
  （ChatGPTサブスクリプション内。API課金は使わない）。
- 証拠が足りない記事は enrich_candidates の仕組みで補う
  （楽天/Yahoo!のレビュー本文の実取得、公式ページの取得照合）。
  補えなければ空のまま進み、証拠ゲートで止まる（捏造しない）。
- slug・公開日・ASIN・販売先URL・タイトル・カテゴリは変えない。
  既存記事のタイトル変更は順位・URLへの影響を避けるため今回の対象外。
- 失敗した記事は logs/rewrite-thin-state.json に記録し、7日間は次の
  薄い記事へ回す（最薄の1本で毎日止まり続けないため）。
- 個別の失敗で例外を外へ出さない。終了コードは常に 0
  （新規記事の公開を止めない。理由はログに残す）。

  $ python3 tools/rewrite_thin_articles.py --limit 1
  $ python3 tools/rewrite_thin_articles.py --dry-run   # 対象選定と証拠確認だけ
  $ python3 tools/rewrite_thin_articles.py --slug <slug>
"""
import argparse
import copy
import datetime as dt
import io
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from article_evidence import publish_blockers, stamp_evidence
from enrich_candidates import codex_official, collect_reviews, verify_official
from gpt_llm import GPTError, request_json
from gpt_review_article import review_instructions
from gpt_schemas import ARTICLE_SCHEMA, REVIEW_SCHEMA
from gpt_write_article import INSTRUCTIONS, generation_prompt_text
from review_article import (PUBLISH_SCORE, apply_fixed, content_rev,
                            has_publishable_thumbnail, lacks_shop_photo,
                            looks_unidentifiable, scan)
from review_article import build_prompt as review_build_prompt
from site_dates import today_jst
from write_article import (ARTICLES, GEN_FIELDS, ROOT, apply_generated, audit,
                           build_prompt, load, report_self_check, save_article)

THIN_LIMIT = 1300          # build.py indexable() の本文下限と同じ
TARGET_CHARS = 2500        # sections段落合計の目標（証拠の範囲で。無理に水増ししない）
ADOPT_MIN_CHARS = 1600     # 採用の下限（noindex下限+余裕）
ADOPT_MIN_GAIN = 500       # 元よりこれ以上増えていること
COOLDOWN_DAYS = 7          # 失敗した記事を次に試すまでの日数
STATE_PATH = os.path.join(ROOT, "logs", "rewrite-thin-state.json")
BACKUP_PATH = os.path.join(ROOT, "logs", "articles.json.before-rewrite.bak")

# 書き直しでも変えない項目（URL・同定・導線・既存タイトル）
PRESERVE = ("slug", "date", "published", "asin", "jan", "amazon_url",
            "rakuten_url", "yahoo_url", "title", "list_title", "category",
            "index", "thumb", "shop_images", "shop_images_verified",
            "official_product_image", "feature_covers", "feature_of",
            "feature_stage", "featured")


def log(message):
    print(message, flush=True)


def body_chars_of(article):
    """sections の段落合計（build.py indexable() と同じ数え方）。"""
    return sum(len(p) for sec in article.get("sections") or []
               for p in sec.get("paras") or [])


def thin_articles(arts):
    """公開記事のうち本文1,300字未満を薄い順に返す。"""
    thin = [a for a in arts
            if a.get("published") and body_chars_of(a) < THIN_LIMIT]
    return sorted(thin, key=lambda a: (body_chars_of(a), a.get("slug") or ""))


def load_state():
    try:
        with io.open(STATE_PATH, encoding="utf-8") as f:
            state = json.load(f)
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state):
    try:
        os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
        with io.open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1)
    except OSError as exc:
        log(f"  △ 状態ファイルの保存に失敗: {exc}")


def pick_targets(thin, state, limit, slug=None):
    """薄い順に、直近で失敗した記事を後回しにして対象を選ぶ。"""
    if slug:
        return [a for a in thin if a.get("slug") == slug][:limit]
    today = dt.date.today()
    fresh, cooling = [], []
    for a in thin:
        rec = state.get(a.get("slug")) or {}
        last = rec.get("last_attempt") or ""
        try:
            last_date = dt.date.fromisoformat(last)
        except ValueError:
            last_date = None
        if (last_date and rec.get("result") != "adopted"
                and (today - last_date).days < COOLDOWN_DAYS):
            cooling.append(a)
        else:
            fresh.append(a)
    if cooling:
        log(f"  （直近{COOLDOWN_DAYS}日以内に失敗した {len(cooling)} 本は後回し）")
    # 全員クールダウン中なら、最後の試行が古い順に回す
    cooling.sort(key=lambda a: (state.get(a.get("slug")) or {})
                 .get("last_attempt") or "")
    return (fresh + cooling)[:limit]


def restore_preserved(candidate, original):
    for key in PRESERVE:
        if key in original:
            candidate[key] = copy.deepcopy(original[key])
        else:
            candidate.pop(key, None)


def enrich_evidence(candidate, timeout):
    """証拠が足りない個別商品記事に、実取得できた証拠だけを足す。"""
    if candidate.get("category") == "feature":
        return
    if not candidate.get("review_texts"):
        texts, _src = collect_reviews(candidate)
        if texts:
            candidate["review_texts"] = texts
            log(f"  レビュー本文を {len(texts)} 件補完（実取得）")
    if not candidate.get("official_url") or not candidate.get("facts"):
        item = {"name": candidate.get("list_title") or candidate.get("title"),
                "asin": candidate.get("asin"),
                "rakuten_url": candidate.get("rakuten_url"),
                "yahoo_url": candidate.get("yahoo_url")}
        try:
            result = codex_official(item, timeout)
            verified = verify_official(item, result)
        except Exception as exc:  # Codex失敗・取得失敗は見送り扱い
            log(f"  公式資料の補完に失敗: {exc}")
            verified = None
        if verified:
            if not candidate.get("official_url"):
                candidate["official_url"] = verified["official_url"]
            if not candidate.get("facts"):
                candidate["facts"] = verified["facts"]
            if verified.get("source_notes") and not candidate.get("source_notes"):
                candidate["source_notes"] = verified["source_notes"]
            log("  公式資料を補完（取得照合済み）")


def rewrite_appendix(original):
    current = {k: original[k] for k in GEN_FIELDS if k in original}
    return "\n".join([
        "",
        "---------------- 書き直しの条件（最優先） ----------------",
        f"これは公開済み記事の書き直しです。現在の sections（見出しの下の段落）"
        f"は合計 {body_chars_of(original):,} 字しかなく、薄いため検索の索引候補"
        "から外れています。",
        f"・sections の段落合計を {TARGET_CHARS:,} 字以上にしてください。"
        "ただし根拠は上の公式情報・facts・利用者の声の範囲だけです。"
        "書けることが尽きたら水増しせず、根拠のある範囲で厚くしてください。",
        "・同じ内容の言い換え・繰り返しで字数を稼がないでください。"
        "仕様の意味、向いている人・向いていない人、評価が分かれる理由、"
        "購入前の確認項目など、購入判断に役立つ具体化で厚くしてください。",
        "・タイトルと一覧名は現在のものをそのまま返してください（変更しません）。",
        f"・現在のタイトル：{original.get('title', '')}",
        "・現在の本文（正確な記述は引き継ぎ、根拠の無い記述は落としてよい）：",
        json.dumps(current, ensure_ascii=False),
    ])


def empty_sections(article):
    """段落が空の section があればその見出しを返す（build失敗の予防）。"""
    bad = []
    for i, s in enumerate(article.get("sections") or []):
        paras = [str(p).strip() for p in (s.get("paras") or [])]
        if not any(paras):
            bad.append(f"sections[{i}]「{s.get('heading', '')}」")
    return bad


def review_candidate(candidate, original, arts, rules, model, timeout):
    """既存レビュー経路と同じ判定をメモリ上で行う。保存はしない。

    返すのは (score, blockers, hits)。候補は修正適用で更新される。
    """
    score, blockers, reviewed = {}, [], False
    hits = scan(candidate)
    for _round in range(1, 3):  # gpt_review_article の既定 --rounds 2 と同じ
        prompt = review_build_prompt(candidate, rules, hits, arts)
        try:
            result = request_json(review_instructions({"status": "not_requested"}),
                                  prompt, REVIEW_SCHEMA,
                                  model=model, timeout=timeout, cwd=ROOT)
        except GPTError as exc:
            blockers.append(f"レビュー失敗: {exc}")
            break
        reviewed = True
        for finding in result.get("findings") or []:
            log(f"  ● {finding.get('where')}: {finding.get('problem')}"
                f" ({finding.get('rule')})")
        score = result.get("score") or {}
        blockers = list(result.get("blockers") or [])
        if result.get("discard") or looks_unidentifiable(candidate) \
                or lacks_shop_photo(candidate):
            blockers.append(result.get("discard")
                            or "機械検査で製品を一意に確認できません")
            break
        fixed = {k: v for k, v in (result.get("fixed") or {}).items()
                 if v is not None}
        changed = apply_fixed(candidate, fixed, removed=result.get("removed"))
        restore_preserved(candidate, original)
        if not changed:
            break
        hits = scan(candidate)
    hits = scan(candidate)
    if not reviewed and not blockers:
        blockers.append("レビューを実行できませんでした")
    return score, blockers, hits


def rewrite_one(original, arts, site, prompt_md, rules, model, timeout):
    """1本を書き直す。採用できれば候補記事、できなければ None を返す。"""
    slug = original.get("slug")
    before = body_chars_of(original)
    candidate = copy.deepcopy(original)
    enrich_evidence(candidate, timeout)

    prompt = build_prompt(candidate, site, prompt_md, fetch_official=True)
    prompt += rewrite_appendix(original)
    try:
        gen = request_json(INSTRUCTIONS, prompt, ARTICLE_SCHEMA,
                           model=model, timeout=timeout, cwd=ROOT)
    except GPTError as exc:
        log(f"  ✗ 生成失敗: {exc}")
        return None
    generated = body_chars_of(gen)
    log(f"  生成: sections {generated:,} 字（元 {before:,} 字）")
    if generated < ADOPT_MIN_CHARS or generated < before + ADOPT_MIN_GAIN:
        log(f"  ✗ 厚さ不足のため見送り（採用条件: {ADOPT_MIN_CHARS:,}字以上かつ"
            f"元より{ADOPT_MIN_GAIN}字以上増）")
        return None
    apply_generated(candidate, gen)
    restore_preserved(candidate, original)
    for warning in audit(candidate):
        log(f"  △ {warning}")
    report_self_check(gen)

    score, blockers, hits = review_candidate(
        candidate, original, arts, rules, model, timeout)
    total = score.get("total")
    after = body_chars_of(candidate)
    log(f"  レビュー: total={total} / sections {after:,} 字"
        f"（元 {before:,} 字）/ 機械検査 {len(hits)} 件")

    # レビュー修正で本文が痩せていないか（空section・大幅減の事故防止）
    empty = empty_sections(candidate)
    if empty:
        blockers.append("段落が空のsection: " + "、".join(empty))
    if after < ADOPT_MIN_CHARS or after < before + ADOPT_MIN_GAIN:
        blockers.append(f"レビュー後の本文が不足（{after:,}字）")
    for kind, path, detail in hits:
        blockers.append(f"機械検査[{kind}] {path}: {detail}")
    if not isinstance(total, (int, float)) or total < PUBLISH_SCORE:
        blockers.append(f"レビュー点数が不足（{total} < {PUBLISH_SCORE}）")
    evidence_blockers = stamp_evidence(candidate)
    blockers.extend(evidence_blockers)
    if candidate.get("category") != "feature" \
            and not has_publishable_thumbnail(candidate):
        blockers.append("個別商品画像の取得・確認が済んでいないため公開不可")

    if blockers:
        for b in blockers:
            log(f"  ✗ {b}")
        return None

    candidate["reviewed"] = {"at": today_jst(), "rev": content_rev(candidate),
                             "score": score}
    candidate["published"] = True
    candidate["updated"] = today_jst()
    candidate.pop("unpublished_reason", None)
    log(f"  ✓ 採用: {slug} 本文 {before:,} → {after:,} 字 / total={total}")
    return candidate



def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=1)
    ap.add_argument("--slug", default="")
    ap.add_argument("--model", default="gpt-5.6-luna")
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--dry-run", action="store_true",
                    help="対象選定と証拠確認までで終了（LLM・ネットワーク不使用）")
    args = ap.parse_args()

    arts = load(ARTICLES)
    thin = thin_articles(arts)
    log(f"薄い記事（本文{THIN_LIMIT:,}字未満）: {len(thin)} 本")
    state = load_state()
    targets = pick_targets(thin, state, max(1, args.limit), args.slug or None)
    if not targets:
        log("対象の記事がありません（薄い記事は解消済みか、slug指定が対象外）")
        return 0

    if args.dry_run:
        for a in targets:
            blockers = publish_blockers(a)
            log(f"[dry-run] {a.get('slug')} 本文{body_chars_of(a):,}字"
                f" カテゴリ={a.get('category')}"
                f" official_url={'有' if a.get('official_url') else '無'}"
                f" facts={len(a.get('facts') or [])}件"
                f" review_texts={len(a.get('review_texts') or [])}件"
                f" 証拠ゲート={'通過' if not blockers else '不足: ' + '、'.join(blockers)}")
        log("[dry-run] ここまで（生成・レビューはMacのCodex経路でのみ実行）")
        return 0

    site = load("content/site.json")
    prompt_md = generation_prompt_text(
        os.path.join(ROOT, "docs", "article-prompt.md"))
    with io.open(os.path.join(ROOT, "docs", "review-rules.md"),
                 encoding="utf-8") as f:
        rules = f.read()

    adopted = 0
    for original in targets:
        slug = original.get("slug")
        log(f"[増強] {slug}（本文{body_chars_of(original):,}字）")
        try:
            candidate = rewrite_one(original, arts, site, prompt_md, rules,
                                    args.model, args.timeout)
        except Exception as exc:  # 1本の失敗で公開全体を止めない
            log(f"  ✗ 予期しない失敗: {exc!r}")
            candidate = None
        rec = state.get(slug) or {}
        rec["last_attempt"] = dt.date.today().isoformat()
        rec["attempts"] = int(rec.get("attempts") or 0) + 1
        if candidate is not None:
            try:
                os.makedirs(os.path.dirname(BACKUP_PATH), exist_ok=True)
                shutil.copyfile(os.path.join(ROOT, ARTICLES), BACKUP_PATH)
            except OSError as exc:
                log(f"  △ バックアップに失敗: {exc}")
            save_article(candidate)
            adopted += 1
            rec["result"] = "adopted"
            rec["body_after"] = body_chars_of(candidate)
        else:
            rec["result"] = "skipped"
            log("  → 元の記事は変更していません")
        state[slug] = rec
        save_state(state)
    log(f"増強完了: 採用 {adopted} 本 / 対象 {len(targets)} 本"
        f"（残りの薄い記事 {len(thin) - adopted} 本）")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # 公開を止めないため、常に0で終わる
        print(f"rewrite_thin_articles: 失敗しましたが続行します: {exc!r}",
              flush=True)
        raise SystemExit(0)
