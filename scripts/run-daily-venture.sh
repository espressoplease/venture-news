#!/usr/bin/env bash
# Daily Venture News discovery runner (suitable for cron or systemd timer).
# Runs both daily searches:
#   1. VC Opinions & Essays (avc.com, a16z, Sequoia, Tomasz Tunguz, etc.)
#   2. Startup Funding Rounds Deep Dive (cheap LLM + SQLite Funding Radar)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

cd "$ROOT"

echo "[1/3] Discovering daily VC opinions..."
python3 scripts/discover_vc_opinions.py --days 14 --limit 25 --llm --out "$TMP_DIR/opinions.json"

echo "[2/3] Discovering & enriching daily funding rounds..."
python3 scripts/discover_funding_rounds.py --days 7 --llm --save-db --stories-out "$TMP_DIR/funding.json"

echo "[3/3] Importing stories into Venture News..."
node scripts/venture-import.mjs --publish "$TMP_DIR/opinions.json" "$TMP_DIR/funding.json"
echo "Daily Venture News sync complete."
