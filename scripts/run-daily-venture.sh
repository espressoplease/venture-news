#!/usr/bin/env bash
# Morning research runner for Venture News:
#   1. 5-agent parallel QUALITY editorial sweep (Opinions, VC Markets, Technical,
#      Podcasts, HN /newest gems — strict MIN_QUALITY=8/10, DAILY_LIMIT=18)
#   2. Wide-coverage Startup Funding Rounds discovery with Geography metadata
#      (high recall — NOT throttled by the editorial cap)
# Both are deduped against already-submitted content and queued into
# arc/news/inbox/ for smooth all-day drip-feeding.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

DAILY_LIMIT="${DAILY_LIMIT:-18}"
MIN_QUALITY="${MIN_QUALITY:-8}"
MORNING_PUBLISH_NOW="${MORNING_PUBLISH_NOW:-4}"
SITE_URL="${SITE_URL:-http://127.0.0.1:8081}"

cd "$ROOT"

echo "[1/3] Running 5-agent parallel Venture News QUALITY research (limit=${DAILY_LIMIT}, bar=${MIN_QUALITY}/10)..."
python3 scripts/discover_venture_deep.py \
  --days 14 \
  --limit "$DAILY_LIMIT" \
  --min-quality "$MIN_QUALITY" \
  --site-url "$SITE_URL" \
  --hn-newest \
  --llm \
  --out "$TMP_DIR/deep.json"

echo "[2/3] Discovering wide-coverage startup funding rounds + geography metadata..."
python3 scripts/discover_funding_rounds.py \
  --days 7 \
  --llm \
  --edgar \
  --save-db \
  --site-url "$SITE_URL" \
  --stories-out "$TMP_DIR/funding.json"

echo "[3/3] Queuing combined batch for all-day balanced drip-feed (morning starter=${MORNING_PUBLISH_NOW})..."
node scripts/venture-import.mjs --publish-now "$MORNING_PUBLISH_NOW" "$TMP_DIR/deep.json" "$TMP_DIR/funding.json"
echo "Morning Venture News batch queued. Live server ingests within 30s and drips all day."
