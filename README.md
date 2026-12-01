# Venture News (`venturenews.fyi`)

Daily venture capital essays, partner memos, and an interactive visual startup funding tracker built on Sharc (SBCL/Arc) + a lightweight Python/SQLite funding service.

## Features
- **Dual-Track Daily Feed:**
  - **All:** Ranked blend of VC essays and startup funding news with inline `VC OPINION` and `FUNDING` badges and **no-login upvoting** (cookie-deduplicated).
  - **VC Opinions:** Curated partner blogs & newsletters (`Fred Wilson · AVC`, `Sequoia Capital`, `Tomasz Tunguz`, `Stratechery`, `Benedict Evans`, `Clouded Judgement`, `Not Boring`, `Hunter Walk`, `Newcomer`, `USV Blog`, `Elad Gil`, `Lenny's Newsletter`) with instant search and source filter chips.
  - **Funding Rounds:** Structured deal cards with company favicons, round stage/size, lead investors, descriptions, founders, website & press links, and `On graph →` focus.
- **Visual Funding Radar (`FUNDING RADAR`):**
  - Interactive SVG **Favicon Funding Graph** plotting company favicons on a logarithmic round-size Y-axis across dates with daily capital volume bars.
  - **Time travel:** Switch between `Today`, `5D`, `1W`, `1M`, `3M`, and `All`, and step backward/forward week-by-week (`← Prev` / `Next →` / `Latest`).
  - **Rich Company Dossiers:** Click any favicon or row to inspect company description, founders, lead & participating investors, valuation, website, news coverage, multi-round history, and browser-local `☆ Watch` list.
- **Native monetization ready:** Clean sponsor slots via `ads.arc` + `/advertise`.

## Running Locally

```bash
# 1. Start the Python/SQLite funding tracker service (loopback port 8767)
python3 scripts/venture_service.py --port 8767

# 2. Start the Sharc web server (port 8081)
SHARC_DAEMON=1 PORT=8081 VENTURE_DATA_PORT=8767 SITE_URL=http://localhost:8081 \
  sbcl --control-stack-size 16 --script boot.lisp news.arc
```

## Daily Cheap-Agent Discovery Pipelines

Set `GEMINI_API_KEY` (uses `gemini-2.5-flash-lite` by default) or `OPENAI_API_KEY` (uses `gpt-4o-mini`), then run:

```bash
./scripts/run-daily-venture.sh
```

This runs both daily searches automatically:
1. `scripts/discover_vc_opinions.py` — collects fresh VC blog essays & optionally filters/tags them via cheap LLM.
2. `scripts/discover_funding_rounds.py` — discovers funding news, extracts structured company/round/founder/investor dossiers + fetches homepage descriptions, and upserts into `arc/news/venture/venture.sqlite3`.
3. `scripts/venture-import.mjs` — imports and publishes fresh stories into Sharc's feed.

## Tests

```bash
./sharc test.arc
python3 -m unittest discover -s tests -v
node --check static/venture-explorer.js
```
