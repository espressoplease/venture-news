#!/usr/bin/env python3
"""Venture News funding tracker SQLite store & loopback JSON service.

Stores structured startup funding rounds, company descriptions, favicons,
founders, lead/participating investors, and news links. Served over loopback
HTTP for Sharc (`venture-feed.arc`) and updated via CLI `--import`.
"""
import argparse
import datetime
import hashlib
import json
import logging
import os
import re
import sqlite3
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("VENTURE_DATA_DIR", ROOT / "arc/news/venture"))
DB_PATH = DATA_DIR / "venture.sqlite3"
log = logging.getLogger("venture-service")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analytics_store import AnalyticsStore

ANALYTICS = AnalyticsStore(DATA_DIR / "analytics.sqlite3", "Venture News", ["venturenews.fyi"])

RANGE_DAYS = {
    "1d": 1,
    "5d": 5,
    "1w": 7,
    "1mo": 30,
    "3mo": 90,
    "all": 3650,
}


def now_ts() -> int:
    return int(time.time())


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").strip().lower()).strip("-")
    return s or "company"


def normalize_domain(url_or_domain: str) -> str:
    raw = (url_or_domain or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    try:
        host = urlparse(raw).hostname or ""
    except Exception:
        host = ""
    host = host.lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def favicon_for_domain(domain: str) -> str:
    d = normalize_domain(domain)
    if not d:
        return ""
    return f"https://www.google.com/s2/favicons?domain={quote(d)}&sz=128"


def stage_group(stage: str) -> str:
    s = (stage or "").strip().lower()
    if any(k in s for k in ("pre-seed", "preseed", "angel", "seed")):
        return "seed"
    if "series a" in s or s == "a":
        return "series-a"
    if "series b" in s or s == "b":
        return "series-b"
    return "growth"


def format_usd(amount) -> str:
    if amount is None:
        return "Undisclosed"
    try:
        val = float(amount)
    except (TypeError, ValueError):
        return "Undisclosed"
    if val <= 0:
        return "Undisclosed"
    if val >= 1_000_000_000:
        b = val / 1_000_000_000
        return f"${b:.2f}B".rstrip("0").rstrip(".") + ("B" if not f"{b:.2f}".rstrip("0").endswith("B") else "")
    if val >= 1_000_000:
        m = val / 1_000_000
        num = f"{m:.1f}".rstrip("0").rstrip(".")
        return f"${num}M"
    if val >= 1_000:
        k = val / 1_000
        num = f"{k:.0f}"
        return f"${num}K"
    return f"${val:.0f}"


def fmt_usd_clean(amount) -> str:
    if amount is None:
        return "Undisclosed"
    try:
        val = float(amount)
    except (TypeError, ValueError):
        return "Undisclosed"
    if val <= 0:
        return "Undisclosed"
    if val >= 1_000_000_000:
        num = f"{val / 1_000_000_000:.2f}".rstrip("0").rstrip(".")
        return f"${num}B"
    if val >= 1_000_000:
        num = f"{val / 1_000_000:.1f}".rstrip("0").rstrip(".")
        return f"${num}M"
    if val >= 1_000:
        return f"${val / 1_000:.0f}K"
    return f"${val:.0f}"


def parse_amount_usd(raw) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw) if raw > 0 else None
    s = str(raw).strip().replace(",", "")
    m = re.search(r"\$?\s*(\d+(?:\.\d+)?)\s*(b|bn|billion|m|mn|million|k|thousand)?", s, re.I)
    if not m:
        return None
    num = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if unit in ("b", "bn", "billion"):
        return num * 1_000_000_000
    if unit in ("m", "mn", "million"):
        return num * 1_000_000
    if unit in ("k", "thousand"):
        return num * 1_000
    return num


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    init_schema(conn)
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS companies (
            slug TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            domain TEXT NOT NULL DEFAULT '',
            website TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            short_description TEXT NOT NULL DEFAULT '',
            sector TEXT NOT NULL DEFAULT 'AI & Software',
            hq TEXT NOT NULL DEFAULT '',
            founded_year INTEGER,
            favicon_url TEXT NOT NULL DEFAULT '',
            updated_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS funding_rounds (
            id TEXT PRIMARY KEY,
            company_slug TEXT NOT NULL REFERENCES companies(slug),
            announced_date TEXT NOT NULL,
            amount_usd REAL,
            amount_display TEXT NOT NULL,
            stage TEXT NOT NULL,
            stage_group TEXT NOT NULL,
            valuation_usd REAL,
            valuation_display TEXT NOT NULL DEFAULT '',
            lead_investors_json TEXT NOT NULL DEFAULT '[]',
            investors_json TEXT NOT NULL DEFAULT '[]',
            founders_json TEXT NOT NULL DEFAULT '[]',
            summary TEXT NOT NULL DEFAULT '',
            news_links_json TEXT NOT NULL DEFAULT '[]',
            source TEXT NOT NULL DEFAULT '',
            created_at INTEGER NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_rounds_date ON funding_rounds(announced_date DESC);
        CREATE INDEX IF NOT EXISTS idx_rounds_company ON funding_rounds(company_slug);
        CREATE INDEX IF NOT EXISTS idx_rounds_stage ON funding_rounds(stage_group);

        CREATE TABLE IF NOT EXISTS people (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT '',
            org TEXT NOT NULL DEFAULT '',
            kind TEXT NOT NULL DEFAULT 'founder',
            company_slug TEXT NOT NULL REFERENCES companies(slug),
            round_id TEXT REFERENCES funding_rounds(id),
            url TEXT NOT NULL DEFAULT ''
        );

        CREATE INDEX IF NOT EXISTS idx_people_company ON people(company_slug);
        CREATE INDEX IF NOT EXISTS idx_people_name ON people(name);

        CREATE TABLE IF NOT EXISTS vc_profiles (
            slug TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            aliases_json TEXT NOT NULL DEFAULT '[]',
            website TEXT NOT NULL DEFAULT '',
            hq TEXT NOT NULL DEFAULT '',
            offices_json TEXT NOT NULL DEFAULT '[]',
            region TEXT NOT NULL DEFAULT 'US',
            tier TEXT NOT NULL DEFAULT 'VC',
            thesis TEXT NOT NULL DEFAULT '',
            focus_stages_json TEXT NOT NULL DEFAULT '[]',
            focus_sectors_json TEXT NOT NULL DEFAULT '[]',
            aum_display TEXT NOT NULL DEFAULT '',
            founded_year INTEGER,
            enriched_at INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    cols = {r[1] for r in conn.execute("PRAGMA table_info(companies)").fetchall()}
    if "short_description" not in cols:
        conn.execute("ALTER TABLE companies ADD COLUMN short_description TEXT NOT NULL DEFAULT ''")
    vcols = {r[1] for r in conn.execute("PRAGMA table_info(vc_profiles)").fetchall()}
    if vcols and "offices_json" not in vcols:
        conn.execute("ALTER TABLE vc_profiles ADD COLUMN offices_json TEXT NOT NULL DEFAULT '[]'")


def clean_short_description(text: str, max_len: int = 44) -> str:
    s = re.sub(r"\s+", " ", (text or "").strip())
    if not s or re.search(r"(SEC EDGAR|\bForm D\b|\bdomain\s+is\s+for\s+sale\b|\bfor\s+sale\s+on\b|\bparked\s+domain\b|403 forbidden|just a moment)", s, re.I):
        return ""
    s = re.sub(r"^(?:And|That|Which)\s+", "", s, flags=re.I)
    s = s.rstrip(". ;,:-")
    if len(s) > max_len:
        cut = s[:max_len]
        for sep in (" — ", " - ", "; ", ", "):
            idx = cut.rfind(sep)
            if idx >= 18:
                cut = cut[:idx]
                break
        else:
            if " " in cut:
                cut = cut.rsplit(" ", 1)[0]
        s = cut.rstrip(". ;,:-")
    dangling = {"a", "an", "the", "to", "of", "in", "for", "with", "and", "or", "by", "on", "from", "that", "which", "as", "at", "into", "across", "via", "using", "their", "its"}
    parts = s.split()
    while len(parts) > 2 and parts[-1].lower().rstrip(",;:") in dangling:
        parts.pop()
    s = " ".join(parts).rstrip(". ;,:-")
    if s:
        s = s[0].upper() + s[1:]
    return s


def distill_short_description(name: str, description: str) -> str:
    s = re.sub(r"\s+", " ", (description or "").strip())
    if not s or re.search(r"(SEC EDGAR|\bForm D\b|startup based in|is a .* startup\.$|is an .* startup\.$|has raised \$)", s, re.I):
        return ""
    first = re.split(r"(?<=[.!?])\s+", s, maxsplit=1)[0].strip()
    if name:
        esc_name = re.escape(name.strip())
        first = re.sub(rf"^{esc_name},?\s+(?:a|an|the)?\s*[A-Z][a-zA-Z\s-]{{0,24}}-based\s+(?:startup|company|firm|maker|studio|lab)\s+(?:that\s+|which\s+)?(?:producing|building|developing|making|providing|offering|creating|operating|designing)\s+", "", first, flags=re.I)
        first = re.sub(rf"^{esc_name}(?:\s+(?:Inc\.?|Corp\.?|Ltd\.?|LLC|AI|Labs|Bio|Technologies))?\s+(?:is\s+(?:a|an|the)\s+|provides?\s+|develops?\s+|builds?\s+|operates?\s+|creates?\s+|offers?\s+|delivers?\s+|designs?\s+(?:and\s+manufactures?\s+)?|manufactures?\s+|uses?\s+|combines?\s+|turns?\s+)", "", first, flags=re.I)
    first = re.sub(r"^(?:Provides?|Develops?|Builds?|Operates?|Creates?|Offers?|Delivers?|Designs?(?:\s+and\s+manufactures?)?|Manufactures?|Producing|Making|A|An|The)\s+", "", first, flags=re.I)
    first = re.sub(r"^(?:[A-Z][a-z]+-based\s+)?(?:(?:AI-native|AI-powered|US|UK|Israeli|Indian|French|German|Japanese|Brazilian|Chilean|British|European|Canadian|Singaporean|Australian|Swedish|Dutch|Swiss|Korean|Chinese|Italian|Spanish|global|clinical-stage|biotech|biotechnology|medical technology|defense technology|industrial technology|fintech|cybersecurity|software|hardware|robotics|clean energy|climate tech|space|semiconductor|developer tools?|consumer|enterprise|digital|cloud|mobile)\s+){0,4}(?:startup|company|platform|firm|studio|lab|maker|provider)\s+(?:that\s+|which\s+)?(?:develops?|builds?|provides?|operates?|creates?|offers?|designs?|manufactures?|delivers?|converts?|finances?|combines?|uses?|producing|developing|building|providing|operating|creating|offering|designing|manufacturing|delivering|focused on|specializing in)\s+", "", first, flags=re.I)
    first = re.sub(r"^(?:a|an|the)\s+", "", first, flags=re.I)
    if first:
        first = first[0].upper() + first[1:]
    return clean_short_description(first)


def make_round_id(company_slug: str, announced_date: str, stage: str) -> str:
    raw = f"{company_slug}|{announced_date}|{(stage or '').strip().lower()}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _days_apart(d1: str, d2: str) -> int:
    try:
        a = datetime.date.fromisoformat((d1 or "")[:10])
        b = datetime.date.fromisoformat((d2 or "")[:10])
        return abs((a - b).days)
    except Exception:
        return 999


def _sort_news_links(links: list[dict]) -> list[dict]:
    def key(nl: dict) -> tuple[int, str]:
        u = (nl.get("url") or "").lower()
        is_gnews = 1 if "news.google.com" in u else 0
        return (is_gnews, nl.get("date") or "")
    return sorted(links, key=key)


def upsert_round(conn: sqlite3.Connection, item: dict) -> dict:
    name = (item.get("company") or item.get("name") or "").strip()
    if not name:
        raise ValueError("Round entry missing company name")
    slug = slugify(item.get("slug") or name)
    announced_date = (item.get("announced_date") or item.get("announcedDate") or datetime.date.today().isoformat()).strip()[:10]
    raw_amt = item.get("amount_usd")
    if raw_amt is None:
        raw_amt = item.get("amountUsd")
    if raw_amt is None or raw_amt == "":
        raw_amt = item.get("amount") or item.get("amount_display") or item.get("amountDisplay")
    amount_usd = parse_amount_usd(raw_amt)

    # Cross-run entity reconciliation: match existing company by slug or brand stem + similar round amount
    existing_co = conn.execute("SELECT * FROM companies WHERE slug = ?", (slug,)).fetchone()
    if not existing_co and amount_usd:
        candidates = conn.execute(
            """
            SELECT c.*, r.amount_usd AS r_amt, r.announced_date AS r_date
            FROM companies c
            JOIN funding_rounds r ON r.company_slug = c.slug
            WHERE r.amount_usd IS NOT NULL
            """
        ).fetchall()
        s_parts = [p for p in slug.split("-") if p and p not in ("ai", "io", "hq", "inc", "labs", "tech", "technologies", "security", "bio", "health", "robotics", "systems")]
        s_stem = s_parts[0] if s_parts else slug
        for cand in candidates:
            if _days_apart(announced_date, cand["r_date"]) > 30:
                continue
            r_amt = float(cand["r_amt"] or 0)
            if r_amt <= 0 or abs(r_amt - float(amount_usd)) / max(r_amt, float(amount_usd)) > 0.15:
                continue
            c_slug = cand["slug"]
            c_parts = [p for p in c_slug.split("-") if p and p not in ("ai", "io", "hq", "inc", "labs", "tech", "technologies", "security", "bio", "health", "robotics", "systems")]
            c_stem = c_parts[0] if c_parts else c_slug
            if len(s_stem) >= 4 and (s_stem == c_stem or slug.startswith(c_slug + "-") or c_slug.startswith(slug + "-")):
                slug = c_slug
                existing_co = conn.execute("SELECT * FROM companies WHERE slug = ?", (slug,)).fetchone()
                if existing_co and len(existing_co["name"]) <= len(name):
                    name = existing_co["name"]
                break

    website = (item.get("website") or "").strip()
    domain = normalize_domain(item.get("domain") or website)
    if domain and not website:
        website = f"https://{domain}"
    favicon = (item.get("favicon_url") or item.get("faviconUrl") or "").strip() or favicon_for_domain(domain)
    description = (item.get("description") or "").strip()
    if re.search(r"(for sale|spaceship|godaddy|sedo|dan\.com|afternic|parked|buy this domain|hugedomains|403 forbidden|just a moment|access denied|attention required|page not found)", description, re.I):
        description = ""
    short_desc_raw = (item.get("short_description") or item.get("shortDescription") or item.get("tagline") or "").strip()
    short_description = clean_short_description(short_desc_raw) or distill_short_description(name, description)
    sector = (item.get("sector") or "AI & Software").strip()
    hq = (item.get("hq") or "").strip()
    founded = item.get("founded_year") or item.get("foundedYear")
    ts = now_ts()

    if existing_co:
        # Preserve richer curated company fields when incoming data is sparse/generic
        keep_desc = existing_co["description"] or ""
        next_desc = description if (description and (not keep_desc or (len(description) > len(keep_desc) and "raises $" not in description.lower()))) else keep_desc
        keep_short = (existing_co["short_description"] if "short_description" in existing_co.keys() else "") or ""
        next_short = clean_short_description(short_desc_raw) or keep_short or distill_short_description(name, next_desc)
        keep_sector = existing_co["sector"] or "AI & Software"
        next_sector = sector if (sector and (keep_sector == "AI & Software" or sector != "AI & Software")) else keep_sector
        conn.execute(
            """
            UPDATE companies
            SET name = CASE WHEN length(?) > 0 AND length(?) <= length(name) THEN ? ELSE name END,
                domain = CASE WHEN ? != '' THEN ? ELSE domain END,
                website = CASE WHEN ? != '' THEN ? ELSE website END,
                description = ?,
                short_description = ?,
                sector = ?,
                hq = CASE WHEN ? != '' AND (hq = '' OR hq IN ('Europe','United States','India','Asia-Pacific','Middle East & Africa')) THEN ? ELSE hq END,
                founded_year = COALESCE(?, founded_year),
                favicon_url = CASE WHEN ? != '' THEN ? ELSE favicon_url END,
                updated_at = ?
            WHERE slug = ?
            """,
            (
                name, name, name,
                domain, domain,
                website, website,
                next_desc,
                next_short,
                next_sector,
                hq, hq,
                founded,
                favicon, favicon,
                ts,
                slug,
            ),
        )
    else:
        conn.execute(
            """
            INSERT INTO companies (slug, name, domain, website, description, short_description, sector, hq, founded_year, favicon_url, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (slug, name, domain, website, description, short_description, sector, hq, founded, favicon, ts),
        )

    stage = (item.get("stage") or "Seed").strip()
    sgroup = stage_group(stage)
    amount_display = (item.get("amount_display") or item.get("amountDisplay") or "").strip() or fmt_usd_clean(amount_usd)
    val_usd = parse_amount_usd(item.get("valuation_usd") if item.get("valuation_usd") is not None else item.get("valuationUsd", item.get("valuation")))
    val_display = (item.get("valuation_display") or item.get("valuationDisplay") or "").strip() or (fmt_usd_clean(val_usd) if val_usd else "")

    leads = [str(x).strip() for x in (item.get("lead_investors") or item.get("leadInvestors") or []) if str(x).strip()]
    investors = [str(x).strip() for x in (item.get("investors") or []) if str(x).strip()]
    for lead in leads:
        if lead not in investors:
            investors.insert(0, lead)

    raw_founders = item.get("founders") or []
    founders = []
    for f in raw_founders:
        if isinstance(f, str) and f.strip():
            founders.append({"name": f.strip(), "role": "Founder"})
        elif isinstance(f, dict) and str(f.get("name") or "").strip():
            founders.append({"name": str(f["name"]).strip(), "role": str(f.get("role") or "Founder").strip()})

    raw_links = item.get("news_links") or item.get("newsLinks") or []
    news_links = []
    seen_urls = set()
    for link in raw_links:
        if isinstance(link, str) and link.strip():
            u = link.strip()
            if u not in seen_urls:
                seen_urls.add(u)
                news_links.append({"title": f"{name} raises {amount_display} {stage}", "url": u, "source": normalize_domain(u), "date": announced_date})
        elif isinstance(link, dict) and str(link.get("url") or "").strip():
            u = str(link["url"]).strip()
            if u not in seen_urls:
                seen_urls.add(u)
                news_links.append({
                    "title": str(link.get("title") or f"{name} raises {amount_display} {stage}").strip(),
                    "url": u,
                    "source": str(link.get("source") or normalize_domain(u)).strip(),
                    "date": str(link.get("date") or announced_date).strip()[:10],
                })

    summary = (item.get("summary") or "").strip()
    source = (item.get("source") or (news_links[0]["source"] if news_links else "")).strip()
    round_id = (item.get("id") or "").strip()

    # Reuse existing round for the same company within +-45 days so multi-day coverage merges into ONE round
    existing_round = None
    if round_id:
        existing_round = conn.execute(
            "SELECT id, announced_date, amount_usd, stage, news_links_json, investors_json, lead_investors_json, founders_json, summary FROM funding_rounds WHERE id = ?",
            (round_id,),
        ).fetchone()
    if not existing_round:
        prev_rows = conn.execute(
            "SELECT id, announced_date, amount_usd, stage, news_links_json, investors_json, lead_investors_json, founders_json, summary FROM funding_rounds WHERE company_slug = ? ORDER BY announced_date DESC",
            (slug,),
        ).fetchall()
        for pr in prev_rows:
            d_gap = _days_apart(announced_date, pr["announced_date"])
            if d_gap <= 45 or (d_gap <= 120 and stage_group(pr["stage"] or "") == sgroup):
                existing_round = pr
                round_id = pr["id"]
                break
    if not round_id:
        round_id = make_round_id(slug, announced_date, stage)

    if existing_round:
        # Merge news links & investors idempotently without losing earlier links
        prev_links = json.loads(existing_round["news_links_json"] or "[]")
        for pl in prev_links:
            u = pl.get("url")
            if u and u not in seen_urls:
                seen_urls.add(u)
                news_links.append(pl)
        news_links = _sort_news_links(news_links)
        prev_inv = json.loads(existing_round["investors_json"] or "[]")
        for inv in prev_inv:
            if inv not in investors:
                investors.append(inv)
        prev_leads = json.loads(existing_round["lead_investors_json"] or "[]")
        for pl in prev_leads:
            if pl and pl not in leads:
                leads.append(pl)
        for ld in leads:
            if ld and ld not in investors:
                investors.insert(0, ld)
        if not founders:
            founders = json.loads(existing_round["founders_json"] or "[]")
        if not summary:
            summary = existing_round["summary"] or ""
    else:
        news_links = _sort_news_links(news_links)

    conn.execute(
        """
        INSERT INTO funding_rounds (
            id, company_slug, announced_date, amount_usd, amount_display,
            stage, stage_group, valuation_usd, valuation_display,
            lead_investors_json, investors_json, founders_json,
            summary, news_links_json, source, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            announced_date = excluded.announced_date,
            amount_usd = COALESCE(excluded.amount_usd, funding_rounds.amount_usd),
            amount_display = CASE WHEN excluded.amount_display != 'Undisclosed' THEN excluded.amount_display ELSE funding_rounds.amount_display END,
            stage = excluded.stage,
            stage_group = excluded.stage_group,
            valuation_usd = COALESCE(excluded.valuation_usd, funding_rounds.valuation_usd),
            valuation_display = CASE WHEN excluded.valuation_display != '' THEN excluded.valuation_display ELSE funding_rounds.valuation_display END,
            lead_investors_json = excluded.lead_investors_json,
            investors_json = excluded.investors_json,
            founders_json = excluded.founders_json,
            summary = CASE WHEN excluded.summary != '' THEN excluded.summary ELSE funding_rounds.summary END,
            news_links_json = excluded.news_links_json,
            source = CASE WHEN excluded.source != '' THEN excluded.source ELSE funding_rounds.source END
        """,
        (
            round_id, slug, announced_date, amount_usd, amount_display,
            stage, sgroup, val_usd, val_display,
            json.dumps(leads), json.dumps(investors), json.dumps(founders),
            summary, json.dumps(news_links), source, ts,
        ),
    )

    # Index founders & lead investors in people table for person/investor search
    for f in founders:
        pid = hashlib.sha1(f"founder|{slug}|{f['name'].lower()}".encode("utf-8")).hexdigest()[:16]
        conn.execute(
            """
            INSERT INTO people (id, name, role, org, kind, company_slug, round_id, url)
            VALUES (?, ?, ?, ?, 'founder', ?, ?, '')
            ON CONFLICT(id) DO UPDATE SET role = excluded.role, round_id = excluded.round_id
            """,
            (pid, f["name"], f.get("role") or "Founder", name, slug, round_id),
        )
    for inv in leads:
        pid = hashlib.sha1(f"investor|{slug}|{round_id}|{inv.lower()}".encode("utf-8")).hexdigest()[:16]
        conn.execute(
            """
            INSERT INTO people (id, name, role, org, kind, company_slug, round_id, url)
            VALUES (?, ?, 'Lead Investor', ?, 'investor', ?, ?, '')
            ON CONFLICT(id) DO NOTHING
            """,
            (pid, inv, inv, slug, round_id),
        )

    return {"id": round_id, "slug": slug, "company": name, "amountDisplay": amount_display, "stage": stage}


def import_rounds_list(items: list[dict], db_path: Path = DB_PATH) -> dict:
    conn = connect(db_path)
    results = []
    try:
        for item in items:
            results.append(upsert_round(conn, item))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "imported": len(results), "rounds": results}


def upsert_vc_profile(conn: sqlite3.Connection, vc: dict) -> dict:
    name = str(vc.get("name") or "").strip()
    if not name:
        raise ValueError("VC profile missing name")
    slug = slugify(vc.get("slug") or name)
    aliases = [str(x).strip() for x in (vc.get("aliases") or []) if str(x).strip()]
    if name not in aliases:
        aliases.insert(0, name)
    website = str(vc.get("website") or "").strip()
    hq = str(vc.get("hq") or "").strip()
    offices = vc.get("offices") or []
    region = str(vc.get("region") or normalize_region(hq) or "US").strip()
    tier = str(vc.get("tier") or "VC").strip()
    thesis = str(vc.get("thesis") or "").strip()
    focus_stages = [str(x).strip() for x in (vc.get("focus_stages") or vc.get("focusStages") or []) if str(x).strip()]
    focus_sectors = [str(x).strip() for x in (vc.get("focus_sectors") or vc.get("focusSectors") or []) if str(x).strip()]
    aum_display = str(vc.get("aum_display") or vc.get("aumDisplay") or "").strip()
    founded_year = vc.get("founded_year") or vc.get("foundedYear")
    ts = now_ts()
    conn.execute(
        """
        INSERT INTO vc_profiles (
            slug, name, aliases_json, website, hq, offices_json, region, tier, thesis,
            focus_stages_json, focus_sectors_json, aum_display, founded_year, enriched_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(slug) DO UPDATE SET
            name = excluded.name,
            aliases_json = excluded.aliases_json,
            website = CASE WHEN excluded.website != '' THEN excluded.website ELSE vc_profiles.website END,
            hq = CASE WHEN excluded.hq != '' THEN excluded.hq ELSE vc_profiles.hq END,
            offices_json = CASE WHEN excluded.offices_json != '[]' THEN excluded.offices_json ELSE vc_profiles.offices_json END,
            region = CASE WHEN excluded.region != '' THEN excluded.region ELSE vc_profiles.region END,
            tier = CASE WHEN excluded.tier != '' THEN excluded.tier ELSE vc_profiles.tier END,
            thesis = CASE WHEN excluded.thesis != '' THEN excluded.thesis ELSE vc_profiles.thesis END,
            focus_stages_json = CASE WHEN excluded.focus_stages_json != '[]' THEN excluded.focus_stages_json ELSE vc_profiles.focus_stages_json END,
            focus_sectors_json = CASE WHEN excluded.focus_sectors_json != '[]' THEN excluded.focus_sectors_json ELSE vc_profiles.focus_sectors_json END,
            aum_display = CASE WHEN excluded.aum_display != '' THEN excluded.aum_display ELSE vc_profiles.aum_display END,
            founded_year = COALESCE(excluded.founded_year, vc_profiles.founded_year),
            enriched_at = excluded.enriched_at
        """,
        (
            slug, name, json.dumps(aliases), website, hq, json.dumps(offices), region, tier, thesis,
            json.dumps(focus_stages), json.dumps(focus_sectors), aum_display, founded_year, ts,
        ),
    )
    return {"slug": slug, "name": name}


def import_vc_bundle(bundle: dict, db_path: Path = DB_PATH) -> dict:
    """Import one VC profile (or list of bundles) + all verified multi-round portfolio companies."""
    bundles = bundle if isinstance(bundle, list) else (bundle.get("vcs") if isinstance(bundle, dict) and "vcs" in bundle else [bundle])
    conn = connect(db_path)
    vc_out = []
    rounds_out = []
    try:
        for b in bundles:
            if not isinstance(b, dict):
                continue
            vc_meta = b.get("vc") or b
            if vc_meta.get("name"):
                vc_out.append(upsert_vc_profile(conn, vc_meta))
            for comp in (b.get("companies") or []):
                if not isinstance(comp, dict):
                    continue
                base_meta = {k: v for k, v in comp.items() if k != "rounds"}
                for rnd in (comp.get("rounds") or []):
                    if not isinstance(rnd, dict):
                        continue
                    merged = {**base_meta, **rnd}
                    rounds_out.append(upsert_round(conn, merged))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "vcs": vc_out, "rounds_imported": len(rounds_out), "companies": len({r["slug"] for r in rounds_out})}


def format_window_label(start_d: datetime.date, end_d: datetime.date, range_key: str) -> str:
    if range_key == "all":
        return "All tracked rounds"
    if start_d == end_d:
        return start_d.strftime("%b %-d, %Y") if sys.platform != "win32" else start_d.strftime("%b %d, %Y")
    if start_d.year == end_d.year:
        if start_d.month == end_d.month:
            return f"{start_d.strftime('%b')} {start_d.day}–{end_d.day}, {end_d.year}"
        return f"{start_d.strftime('%b')} {start_d.day} – {end_d.strftime('%b')} {end_d.day}, {end_d.year}"
    return f"{start_d.strftime('%b')} {start_d.day}, {start_d.year} – {end_d.strftime('%b')} {end_d.day}, {end_d.year}"


def normalize_region(hq: str) -> str:
    """Map an HQ city/state/country string to a clean canonical Venture News geography region."""
    s = (hq or "").strip().lower()
    if not s:
        return ""
    if any(k in s for k in (
        "san francisco", "palo alto", "mountain view", "menlo park", "sunnyvale",
        "redwood city", "san mateo", "berkeley", "oakland", "san jose", "cupertino",
        "santa clara", "bay area", "silicon valley",
    )):
        return "US — Bay Area"
    if any(k in s for k in ("new york", "nyc", "brooklyn", "manhattan")):
        return "US — NYC"
    if any(k in s for k in (
        "london", "cambridge, uk", "oxford", "manchester", "edinburgh", "bristol",
        "united kingdom", ", uk", "britain", "england", "scotland",
    )):
        return "UK"
    if any(k in s for k in ("tel aviv", "jerusalem", "herzliya", "haifa", "israel")):
        return "Israel"
    if any(k in s for k in (
        "bengaluru", "bangalore", "mumbai", "delhi", "new delhi", "gurugram",
        "gurgaon", "hyderabad", "chennai", "pune", "noida", "india",
    )):
        return "India"
    if any(k in s for k in (
        "paris", "berlin", "munich", "zurich", "stockholm", "amsterdam", "dublin",
        "madrid", "barcelona", "milan", "lisbon", "helsinki", "copenhagen", "oslo",
        "warsaw", "prague", "vienna", "brussels", "tallinn", "france", "germany",
        "switzerland", "sweden", "netherlands", "ireland", "spain", "italy",
        "portugal", "finland", "denmark", "norway", "poland", "estonia", "slovenia",
        "ljubljana", "austria", "belgium", "czech", "greece", "hungary", "romania",
        "croatia", "slovakia", "lithuania", "latvia", "luxembourg", "europe",
    )):
        return "Europe"
    if any(k in s for k in (
        "singapore", "tokyo", "seoul", "sydney", "melbourne", "hong kong",
        "shanghai", "beijing", "shenzhen", "jakarta", "taipei", "auckland",
        "japan", "korea", "australia", "china", "vietnam", "indonesia", "asia",
    )):
        return "Asia-Pacific"
    if any(k in s for k in ("toronto", "vancouver", "montreal", "waterloo", "ottawa", "canada")):
        return "Canada"
    if any(k in s for k in (
        "sao paulo", "são paulo", "mexico city", "bogota", "bogotá", "buenos aires",
        "santiago", "brazil", "mexico", "colombia", "argentina", "chile", "latam",
    )):
        return "LATAM"
    if any(k in s for k in (
        "dubai", "abu dhabi", "riyadh", "cairo", "lagos", "nairobi", "cape town",
        "johannesburg", "uae", "saudi", "egypt", "nigeria", "kenya", "africa",
    )):
        return "Middle East & Africa"
    if any(k in s for k in (
        "boston", "cambridge, ma", "austin", "seattle", "los angeles", "san diego",
        "chicago", "miami", "denver", "boulder", "atlanta", "washington", "dallas",
        "houston", "philadelphia", "pittsburgh", "portland", "salt lake", "phoenix",
        "united states", "usa", ", us", ", ca", ", tx", ", ma", ", wa", ", ny",
        ", co", ", fl", ", il", ", pa", ", ga", ", va", ", nc", ", ut", ", az",
    )):
        return "US — Other"
    return "Global"


def region_slug(region: str) -> str:
    return slugify(region or "")


def row_to_round_payload(row: sqlite3.Row, history_counts: dict[str, int]) -> dict:
    return {
        "id": row["id"],
        "companySlug": row["company_slug"],
        "announcedDate": row["announced_date"],
        "amountUsd": row["amount_usd"],
        "amountDisplay": row["amount_display"],
        "stage": row["stage"],
        "stageGroup": row["stage_group"],
        "valuationUsd": row["valuation_usd"],
        "valuationDisplay": row["valuation_display"] or "",
        "leadInvestors": json.loads(row["lead_investors_json"] or "[]"),
        "investors": json.loads(row["investors_json"] or "[]"),
        "founders": json.loads(row["founders_json"] or "[]"),
        "summary": row["summary"] or "",
        "newsLinks": json.loads(row["news_links_json"] or "[]"),
        "source": row["source"] or "",
        "historyCount": history_counts.get(row["company_slug"], 1),
        "company": {
            "slug": row["company_slug"],
            "name": row["company_name"],
            "domain": row["domain"],
            "website": row["website"],
            "description": row["description"],
            "shortDescription": (row["short_description"] if "short_description" in row.keys() and row["short_description"] else distill_short_description(row["company_name"], row["description"])),
            "sector": row["sector"],
            "hq": row["hq"],
            "region": normalize_region(row["hq"]),
            "foundedYear": row["founded_year"],
            "faviconUrl": row["favicon_url"] or favicon_for_domain(row["domain"]),
        },
    }


def query_rounds(
    range_key: str = "1w",
    offset: int = 0,
    stage: str = "all",
    query: str = "",
    anchor_str: str = "",
    db_path: Path = DB_PATH,
) -> dict:
    range_key = range_key if range_key in RANGE_DAYS else "1w"
    offset = max(0, int(offset or 0))
    stage = (stage or "all").strip().lower()
    query_norm = (query or "").strip().lower()

    conn = connect(db_path)
    try:
        bounds = conn.execute("SELECT MIN(announced_date) AS earliest, MAX(announced_date) AS latest, COUNT(*) AS total FROM funding_rounds").fetchone()
        today = datetime.date.today()
        if anchor_str:
            try:
                anchor = datetime.date.fromisoformat(anchor_str[:10])
            except ValueError:
                anchor = today
        else:
            anchor = today

        span = RANGE_DAYS[range_key]
        if range_key == "all":
            start_d = datetime.date.fromisoformat(bounds["earliest"]) if bounds and bounds["earliest"] else (anchor - datetime.timedelta(days=89))
            end_d = anchor
        else:
            end_d = anchor - datetime.timedelta(days=offset * span)
            start_d = end_d - datetime.timedelta(days=span - 1)

        start_iso = start_d.isoformat()
        end_iso = end_d.isoformat()

        hist_rows = conn.execute("SELECT company_slug, COUNT(*) AS cnt FROM funding_rounds GROUP BY company_slug").fetchall()
        history_counts = {r["company_slug"]: r["cnt"] for r in hist_rows}

        sql = """
            SELECT r.*,
                   c.name AS company_name, c.domain, c.website, c.description,
                   c.short_description, c.sector, c.hq, c.founded_year, c.favicon_url
            FROM funding_rounds r
            JOIN companies c ON c.slug = r.company_slug
            WHERE r.announced_date >= ? AND r.announced_date <= ?
            ORDER BY r.announced_date DESC, COALESCE(r.amount_usd, 0) DESC, c.name ASC
        """
        rows = conn.execute(sql, (start_iso, end_iso)).fetchall()

        stage_counts = {"seed": 0, "series-a": 0, "series-b": 0, "growth": 0}
        all_window_rounds = [row_to_round_payload(r, history_counts) for r in rows]
        for r in all_window_rounds:
            sg = r["stageGroup"]
            if sg in stage_counts:
                stage_counts[sg] += 1

        filtered = []
        for r in all_window_rounds:
            if stage != "all" and r["stageGroup"] != stage:
                continue
            if query_norm:
                haystack = " ".join([
                    r["company"]["name"],
                    r["company"]["domain"],
                    r["company"]["description"],
                    r["company"].get("shortDescription", ""),
                    r["company"]["sector"],
                    r["company"]["hq"],
                    r["company"]["region"],
                    r["stage"],
                    r["summary"],
                    " ".join(r["investors"]),
                    " ".join(f.get("name", "") for f in r["founders"]),
                ]).lower()
                if query_norm not in haystack:
                    continue
            filtered.append(r)

        total_usd = sum(r["amountUsd"] or 0 for r in filtered)
        company_slugs = {r["companySlug"] for r in filtered}

        # Build daily totals across the full window for background chart bars
        daily_map: dict[str, dict] = {}
        day_cursor = start_d
        max_days = min(span, 120) if range_key != "all" else max(1, min((end_d - start_d).days + 1, 120))
        if range_key == "all" and (end_d - start_d).days + 1 > 120:
            day_cursor = end_d - datetime.timedelta(days=119)
        for _ in range(max_days):
            iso = day_cursor.isoformat()
            daily_map[iso] = {"date": iso, "totalUsd": 0.0, "count": 0}
            day_cursor += datetime.timedelta(days=1)
        for r in filtered:
            d = r["announcedDate"]
            if d in daily_map:
                daily_map[d]["totalUsd"] += r["amountUsd"] or 0.0
                daily_map[d]["count"] += 1

        earliest_iso = bounds["earliest"] if bounds else None
        has_prev = bool(range_key != "all" and earliest_iso and earliest_iso < start_iso)
        has_next = bool(range_key != "all" and offset > 0)

        return {
            "ok": True,
            "range": range_key,
            "offset": offset,
            "startDate": start_iso,
            "endDate": end_iso,
            "windowLabel": format_window_label(start_d, end_d, range_key),
            "hasPrev": has_prev,
            "hasNext": has_next,
            "totalUsd": total_usd,
            "totalDisplay": fmt_usd_clean(total_usd) if total_usd > 0 else "$0",
            "roundCount": len(filtered),
            "companyCount": len(company_slugs),
            "stageCounts": stage_counts,
            "dailyTotals": list(daily_map.values()),
            "rounds": filtered,
            "totalTrackedRounds": bounds["total"] if bounds else 0,
            "latestDate": bounds["latest"] if bounds else None,
        }
    finally:
        conn.close()


def query_company(slug: str, db_path: Path = DB_PATH) -> dict:
    slug = slugify(slug)
    conn = connect(db_path)
    try:
        co = conn.execute("SELECT * FROM companies WHERE slug = ?", (slug,)).fetchone()
        if not co:
            return {"ok": False, "error": "Company not found"}
        rows = conn.execute(
            """
            SELECT r.*,
                   c.name AS company_name, c.domain, c.website, c.description,
                   c.short_description, c.sector, c.hq, c.founded_year, c.favicon_url
            FROM funding_rounds r
            JOIN companies c ON c.slug = r.company_slug
            WHERE r.company_slug = ?
            ORDER BY r.announced_date DESC
            """,
            (slug,),
        ).fetchall()
        hist = {slug: len(rows)}
        rounds = [row_to_round_payload(r, hist) for r in rows]
        total_raised = sum(r["amountUsd"] or 0 for r in rounds)
        return {
            "ok": True,
            "company": {
                "slug": co["slug"],
                "name": co["name"],
                "domain": co["domain"],
                "website": co["website"],
                "description": co["description"],
                "shortDescription": (co["short_description"] if "short_description" in co.keys() and co["short_description"] else distill_short_description(co["name"], co["description"])),
                "sector": co["sector"],
                "hq": co["hq"],
                "region": normalize_region(co["hq"]),
                "foundedYear": co["founded_year"],
                "faviconUrl": co["favicon_url"] or favicon_for_domain(co["domain"]),
                "totalRaisedUsd": total_raised,
                "totalRaisedDisplay": fmt_usd_clean(total_raised) if total_raised > 0 else "Undisclosed",
            },
            "rounds": rounds,
        }
    finally:
        conn.close()


def query_health(db_path: Path = DB_PATH) -> dict:
    conn = connect(db_path)
    try:
        co = conn.execute("SELECT COUNT(*) AS n FROM companies").fetchone()["n"]
        rd = conn.execute("SELECT COUNT(*) AS n, MIN(announced_date) AS earliest, MAX(announced_date) AS latest FROM funding_rounds").fetchone()
        pp = conn.execute("SELECT COUNT(*) AS n FROM people").fetchone()["n"]
        return {
            "ok": True,
            "companies": co,
            "rounds": rd["n"],
            "people": pp,
            "earliestDate": rd["earliest"],
            "latestDate": rd["latest"],
        }
    finally:
        conn.close()


from seo_pages import VentureSEO, slugify as seo_slugify, submit_indexnow

SEO = VentureSEO(lambda: connect(DB_PATH))


class VentureHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        log.info(fmt, *args)

    def send_json(self, status: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_raw(self, status: int, content_type: str, text, cache_sec: int = 120):
        body = text if isinstance(text, (bytes, bytearray)) else str(text).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", f"public, max-age={cache_sec}" if status == 200 else "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        parsed = urlparse(self.path)
        q = parse_qs(parsed.query)
        try:
            if parsed.path == "/venture-rounds":
                rng = q.get("range", ["1w"])[0]
                offset = int(q.get("offset", ["0"])[0] or 0)
                stage = q.get("stage", ["all"])[0]
                search = q.get("q", [""])[0]
                anchor = q.get("anchor", [""])[0]
                self.send_json(200, query_rounds(rng, offset, stage, search, anchor))
            elif parsed.path == "/venture-company":
                slug = q.get("slug", [""])[0]
                payload = query_company(slug)
                self.send_json(200 if payload.get("ok") else 404, payload)
            elif parsed.path == "/venture-health":
                self.send_json(200, query_health())
            elif parsed.path == "/analytics-summary":
                rng = q.get("range", ["7d"])[0]
                self.send_json(200, ANALYTICS.summary(rng))
            else:
                seo_res = SEO.handle(parsed.path, q)
                if seo_res is not None:
                    st, ct, body = seo_res
                    csec = 1800 if parsed.path.startswith("/og/") else (300 if parsed.path == "/sitemap.xml" else 120)
                    self.send_raw(st, ct, body, cache_sec=csec)
                else:
                    self.send_json(404, {"ok": False, "error": "Not found"})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            log.exception("Request failed")
            try:
                self.send_json(500, {"ok": False, "error": str(exc)})
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_POST(self):
        parsed = urlparse(self.path)
        try:
            length = min(65536, max(0, int(self.headers.get("Content-Length", "0") or 0)))
            raw = self.rfile.read(length).decode("utf-8", errors="ignore")
            data = json.loads(raw) if raw else {}
            if parsed.path == "/analytics-ingest":
                if not isinstance(data, dict):
                    self.send_json(400, {"ok": False, "error": "invalid_payload"})
                    return
                self.send_json(200, ANALYTICS.record(data))
                return
            if parsed.path == "/podcast-links":
                items = data.get("items") if isinstance(data, dict) else (data if isinstance(data, list) else [])
                if not isinstance(items, list):
                    self.send_json(400, {"ok": False, "error": "invalid_payload"})
                    return
                import podcast_resolver as _pr
                conn = connect(DB_PATH)
                try:
                    links = _pr.resolve_batch_cached(conn, items[:60], max_live_resolves=6)
                finally:
                    conn.close()
                self.send_json(200, {"ok": True, "links": links})
                return
            if parsed.path != "/venture-round-upsert":
                self.send_json(404, {"ok": False, "error": "Not found"})
                return
            if not isinstance(data, dict) or not (data.get("company") or "").strip():
                self.send_json(400, {"ok": False, "error": "company is required"})
                return
            res = import_rounds_list([data])
            self.send_json(200, {"ok": True, **res})
        except Exception as exc:
            log.exception("POST failed")
            self.send_json(500, {"ok": False, "error": str(exc)})


def main():
    parser = argparse.ArgumentParser(description="Venture News funding data service")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("VENTURE_DATA_PORT", "8767")))
    parser.add_argument("--import", dest="import_path", help="Import funding rounds JSON file into SQLite")
    parser.add_argument("--import-vc", dest="import_vc_path", help="Import VC profile + multi-round portfolio JSON bundle into SQLite")
    parser.add_argument("--stats", action="store_true", help="Print DB stats and exit")
    parser.add_argument("--ping-indexnow", action="store_true", help="Submit key + latest startup URLs to IndexNow and exit")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.import_vc_path:
        raw_text = sys.stdin.read() if args.import_vc_path in ("-", "/dev/stdin") else Path(args.import_vc_path).read_text(encoding="utf-8")
        data = json.loads(raw_text)
        res = import_vc_bundle(data)
        try:
            ping_urls = ["/", "/investors", "/startups"]
            for v in res.get("vcs") or []:
                ping_urls.append(f"/investor/{v['slug']}")
            bundles = data if isinstance(data, list) else (data.get("vcs") if isinstance(data, dict) and "vcs" in data else [data])
            for b in bundles:
                for comp in (b.get("companies") or []):
                    nm = (comp.get("company") or comp.get("name") or "").strip()
                    if nm:
                        ping_urls.append(f"/startup/{seo_slugify(nm)}")
            submit_indexnow(ping_urls)
        except Exception:
            pass
        print(json.dumps(res, indent=2))
        return

    if args.import_path:
        raw_text = sys.stdin.read() if args.import_path in ("-", "/dev/stdin") else Path(args.import_path).read_text(encoding="utf-8")
        data = json.loads(raw_text)
        items = data["rounds"] if isinstance(data, dict) and "rounds" in data else data
        res = import_rounds_list(items)
        try:
            ping_urls = ["/", "/startups", "/sectors", "/stages"]
            for it in items:
                if isinstance(it, dict) and (it.get("company") or "").strip():
                    ping_urls.append(f"/startup/{seo_slugify(it['company'])}")
                if isinstance(it, dict) and (it.get("sector") or "").strip():
                    ping_urls.append(f"/sector/{seo_slugify(it['sector'])}")
            submit_indexnow(ping_urls)
        except Exception:
            pass
        print(json.dumps(res, indent=2))
        return

    if args.ping_indexnow:
        rounds = SEO._load_all_rounds()
        ping_urls = ["/", "/startups", "/investors", "/sectors", "/stages"] + [
            f"/startup/{r['company_slug']}" for r in rounds[:150]
        ]
        ok = submit_indexnow(ping_urls)
        print(json.dumps({"ok": ok, "submitted": len(set(ping_urls))}))
        return

    if args.stats:
        print(json.dumps(query_health(), indent=2))
        return

    connect(DB_PATH).close()
    server = ThreadingHTTPServer((args.host, args.port), VentureHandler)
    log.info("venture-service listening on http://%s:%d (db=%s)", args.host, args.port, DB_PATH)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
