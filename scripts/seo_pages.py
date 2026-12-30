#!/usr/bin/env python3
"""Server-rendered programmatic SEO pages, sitemaps, robots.txt, RSS feeds, and IndexNow
for Venture News (https://venturenews.fyi).

Dependency-free Python stdlib. Reads directly from venture.sqlite3 and fetches
curated stories from the local Arc server (127.0.0.1:8081/articles.json) with a
short in-memory cache so pages load in milliseconds.
"""

from __future__ import annotations

import datetime
import email.utils
import html
import json
import logging
import os
import re
import sqlite3
import threading
import time
import unicodedata
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import unquote, parse_qsl, quote, urlencode, urlparse, urlsplit, urlunsplit

try:
    import og_cards
except Exception:
    og_cards = None  # type: ignore

log = logging.getLogger("venture-seo")

SITE_URL = os.environ.get("SITE_URL", "https://venturenews.fyi").rstrip("/")
SITE_NAME = "Venture News"
SITE_EMAIL = "hi@venturenews.fyi"
REF_SOURCE = "venturenews.fyi"
SISTER_HOSTS = {
    "venturenews.fyi", "www.venturenews.fyi",
    "tradernews.fyi", "www.tradernews.fyi",
    "mlnews.fyi", "www.mlnews.fyi",
    "f1news.fyi", "www.f1news.fyi",
}
SIGNED_PARAMS = {"x-amz-signature", "signature", "googleaccessid", "sig", "token"}


def with_ref(url: str) -> str:
    """Append ?utm_source=<site> to outbound external HTTP(S) URLs safely."""
    if not url or not isinstance(url, str):
        return url or ""
    raw = url.strip()
    if not raw.startswith(("http://", "https://")):
        return raw
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
        if not host or host in SISTER_HOSTS:
            return raw
        if host in ("x.com", "twitter.com") and parts.path.startswith("/intent/"):
            return raw
        qsl = parse_qsl(parts.query, keep_blank_values=True)
        low_keys = {k.lower() for k, _ in qsl}
        if "utm_source" in low_keys or (low_keys & SIGNED_PARAMS):
            return raw
        qsl.append(("utm_source", REF_SOURCE))
        path = parts.path or "/"
        return urlunsplit((parts.scheme, parts.netloc, path, urlencode(qsl, doseq=True), parts.fragment))
    except Exception:
        return raw
ARC_PORT = int(os.environ.get("VENTURE_ARC_PORT", "8081"))
INDEXNOW_KEY = "vn94c7e2a81b5f3d0e6a4c2b8f1e9d7a3c"
INDEXNOW_PATH = f"/indexnow-{INDEXNOW_KEY}.txt"

STAGE_HUBS = [
    ("seed", "Seed & Pre-Seed", "seed", "Early-stage Pre-Seed and Seed startup funding rounds worldwide."),
    ("series-a", "Series A", "series-a", "Series A startup funding rounds, lead investors, and newly scaling teams."),
    ("series-b", "Series B", "series-b", "Series B startup funding rounds and growth-stage breakout companies."),
    ("series-c-plus", "Series C+", "growth", "Late-stage Series C, Series D+, and Growth funding rounds globally."),
]
STAGE_SLUG_TO_GROUP = {slug: grp for slug, _, grp, _ in STAGE_HUBS}
STAGE_GROUP_TO_SLUG = {grp: slug for slug, _, grp, _ in STAGE_HUBS}
STAGE_GROUP_TO_LABEL = {grp: label for _, label, grp, _ in STAGE_HUBS}

REGION_HUBS = [
    ("us", "United States", "US startup funding rounds across San Francisco, New York, Boston, Austin, Seattle, and nationwide."),
    ("europe", "Europe", "European startup funding rounds across France, Germany, Nordics, Benelux, Switzerland, Spain, and CEE."),
    ("uk", "United Kingdom", "UK startup funding rounds across London, Cambridge, Oxford, Manchester, and Edinburgh."),
    ("india", "India", "Indian startup funding rounds across Bengaluru, Mumbai, Delhi NCR, Hyderabad, and Chennai."),
    ("israel", "Israel", "Israeli startup funding rounds across Tel Aviv, Herzliya, Haifa, and Jerusalem."),
    ("apac", "Asia-Pacific", "APAC startup funding rounds across Japan, South Korea, Singapore, Australia, and Southeast Asia."),
    ("canada", "Canada", "Canadian startup funding rounds across Toronto, Montreal, Vancouver, and Waterloo."),
    ("latam", "Latin America", "Latin American startup funding rounds across Brazil, Mexico, Colombia, Argentina, and Chile."),
    ("mena-africa", "Middle East & Africa", "MENA and African startup funding rounds across UAE, Saudi Arabia, Egypt, Nigeria, Kenya, and South Africa."),
]
REGION_SLUG_MAP = {s: (lbl, desc) for s, lbl, desc in REGION_HUBS}
_US_STATES_RE = re.compile(r",\s*(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC)\b")


def classify_region(hq: str) -> Optional[str]:
    s = (hq or "").strip()
    if not s:
        return None
    low = s.lower()
    if any(k in low for k in ("united kingdom", ", uk", "london", "cambridge, uk", "oxford", "edinburgh", "manchester", "bristol", "scotland", "england", "britain")):
        return "uk"
    if any(k in low for k in ("india", "bengaluru", "bangalore", "mumbai", "hyderabad", "gurugram", "gurgaon", "noida", "new delhi", "delhi", "pune", "chennai", "ahmedabad", "kolkata")):
        return "india"
    if any(k in low for k in ("israel", "tel aviv", "herzliya", "haifa", "jerusalem", "ramat gan", "petah tikva")):
        return "israel"
    if any(k in low for k in ("canada", "toronto", "vancouver", "montreal", "montréal", "ottawa", "calgary", "waterloo, on", "kitchener")):
        return "canada"
    if any(k in low for k in ("brazil", "brasil", "são paulo", "sao paulo", "rio de janeiro", "mexico", "méxico", "colombia", "bogot", "argentina", "buenos aires", "chile", "santiago", "peru", "uruguay", "latam")):
        return "latam"
    if any(k in low for k in ("uae", "dubai", "abu dhabi", "saudi", "riyadh", "qatar", "doha", "egypt", "cairo", "nigeria", "lagos", "kenya", "nairobi", "south africa", "cape town", "johannesburg", "algeria", "algiers", "morocco", "tunisia", "bahrain", "jordan", "oman", "kuwait", "ghana", "mena", "africa")):
        return "mena-africa"
    if any(k in low for k in ("japan", "tokyo", "osaka", "south korea", "korea", "seoul", "singapore", "australia", "sydney", "melbourne", "new zealand", "auckland", "hong kong", "taiwan", "taipei", "china", "beijing", "shanghai", "shenzhen", "indonesia", "jakarta", "vietnam", "thailand", "bangkok", "malaysia", "philippines", "apac")):
        return "apac"
    if any(k in low for k in ("europe", "france", "paris", "germany", "berlin", "munich", "hamburg", "netherlands", "amsterdam", "rotterdam", "switzerland", "zurich", "zürich", "geneva", "lausanne", "sweden", "stockholm", "norway", "oslo", "denmark", "copenhagen", "finland", "helsinki", "spain", "madrid", "barcelona", "italy", "milan", "rome", "poland", "warsaw", "krakow", "ireland", "dublin", "belgium", "brussels", "austria", "vienna", "portugal", "lisbon", "czech", "prague", "estonia", "tallinn", "lithuania", "vilnius", "greece", "athens", "romania", "bucharest", "luxembourg")):
        return "europe"
    if _US_STATES_RE.search(s) or any(k in low for k in ("united states", "usa", "u.s.", "san francisco", "new york", "silicon valley", "palo alto", "mountain view", "menlo park", "boston", "seattle", "austin", "miami", "los angeles", "chicago", "denver", "atlanta", "washington", "dallas", "houston", "san diego", "brooklyn", "redwood city", "san mateo", "oakland", "cambridge, ma")):
        return "us"
    return None

_ARTICLES_LOCK = threading.Lock()
_ARTICLES_CACHE: dict[str, Any] = {"ts": 0.0, "items": []}



_TOPIC_ACRONYMS = {
    "ai": "AI", "ml": "ML", "llm": "LLM", "llms": "LLMs", "gpu": "GPU", "gpus": "GPUs",
    "cpu": "CPU", "tpu": "TPU", "npu": "NPU", "ev": "EV", "evs": "EVs", "etf": "ETF",
    "etfs": "ETFs", "ipo": "IPO", "vc": "VC", "pe": "PE", "fx": "FX", "fed": "Fed",
    "ecb": "ECB", "boe": "BoE", "boj": "BoJ", "bis": "BIS", "sec": "SEC", "fda": "FDA",
    "us": "US", "uk": "UK", "eu": "EU", "gdp": "GDP", "cpi": "CPI", "pce": "PCE",
    "saas": "SaaS", "b2b": "B2B", "b2c": "B2C", "api": "API", "sdk": "SDK", "rag": "RAG",
    "rl": "RL", "rlhf": "RLHF", "nlp": "NLP", "cv": "CV", "3d": "3D", "vlm": "VLM",
    "vlms": "VLMs", "moe": "MoE", "kv": "KV", "cuda": "CUDA", "fp8": "FP8", "fp4": "FP4",
    "lng": "LNG", "esg": "ESG", "defi": "DeFi", "web3": "Web3", "bci": "BCI", "dna": "DNA",
    "rna": "RNA", "m-and-a": "M&A", "r-and-d": "R&D", "glp-1": "GLP-1", "s-and-p": "S&P",
}

def format_topic_label(slug: str) -> str:
    s = (slug or "").strip().lower()
    if s in _TOPIC_ACRONYMS:
        return _TOPIC_ACRONYMS[s]
    parts = [p for p in re.split(r"[-_]+", s) if p]
    out = []
    for p in parts:
        out.append(_TOPIC_ACRONYMS.get(p, p.capitalize()))
    return " ".join(out) or s.title()

def slugify(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^a-z0-9]+", "-", norm.lower()).strip("-")
    return s or "item"


_NON_CITY_HQ = {
    "europe", "united states", "usa", "us", "u.s.", "u.s.a.", "uk", "united kingdom",
    "india", "israel", "canada", "germany", "france", "japan", "china", "brazil",
    "brasil", "australia", "south korea", "korea", "netherlands", "switzerland",
    "sweden", "spain", "italy", "ireland", "poland", "norway", "denmark", "finland",
    "mexico", "colombia", "argentina", "chile", "nigeria", "kenya", "south africa",
    "egypt", "uae", "saudi arabia", "global", "remote", "apac", "latam", "mena",
    "africa", "asia", "north america", "silicon valley", "bay area", "california",
    "texas", "florida", "massachusetts", "new jersey", "ontario", "england", "scotland",
}
_CITY_ALIASES = {
    "bangalore": "Bengaluru",
    "bengaluru": "Bengaluru",
    "nyc": "New York",
    "new york city": "New York",
    "manhattan": "New York",
    "sf": "San Francisco",
    "san francisco bay area": "San Francisco",
    "zurich": "Zurich",
    "zürich": "Zurich",
    "montreal": "Montreal",
    "montréal": "Montreal",
    "sao paulo": "São Paulo",
    "são paulo": "São Paulo",
    "tel aviv-yafo": "Tel Aviv",
    "tel-aviv": "Tel Aviv",
    "gurgaon": "Gurugram",
    "gurugram": "Gurugram",
    "new delhi": "Delhi NCR",
    "delhi": "Delhi NCR",
    "delhi ncr": "Delhi NCR",
    "noida": "Delhi NCR",
    "washington": "Washington, D.C.",
    "washington dc": "Washington, D.C.",
    "washington d.c.": "Washington, D.C.",
    "bogota": "Bogotá",
    "bogotá": "Bogotá",
    "mexico city": "Mexico City",
    "ciudad de mexico": "Mexico City",
    "hong kong": "Hong Kong",
    "singapore": "Singapore",
}


def normalize_city(hq: str) -> Optional[tuple[str, str]]:
    """Return (city_slug, display_city_name) for a startup HQ string, or None if generic."""
    s = (hq or "").strip()
    if not s:
        return None
    # Strip trailing parentheticals
    s = re.sub(r"\s*\([^)]*\)", "", s).strip()
    parts = [p.strip() for p in s.split(",") if p.strip()]
    if not parts:
        return None
    raw_city = parts[0]
    low = raw_city.lower()
    if low in _NON_CITY_HQ or len(low) < 2:
        return None
    if low == "washington" and len(parts) > 1 and parts[1].upper().replace(".", "") == "DC":
        display = "Washington, D.C."
    else:
        norm_key = unicodedata.normalize("NFKD", low).encode("ascii", "ignore").decode("ascii")
        display = _CITY_ALIASES.get(low) or _CITY_ALIASES.get(norm_key) or raw_city
    cslug = slugify(display)
    if not cslug or cslug in ("item", "remote", "global", "unknown", "undisclosed"):
        return None
    return cslug, display


def esc(val: Any) -> str:
    return html.escape(str(val or ""), quote=True)


def fmt_usd(amount: Optional[float]) -> str:
    if not amount or amount <= 0:
        return "Undisclosed"
    if amount >= 1e9:
        v = amount / 1e9
        return f"${v:.2f}B".rstrip("0").rstrip(".") + ("B" if not f"{v:.2f}".endswith("B") else "")
    if amount >= 1e6:
        v = amount / 1e6
        s = f"{v:.1f}".rstrip("0").rstrip(".")
        return f"${s}M"
    if amount >= 1e3:
        v = amount / 1e3
        s = f"{v:.0f}"
        return f"${s}K"
    return f"${int(amount)}"


def fmt_usd_clean(amount: Optional[float]) -> str:
    if not amount or amount <= 0:
        return "Undisclosed"
    if amount >= 1e9:
        s = f"{amount / 1e9:.2f}".rstrip("0").rstrip(".")
        return f"${s}B"
    if amount >= 1e6:
        s = f"{amount / 1e6:.1f}".rstrip("0").rstrip(".")
        return f"${s}M"
    if amount >= 1e3:
        return f"${amount / 1e3:.0f}K"
    return f"${int(amount)}"


def fmt_date(d: str) -> str:
    if not d:
        return ""
    try:
        dt = datetime.date.fromisoformat(d[:10])
        return dt.strftime("%b %d, %Y").replace(" 0", " ")
    except Exception:
        return d


def fmt_month(ym: str) -> str:
    try:
        dt = datetime.date.fromisoformat(ym + "-01")
        return dt.strftime("%B %Y")
    except Exception:
        return ym


def domain_of(url: str) -> str:
    if not url:
        return ""
    try:
        host = (urlparse(url).netloc or "").lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def parse_json_list(raw: str) -> list[Any]:
    if not raw:
        return []
    try:
        val = json.loads(raw)
        return val if isinstance(val, list) else []
    except Exception:
        return []


def fetch_arc_articles(force: bool = False) -> list[dict[str, Any]]:
    now_t = time.time()
    with _ARTICLES_LOCK:
        if not force and (now_t - _ARTICLES_CACHE["ts"]) < 60 and _ARTICLES_CACHE["items"]:
            return _ARTICLES_CACHE["items"]
    url = f"http://127.0.0.1:{ARC_PORT}/articles.json?limit=600"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "VentureNews-SEO/1.0"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            items = data.get("articles") or []
            if isinstance(items, list):
                with _ARTICLES_LOCK:
                    _ARTICLES_CACHE["ts"] = now_t
                    _ARTICLES_CACHE["items"] = items
                return items
    except Exception as exc:
        log.debug("articles.json loopback fetch skipped: %s", exc)
    with _ARTICLES_LOCK:
        return list(_ARTICLES_CACHE["items"])


def submit_indexnow(urls: list[str]) -> bool:
    """Best-effort IndexNow submission to Bing / Perplexity / ChatGPT Search / Yandex."""
    clean = []
    seen = set()
    for u in urls:
        if not u:
            continue
        full = u if u.startswith("http") else f"{SITE_URL}/{u.lstrip('/')}"
        if full not in seen:
            seen.add(full)
            clean.append(full)
    if not clean:
        return False
    host = urlparse(SITE_URL).netloc
    if not host or "localhost" in host or "127.0.0.1" in host:
        return False
    payload = json.dumps({
        "host": host,
        "key": INDEXNOW_KEY,
        "keyLocation": f"{SITE_URL}{INDEXNOW_PATH}",
        "urlList": clean[:500],
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.indexnow.org/indexnow",
        data=payload,
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "VentureNews-IndexNow/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            log.info("IndexNow submitted %d URLs (HTTP %s)", len(clean), resp.status)
            return 200 <= resp.status < 300
    except Exception as exc:
        log.warning("IndexNow submission skipped/failed: %s", exc)
        return False


def render_faq_card_and_ld(qa_pairs: list[tuple[str, str]]) -> tuple[str, dict[str, Any]]:
    clean = [(q.strip(), a.strip()) for q, a in qa_pairs if q and a]
    if not clean:
        return "", {}
    rows = "".join(
        f'<div class="seo-faq-item"><dt class="seo-faq-q">{esc(q)}</dt><dd class="seo-faq-a">{esc(a)}</dd></div>'
        for q, a in clean
    )
    card = f'<div class="seo-card"><h2>Quick Answers</h2><dl class="seo-faq">{rows}</dl></div>'
    ld = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
            for q, a in clean
        ],
    }
    return card, ld


def _seo_css() -> str:
    return """
:root {
  --seo-bg: #f6f7fb;
  --seo-card: #ffffff;
  --seo-border: #e5e7f0;
  --seo-ink: #171923;
  --seo-muted: #5a6075;
  --seo-accent: #3b47d6;
  --seo-accent-bg: #eef0ff;
  --seo-green: #15803d;
  --seo-green-bg: #ecfdf5;
  --seo-pill-bg: #f1f3f9;
}
html[data-theme="dark"] {
  --seo-bg: #0f111a;
  --seo-card: #161926;
  --seo-border: #262b40;
  --seo-ink: #eceff8;
  --seo-muted: #98a0bc;
  --seo-accent: #8d9bff;
  --seo-accent-bg: #1e2340;
  --seo-green: #4ade80;
  --seo-green-bg: #0f2920;
  --seo-pill-bg: #1e2233;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--seo-bg);
  color: var(--seo-ink);
  font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
  line-height: 1.55;
  -webkit-font-smoothing: antialiased;
}
a { color: var(--seo-accent); text-decoration: none; }
a:hover { text-decoration: underline; }
.seo-nav {
  background: var(--seo-card);
  border-bottom: 1px solid var(--seo-border);
  position: sticky;
  top: 0;
  z-index: 20;
}
.seo-nav-in {
  max-width: 1080px;
  margin: 0 auto;
  padding: 11px 18px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.seo-brand {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  font-weight: 700;
  font-size: 16px;
  color: var(--seo-ink);
  text-decoration: none !important;
}
.seo-brand img { width: 24px; height: 24px; border-radius: 6px; }
.seo-nav-links {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
  font-size: 13.5px;
  font-weight: 500;
}
.seo-nav-links a { color: var(--seo-muted); }
.seo-nav-links a:hover, .seo-nav-links a.is-cur { color: var(--seo-ink); }
.seo-cta-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border-radius: 8px;
  background: var(--seo-accent);
  color: #fff !important;
  font-weight: 600;
  font-size: 13px;
  text-decoration: none !important;
}
.seo-cta-btn:hover { opacity: 0.92; }
.seo-wrap { max-width: 1080px; margin: 0 auto; padding: 22px 18px 48px; }
.seo-crumb { font-size: 12.5px; color: var(--seo-muted); margin-bottom: 14px; display: flex; gap: 6px; flex-wrap: wrap; }
.seo-crumb a { color: var(--seo-muted); }
.seo-hero {
  background: var(--seo-card);
  border: 1px solid var(--seo-border);
  border-radius: 14px;
  padding: 22px 24px;
  margin-bottom: 18px;
}
.seo-hero-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}
.seo-title-row { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.seo-fav {
  width: 38px;
  height: 38px;
  border-radius: 9px;
  border: 1px solid var(--seo-border);
  background: var(--seo-pill-bg);
  object-fit: contain;
  padding: 4px;
}
.seo-h1 { margin: 0; font-size: 26px; line-height: 1.2; letter-spacing: -0.02em; }
.seo-sub { margin: 8px 0 0; font-size: 15px; color: var(--seo-muted); max-width: 780px; }
.seo-pills { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; align-items: center; }
.seo-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 12.5px;
  font-weight: 600;
  background: var(--seo-pill-bg);
  color: var(--seo-ink);
}
.seo-pill.is-accent { background: var(--seo-accent-bg); color: var(--seo-accent); }
.seo-pill.is-green { background: var(--seo-green-bg); color: var(--seo-green); }
.seo-stats {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 12px;
  margin-top: 16px;
}
.seo-stat {
  background: var(--seo-bg);
  border: 1px solid var(--seo-border);
  border-radius: 10px;
  padding: 11px 14px;
}
.seo-stat-k { font-size: 11.5px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--seo-muted); font-weight: 600; }
.seo-stat-v { font-size: 20px; font-weight: 700; margin-top: 2px; color: var(--seo-ink); }
.seo-grid { display: grid; grid-template-columns: 2fr 1fr; gap: 18px; align-items: start; }
@media (max-width: 820px) { .seo-grid { grid-template-columns: 1fr; } }
.seo-card {
  background: var(--seo-card);
  border: 1px solid var(--seo-border);
  border-radius: 13px;
  padding: 18px 20px;
  margin-bottom: 16px;
}
.seo-card h2 { margin: 0 0 12px; font-size: 16px; letter-spacing: -0.01em; }
.seo-table-wrap { overflow-x: auto; max-width: 100%; }
.seo-table { width: 100%; border-collapse: collapse; font-size: 13.5px; }
.seo-table th {
  text-align: left;
  font-size: 11.5px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--seo-muted);
  padding: 8px 10px;
  border-bottom: 1px solid var(--seo-border);
}
.seo-table td { padding: 10px; border-bottom: 1px solid var(--seo-border); vertical-align: top; }
.seo-table tr:last-child td { border-bottom: none; }
.seo-list { display: flex; flex-direction: column; gap: 10px; }
.seo-row-card {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 14px;
  border: 1px solid var(--seo-border);
  border-radius: 10px;
  background: var(--seo-bg);
}
.seo-row-title { font-weight: 600; font-size: 14.5px; color: var(--seo-ink); }
.seo-row-desc { font-size: 13px; color: var(--seo-muted); margin-top: 2px; }
.seo-row-meta { font-size: 12px; color: var(--seo-muted); margin-top: 4px; display: flex; gap: 8px; flex-wrap: wrap; }
.seo-amt { font-weight: 700; font-size: 14px; white-space: nowrap; color: var(--seo-accent); }
.seo-chip-list { display: flex; flex-wrap: wrap; gap: 7px; }
.seo-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 10px;
  border-radius: 8px;
  border: 1px solid var(--seo-border);
  background: var(--seo-bg);
  font-size: 13px;
  color: var(--seo-ink);
  font-weight: 500;
}
.seo-chip:hover { border-color: var(--seo-accent); text-decoration: none; }
.seo-chip-sub { color: var(--seo-muted); font-size: 11.5px; font-weight: 400; }
.seo-hub-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 12px;
}
.seo-hub-card {
  display: block;
  padding: 14px 16px;
  border: 1px solid var(--seo-border);
  border-radius: 11px;
  background: var(--seo-card);
  color: var(--seo-ink);
  text-decoration: none !important;
}
.seo-hub-card:hover { border-color: var(--seo-accent); }
.seo-hub-name { font-weight: 700; font-size: 15px; }
.seo-hub-meta { font-size: 12.5px; color: var(--seo-muted); margin-top: 4px; }
.seo-foot {
  margin-top: 32px;
  padding-top: 18px;
  border-top: 1px solid var(--seo-border);
  font-size: 12.5px;
  color: var(--seo-muted);
  display: flex;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.seo-foot-links { display: flex; gap: 12px; flex-wrap: wrap; }
.seo-foot-links a { color: var(--seo-muted); }
.seo-faq { margin: 0; display: flex; flex-direction: column; gap: 11px; }
.seo-faq-item { padding-bottom: 10px; border-bottom: 1px solid var(--seo-border); }
.seo-faq-item:last-child { padding-bottom: 0; border-bottom: none; }
.seo-faq-q { font-weight: 600; font-size: 14px; color: var(--seo-ink); }
.seo-faq-a { margin: 3px 0 0; font-size: 13.5px; color: var(--seo-muted); }
.seo-share-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--seo-border);
}
.seo-share-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border-radius: 8px;
  border: 1px solid var(--seo-border);
  background: var(--seo-bg);
  color: var(--seo-ink);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  text-decoration: none !important;
  font-family: inherit;
}
.seo-share-btn:hover { border-color: var(--seo-accent); color: var(--seo-accent); }
.seo-share-btn.is-done { border-color: #16a34a; color: #16a34a; }
.seo-bar-row { display: flex; flex-direction: column; gap: 5px; margin-bottom: 11px; font-size: 13px; }
.seo-bar-head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
.seo-bar-track { height: 8px; width: 100%; border-radius: 99px; background: var(--seo-bg); border: 1px solid var(--seo-border); overflow: hidden; }
.seo-bar-fill { height: 100%; border-radius: 99px; background: var(--seo-accent); }
"""


def render_share_bar(share_url: str, tweet_text: str, markdown_summary: str) -> str:
    x_href = f"https://x.com/intent/tweet?text={quote(tweet_text)}&url={quote(share_url)}"
    return (
        '<div class="seo-share-bar">'
        f'<button type="button" class="seo-share-btn" data-copy-text="{esc(markdown_summary)}">Copy brief (Markdown)</button>'
        f'<button type="button" class="seo-share-btn" data-copy-text="{esc(share_url)}">Copy link</button>'
        f'<a class="seo-share-btn" href="{esc(x_href)}" target="_blank" rel="noopener" data-no-ref="1">Share on X ↗</a>'
        '</div>'
    )


def render_layout(
    *,
    title: str,
    description: str,
    canonical_path: str,
    body_html: str,
    json_ld: Optional[list[dict[str, Any]]] = None,
    noindex: bool = False,
    active_nav: str = "",
    og_image: Optional[str] = None,
) -> str:
    canonical = f"{SITE_URL}{canonical_path}"
    og_img_url = og_image if (og_image and og_image.startswith("http")) else f"{SITE_URL}{og_image or '/og/default.png'}"
    robots_meta = "noindex,follow" if noindex else "index,follow"
    ld_scripts = ""
    for obj in (json_ld or []):
        raw_ld = json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")
        ld_scripts += f'<script type="application/ld+json">{raw_ld}</script>'
    nav_items = [
        ("/", "Live Radar", "home"),
        ("/portfolios", "Portfolios", "portfolios"),
        ("/today", "Today", "today"),
        ("/this-week", "This Week", "this-week"),
        ("/startups", "Startups", "startups"),
        ("/biggest-rounds", "Biggest", "biggest"),
        ("/regions", "Regions", "regions"),
        ("/cities", "Cities", "cities"),
        ("/investors", "Investors", "investors"),
        ("/sectors", "Sectors", "sectors"),
        ("/stages", "Stages", "stages"),
        ("/rss", "RSS", "rss"),
    ]
    nav_html = "".join(
        f'<a href="{href}" class="{"is-cur" if key == active_nav else ""}">{label}</a>'
        for href, label, key in nav_items
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="referrer" content="origin">
  <meta name="robots" content="{robots_meta}">
  <title>{esc(title)}</title>
  <meta name="description" content="{esc(description)}">
  <link rel="canonical" href="{esc(canonical)}">
  <link rel="alternate" type="application/rss+xml" title="Venture News RSS" href="/rss">
  <link rel="shortcut icon" href="/vn-logo.svg">
  <meta property="og:site_name" content="{SITE_NAME}">
  <meta property="og:type" content="website">
  <meta property="og:title" content="{esc(title)}">
  <meta property="og:description" content="{esc(description)}">
  <meta property="og:url" content="{esc(canonical)}">
  <meta property="og:image" content="{esc(og_img_url)}?v=2">
  <meta property="og:image:type" content="image/png">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta property="og:image:alt" content="{esc(title)}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{esc(title)}">
  <meta name="twitter:description" content="{esc(description)}">
  <meta name="twitter:image" content="{esc(og_img_url)}?v=2">
  <meta name="twitter:image:alt" content="{esc(title)}">
  <script>try{{if(localStorage.getItem('venture-news.theme.v1')==='dark')document.documentElement.setAttribute('data-theme','dark');}}catch(_){{}}</script>
  <style>{_seo_css()}</style>
  {ld_scripts}
  <script defer src="/pulse.js"></script>
</head>
<body>
  <header class="seo-nav">
    <div class="seo-nav-in">
      <a class="seo-brand" href="/"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true"><rect width="24" height="24" rx="6" fill="#2d3b9e"/><path d="M5.5 16.5L10 12l3 3 5.5-6.5" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/><circle cx="18.5" cy="8.5" r="2" fill="#4ade80"/></svg>{SITE_NAME}</a>
      <nav class="seo-nav-links" aria-label="Primary">{nav_html}<a class="seo-cta-btn" href="/submit">+ Submit Round</a></nav>
    </div>
  </header>
  <main class="seo-wrap">
    {body_html}
    <footer class="seo-foot">
      <div><strong>{SITE_NAME}</strong> — Daily global startup funding radar, founder essays &amp; VC podcasts.</div>
      <div class="seo-foot-links">
        <a href="/">Home</a>
        <a href="/today">Today</a>
        <a href="/archive">Archive</a>
        <a href="/2026">2026 in Review</a>
        <a href="/this-week">This Week</a>
        <a href="/startups">Startups</a>
        <a href="/biggest-rounds">Biggest</a>
        <a href="/regions">Regions</a>
        <a href="/cities">Cities</a>
        <a href="/investors">Investors</a>
        <a href="/sectors">Sectors</a>
        <a href="/stages">Stages</a>
        <a href="/sources">Sources</a>
        <a href="/rss">RSS</a>
        <a href="/subscribe">Subscribe</a>
        <a href="/submit">Submit</a>
        <a href="/advertise">Advertise</a>
        <a href="https://tradernews.fyi">Trader News</a>
        <a href="https://mlnews.fyi">ML News</a>
        <a href="https://f1news.fyi">F1 News</a>
        <a href="mailto:{SITE_EMAIL}">Contact</a>
      </div>
    </footer>
  </main>
  <script>document.addEventListener('click',function(e){{var b=e.target&&e.target.closest?e.target.closest('[data-copy-text]'):null;if(!b)return;var txt=b.getAttribute('data-copy-text')||'';var orig=b.textContent;var done=function(){{b.classList.add('is-done');b.textContent='Copied ✓';setTimeout(function(){{b.classList.remove('is-done');b.textContent=orig;}},1800);}};if(navigator.clipboard&&navigator.clipboard.writeText){{navigator.clipboard.writeText(txt).then(done).catch(function(){{}});}}}});</script>
  <script src="/portfolios-menu.js" defer></script>
</body>
</html>"""



VN_NATIVE_PORTFOLIO_CSS = """
  *, *::before, *::after { box-sizing: border-box; }
  html, body { max-width: 100%; overflow-x: clip; }
  .vn-native-body { background: #f6f6f2; color: #111322; font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 0; -webkit-font-smoothing: antialiased; }
  .vn-topbar { position: sticky; top: 0; z-index: 60; width: 100%; max-width: 100vw; overflow: hidden; background: #ffffff; border-bottom: 1px solid #e1e2ea; box-shadow: 0 1px 2px rgba(20,24,48,0.03); }
  .vn-topbar-inner { max-width: 1280px; width: 100%; margin: 0 auto; padding: 10px 24px; display: flex; align-items: center; justify-content: space-between; gap: 14px; }
  .vn-topbar-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .vn-brand { display: inline-flex; align-items: center; gap: 8px; text-decoration: none; color: #111322; font-weight: 800; font-size: 18px; letter-spacing: -0.025em; white-space: nowrap; margin-right: 4px; }
  .vn-brand img { width: 26px; height: 26px; border-radius: 7px; border: 1px solid #d7dcf0; }
  .vn-nav { display: inline-flex; align-items: center; gap: 4px; }
  .vn-nav a { display: inline-flex; align-items: center; gap: 6px; padding: 6px 11px; border-radius: 8px; border: 1px solid transparent; font-family: inherit; font-weight: 600; font-size: 13.5px; line-height: 1.2; color: #5b6075; text-decoration: none; white-space: nowrap; transition: background-color 140ms ease, color 140ms ease, border-color 140ms ease; }
  .vn-nav a:hover { background: #f1f3f9; color: #111322; text-decoration: none; }
  .vn-nav a.is-active { background: #eef1fc; border-color: #cfd6f2; color: #273287; }
  .vn-nav a.is-submit { margin-left: 4px; border-color: #d6dae8; background: #ffffff; color: #111322; }
  .vn-nav a.is-submit:hover { border-color: #3b49b8; background: #eef1fc; color: #273287; }
  .vn-topbar-right { display: inline-flex; align-items: center; gap: 8px; flex-shrink: 0; }
  .vn-sister { display: inline-flex; align-items: center; gap: 4px; height: 32px; padding: 0 11px; border-radius: 8px; font-family: inherit; font-weight: 600; font-size: 12.5px; line-height: 1; text-decoration: none; white-space: nowrap; }
  .vn-sister.is-tn { background: #e9f5ed; border: 1px solid #b8dcbf; color: #236336; }
  .vn-sister.is-ml { background: #f3eefa; border: 1px solid #d8cbf6; color: #6d28d9; }
  .vn-sister.is-f1 { background: #fef2f2; border: 1px solid #fecaca; color: #b91c1c; }
  .vn-login-btn { display: inline-flex; align-items: center; height: 32px; padding: 0 13px; border-radius: 8px; background: #3b49b8; color: #ffffff; font-family: inherit; font-weight: 600; font-size: 13px; line-height: 1; text-decoration: none; white-space: nowrap; }
  .vn-login-btn:hover { background: #2f3b9e; text-decoration: none; }

  .vn-wrap { max-width: 1240px; margin: 0 auto; padding: 20px 24px 48px; }
  .vn-wrap.is-wide { max-width: 1360px; }
  .vn-theme-btn { width: 32px; height: 32px; border-radius: 8px; border: 1px solid #e1e2ea; background: #ffffff; color: #35384a; display: inline-flex; align-items: center; justify-content: center; cursor: pointer; flex-shrink: 0; }
  .vn-theme-btn:hover { background: #f1f3f9; color: #111322; }

  /* Root-Led Daily Briefing (/today & /daily/<date>) */
  .vn-today-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 14px; flex-wrap: wrap; margin: 0 0 16px; }
  .vn-today-title { margin: 0; font-size: 22px; font-weight: 800; letter-spacing: -0.025em; color: #111322; line-height: 1.2; }
  .vn-today-sub { margin: 4px 0 0; font-size: 13.5px; color: #5b6075; line-height: 1.45; }
  .vn-today-sub strong { color: #111322; font-weight: 700; }
  .vn-today-nav { display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .vn-pill-link { display: inline-flex; align-items: center; gap: 5px; height: 32px; padding: 0 11px; border-radius: 8px; border: 1px solid #dfe2ee; background: #ffffff; color: #35384a; font-size: 12.5px; font-weight: 600; text-decoration: none; white-space: nowrap; transition: border-color 120ms ease, background-color 120ms ease, color 120ms ease; }
  .vn-pill-link:hover { border-color: #3b49b8; color: #273287; background: #f3f5fc; text-decoration: none; }
  .vn-pill-link.is-active { background: #181a24; border-color: #181a24; color: #ffffff; }
  .vn-today-split { display: grid; grid-template-columns: minmax(0, 1.32fr) minmax(340px, 0.88fr); gap: 18px; align-items: start; }
  .vn-today-split.is-single { grid-template-columns: minmax(0, 1fr); }
  .vn-today-deck { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; padding: 12px; align-items: start; }
  .vn-today-all { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; padding: 12px; align-items: start; }
  .vn-today-all .vn-radar-card { border: 1px solid #e4e7f2; border-radius: 11px; box-shadow: 0 1px 2px rgba(20,24,48,0.025); }
  .vn-radar-card { padding: 11px 13px; border-bottom: 1px solid #eef0f7; background: #ffffff; transition: background-color 110ms ease; min-width: 0; }
  .vn-radar-card:last-of-type { border-bottom: 0; }
  .vn-radar-card:hover { background: #fafbfe; }
  .vn-radar-top { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
  .vn-radar-id { display: flex; align-items: flex-start; gap: 9px; min-width: 0; flex: 1; }
  .vn-radar-logo { width: 28px; height: 28px; border-radius: 7px; border: 1px solid #e4e7f2; background: #ffffff; object-fit: contain; padding: 3px; flex-shrink: 0; margin-top: 1px; }
  .vn-radar-mono { width: 28px; height: 28px; border-radius: 7px; border: 1px solid #dfe2ee; background: #f3f5fc; color: #273287; font-weight: 700; font-size: 12px; display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; margin-top: 1px; }
  .vn-radar-name { display: block; font-weight: 700; font-size: 14.5px; color: #111322; line-height: 1.25; text-decoration: none; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .vn-radar-name:hover { color: #3b49b8; text-decoration: none; }
  .vn-radar-meta { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-top: 4px; font-size: 12px; color: #5b6075; }
  .vn-radar-inv { color: #5b6075; text-decoration: none; max-width: 150px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .vn-radar-inv:hover { color: #273287; text-decoration: underline; }
  .vn-radar-right { text-align: right; flex-shrink: 0; }
  .vn-radar-desc { margin: 7px 0 0; font-size: 13.5px; color: #262938; line-height: 1.42; }
  .vn-radar-foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin-top: 8px; }
  .vn-radar-city { font-size: 11.5px; color: #747990; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

  /* Root-Homepage Feed Card List (Essays, Technical & Podcasts) */
  .vn-feed-panel { background: #ffffff; border: 1px solid #e4e7f2; border-radius: 13px; box-shadow: 0 1px 2px rgba(20,24,48,0.03); overflow: hidden; margin-bottom: 14px; }
  .vn-feed-panel-head { padding: 11px 15px; background: #fafbfe; border-bottom: 1px solid #eceff7; display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .vn-feed-panel-head h2 { margin: 0; font-size: 13.5px; font-weight: 700; color: #111322; letter-spacing: -0.01em; }
  .vn-feed-panel-head span { font: 600 12px ui-monospace, SFMono-Regular, Menlo, monospace; color: #747990; }
  .vn-feed-row { padding: 13px 15px; border-bottom: 1px solid #eef0f7; display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; transition: background-color 110ms ease; }
  .vn-feed-row:last-child { border-bottom: 0; }
  .vn-feed-row:hover { background: #fafbfe; }
  .vn-feed-main { min-width: 0; flex: 1; }
  .vn-feed-title { display: block; font-size: 17.5px; font-weight: 500; line-height: 1.32; letter-spacing: -0.012em; color: #111322; text-decoration: none; }
  .vn-feed-title:hover { color: #273287; text-decoration: none; }
  .vn-feed-meta { margin-top: 6px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12px; color: #65687a; }
  .vn-feed-dom { display: inline-flex; align-items: center; gap: 5px; color: #65687a; text-decoration: none; }
  .vn-feed-dom:hover { color: #273287; text-decoration: underline; }
  .vn-feed-dom img { width: 14px; height: 14px; border-radius: 3px; object-fit: contain; }
  .vn-feed-cmt { display: inline-flex; align-items: center; gap: 3px; color: #747990; text-decoration: none; }
  .vn-feed-cmt:hover { color: #273287; }
  .vn-feed-right { display: inline-flex; align-items: center; gap: 7px; flex-shrink: 0; margin-top: 1px; }
  .vn-cat-badge { display: inline-flex; align-items: center; padding: 2px 7px; border-radius: 5px; font-size: 10.5px; font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase; white-space: nowrap; }
  .vn-cat-badge.is-technical { background: #e6f7f2; color: #0f766e; border: 1px solid #bceee0; }
  .vn-cat-badge.is-opinion { background: #eef1fc; color: #273287; border: 1px solid #cfd6f2; }
  .vn-cat-badge.is-podcast { background: #f3eefa; color: #6d28d9; border: 1px solid #ddd6fe; }
  .vn-cat-badge.is-funding { background: #ecfdf5; color: #166534; border: 1px solid #c6f0d6; }
  .vn-feed-age { font-size: 11.5px; color: #747990; white-space: nowrap; }

  /* Dark mode for native Venture News pages */
  html[data-theme="dark"] .vn-native-body { background: #101218; color: #eceff7; }
  html[data-theme="dark"] .vn-topbar { background: #161923; border-bottom-color: #262b3b; }
  html[data-theme="dark"] .vn-brand, html[data-theme="dark"] .vn-today-title, html[data-theme="dark"] .vn-radar-name, html[data-theme="dark"] .vn-feed-title, html[data-theme="dark"] .vn-col-title, html[data-theme="dark"] .vn-feed-panel-head h2, html[data-theme="dark"] .vn-side-card h3 { color: #f1f3fa; }
  html[data-theme="dark"] .vn-theme-btn, html[data-theme="dark"] .vn-pill-link, html[data-theme="dark"] .vn-nav a.is-submit, html[data-theme="dark"] .vn-search { background: #1c202d; border-color: #2b3144; color: #d5daf0; }
  html[data-theme="dark"] .vn-panel, html[data-theme="dark"] .vn-col, html[data-theme="dark"] .vn-radar-card, html[data-theme="dark"] .vn-feed-panel, html[data-theme="dark"] .vn-side-card { background: #161923; border-color: #262b3b; }
  html[data-theme="dark"] .vn-col-head, html[data-theme="dark"] .vn-feed-panel-head, html[data-theme="dark"] .vn-seg, html[data-theme="dark"] .vn-sort-group { background: #1b1f2c; border-color: #262b3b; }
  html[data-theme="dark"] .vn-toolbar, html[data-theme="dark"] .vn-radar-card, html[data-theme="dark"] .vn-feed-row, html[data-theme="dark"] .vn-foot { border-color: #242938; }
  html[data-theme="dark"] .vn-radar-card:hover, html[data-theme="dark"] .vn-feed-row:hover { background: #1b1f2c; }
  html[data-theme="dark"] .vn-radar-desc { color: #c7cde0; }
  html[data-theme="dark"] .vn-seg-btn.is-active { background: #262b3b; color: #f1f3fa; }
  html[data-theme="dark"] .vn-chip { background: #1b1f2c; border-color: #2b3144; color: #d5daf0; }
  html[data-theme="dark"] .vn-domain-pill { background: #1d2842; border-color: #2e3f68; color: #93b4ff; }
  @media (max-width: 1080px) {
    .vn-today-split { grid-template-columns: minmax(0, 1fr); }
  }
  @media (max-width: 720px) {
    .vn-today-deck, .vn-today-all { grid-template-columns: minmax(0, 1fr); padding: 10px; gap: 10px; }
    .vn-today-title { font-size: 19px; }
  }
  .vn-crumb { display: flex; align-items: center; gap: 6px; font-size: 12.5px; color: #65687a; margin: 0 0 12px; }
  .vn-crumb a { color: #65687a; text-decoration: none; }
  .vn-crumb a:hover { color: #3b49b8; text-decoration: underline; }

  /* Native VN Toolbar Shell (matches homepage right-hand Funding Radar) */
  .vn-panel { background: #ffffff; border: 1px solid #e4e7f2; border-radius: 13px; box-shadow: 0 1px 2px rgba(20,24,48,0.03); min-width: 0; max-width: 100%; }
  .vn-toolbar { padding: 12px 14px; display: flex; flex-direction: column; gap: 10px; border-bottom: 1px solid #eceff7; }
  .vn-toolbar-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; min-width: 0; }
  .vn-seg { display: inline-flex; align-items: center; gap: 2px; padding: 3px; background: #f1f3f9; border: 1px solid #e4e7f2; border-radius: 9px; max-width: 100%; overflow-x: auto; scrollbar-width: none; }
  .vn-seg::-webkit-scrollbar, .vn-sort-group::-webkit-scrollbar { display: none; }
  .vn-seg-btn { appearance: none; border: 0; background: transparent; color: #4c5166; font-family: inherit; font-weight: 600; font-size: 12.5px; line-height: 1; padding: 6px 11px; border-radius: 6px; cursor: pointer; white-space: nowrap; }
  .vn-seg-btn:hover { color: #111322; }
  .vn-seg-btn.is-active { background: #ffffff; color: #111322; box-shadow: 0 1px 2px rgba(17,19,34,0.08); }
  .vn-sort-group { display: inline-flex; align-items: center; gap: 2px; padding: 3px; background: #f1f3f9; border: 1px solid #e4e7f2; border-radius: 9px; max-width: 100%; overflow-x: auto; scrollbar-width: none; }
  .vn-sort-btn { appearance: none; border: 0; background: transparent; color: #4c5166; font-family: inherit; font-weight: 600; font-size: 12.5px; line-height: 1; padding: 6px 10px; border-radius: 6px; cursor: pointer; white-space: nowrap; }
  .vn-sort-btn.is-active { background: #181a24; color: #ffffff; }
  .vn-search { display: inline-flex; align-items: center; gap: 7px; padding: 0 10px; height: 34px; background: #ffffff; border: 1px solid #dfe2ee; border-radius: 8px; flex: 1 1 220px; max-width: 340px; min-width: 0; }
  .vn-search input { border: 0; outline: 0; background: transparent; font-family: inherit; font-weight: 500; font-size: 13px; color: #111322; width: 100%; min-width: 0; }
  .vn-search input::placeholder { color: #8c90a4; }

  /* Native VN VC Fund Cards Grid (/portfolios) */
  .vn-fund-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; padding: 14px; align-items: start; }
  .vn-fund-card { display: flex; flex-direction: column; min-width: 0; background: #ffffff; border: 1px solid #e4e7f2; border-radius: 12px; overflow: hidden; box-shadow: 0 1px 2px rgba(20,24,48,0.03); transition: border-color 140ms ease, box-shadow 140ms ease; }
  .vn-fund-card:hover { border-color: #c5cde8; box-shadow: 0 6px 18px rgba(20,24,48,0.06); }
  .vn-fund-card.is-deep { border-color: #cfd6f2; }
  .vn-fund-top { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; padding: 14px 14px 10px; text-decoration: none; color: inherit; }
  .vn-fund-top:hover { text-decoration: none; }
  .vn-fund-id { display: flex; align-items: center; gap: 11px; min-width: 0; flex: 1; }
  .vn-fund-logo { width: 38px; height: 38px; border-radius: 9px; border: 1px solid #e4e7f2; background: #ffffff; object-fit: contain; padding: 4px; flex-shrink: 0; }
  .vn-fund-mono { width: 38px; height: 38px; border-radius: 9px; border: 1px solid #d7dcf0; background: #eef1fc; color: #273287; font-weight: 800; font-size: 14px; display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; }
  .vn-fund-name { font-weight: 700; font-size: 15px; color: #111322; line-height: 1.25; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .vn-fund-top:hover .vn-fund-name { color: #3b49b8; }
  .vn-fund-loc { display: inline-flex; align-items: center; gap: 4px; font-size: 12px; color: #65687a; margin-top: 2px; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .vn-fund-meta { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 0 14px 10px; font-size: 12px; color: #5b6075; }
  .vn-fund-meta strong { font: 700 12.5px/1 ui-monospace, SFMono-Regular, Menlo, monospace; color: #111322; }
  .vn-fund-sample { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 0 14px 12px; }
  .vn-fund-sample-chip { display: inline-flex; align-items: center; gap: 5px; padding: 3px 7px; border-radius: 6px; background: #fafbfe; border: 1px solid #eceff7; font-size: 11.5px; font-weight: 500; color: #35384a; text-decoration: none; max-width: 100%; }
  .vn-fund-sample-chip:hover { border-color: #cfd6f2; color: #273287; background: #f2f4fd; text-decoration: none; }
  .vn-fund-sample-chip img { width: 13px; height: 13px; border-radius: 3px; object-fit: contain; }
  .vn-fund-actions { display: flex; align-items: center; gap: 8px; padding: 10px 12px; background: #fafbfe; border-top: 1px solid #eceff7; }
  .vn-fund-cta { flex: 1; display: inline-flex; align-items: center; justify-content: center; gap: 6px; height: 34px; padding: 0 12px; border-radius: 8px; background: #3b49b8; color: #ffffff !important; font-family: inherit; font-weight: 600; font-size: 12.5px; text-decoration: none !important; white-space: nowrap; transition: background-color 130ms ease; }
  .vn-fund-cta:hover { background: #2f3b9e; color: #ffffff !important; text-decoration: none !important; }
  .vn-fund-card:not(.is-deep) .vn-fund-cta { background: #eef1fc; color: #273287 !important; border: 1px solid #cfd6f2; }
  .vn-fund-card:not(.is-deep) .vn-fund-cta:hover { background: #3b49b8; color: #ffffff !important; border-color: #3b49b8; }
  .vn-fund-expand { display: inline-flex; align-items: center; gap: 4px; height: 34px; padding: 0 10px; border-radius: 8px; border: 1px solid #dfe2ee; background: #ffffff; color: #35384a; font-family: inherit; font-weight: 600; font-size: 12px; cursor: pointer; white-space: nowrap; transition: border-color 120ms ease, background-color 120ms ease, color 120ms ease; }
  .vn-fund-expand:hover { border-color: #3b49b8; color: #273287; background: #f3f5fc; }
  .vn-fund-expand svg { transition: transform 150ms ease; }
  .vn-fund-card.is-expanded .vn-fund-expand { border-color: #cfd6f2; background: #eef1fc; color: #273287; }
  .vn-fund-card.is-expanded .vn-fund-expand svg { transform: rotate(180deg); }
  .vn-fund-mini { display: none; border-top: 1px solid #eceff7; background: #ffffff; }
  .vn-fund-card.is-expanded .vn-fund-mini { display: block; }
  .vn-fund-mini-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; padding: 9px 13px; border-bottom: 1px solid #f0f2f8; text-decoration: none; color: inherit; transition: background-color 110ms ease; }
  .vn-fund-mini-row:last-child { border-bottom: 0; }
  .vn-fund-mini-row:hover { background: #fafbfe; text-decoration: none; }
  @media (max-width: 1080px) { .vn-fund-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media (max-width: 720px) { .vn-fund-grid { grid-template-columns: minmax(0, 1fr); padding: 10px; gap: 10px; } }

  /* Native VN Deck Columns */
  .vn-deck-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(335px, 1fr)); gap: 14px; padding: 14px; }
  .vn-col { display: flex; flex-direction: column; min-width: 0; background: #ffffff; border: 1px solid #e4e7f2; border-radius: 11px; overflow: hidden; box-shadow: 0 1px 2px rgba(20,24,48,0.025); }
  .vn-col-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 10px 13px; background: #fafbfe; border-bottom: 1px solid #eceff7; text-decoration: none; color: #111322; }
  .vn-col-head:hover { background: #f3f5fc; text-decoration: none; }
  .vn-col-title { display: inline-flex; align-items: center; gap: 7px; font-weight: 700; font-size: 14.5px; color: #111322; min-width: 0; }
  .vn-col-cnt { font: 600 12px var(--font-mono, ui-monospace, monospace); color: #747990; }
  .vn-col-sub { padding: 8px 13px; border-bottom: 1px solid #f0f2f8; display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; font-size: 12px; color: #5b6075; }
  .vn-col-row { display: block; padding: 11px 13px; border-bottom: 1px solid #f0f2f8; text-decoration: none; color: inherit; transition: background-color 120ms ease; }
  .vn-col-row:last-of-type { border-bottom: 0; }
  .vn-col-row:hover { background: #fafbfe; text-decoration: none; }
  .vn-col-foot { margin-top: auto; display: flex; align-items: center; justify-content: space-between; padding: 9px 13px; border-top: 1px solid #eceff7; background: #fafbfe; font-size: 12.5px; font-weight: 600; color: #35384a; text-decoration: none; }
  .vn-col-foot:hover { color: #3b49b8; background: #f3f5fc; text-decoration: none; }

  /* Native VN Badges & Pills (exact Pic 1 style) */
  .vn-fav { width: 20px; height: 20px; border-radius: 5px; border: 1px solid #e4e7f2; background: #fff; flex-shrink: 0; object-fit: contain; }
  .vn-amt { font: 700 13.5px/1.2 ui-monospace, SFMono-Regular, Menlo, monospace; color: #111322; white-space: nowrap; }
  .vn-amt.is-seed { color: #a85507; }
  .vn-amt.is-series-a { color: #0f766e; }
  .vn-amt.is-series-b { color: #3b49b8; }
  .vn-amt.is-growth { color: #6d28d9; }
  .vn-sub-date { font: 500 11.5px/1.2 ui-monospace, SFMono-Regular, Menlo, monospace; color: #747990; }
  .vn-sec-pill { display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 5px; font-family: inherit; font-weight: 600; font-size: 11px; line-height: 1.25; white-space: nowrap; text-decoration: none; }
  .vn-domain-pill { display: inline-flex; align-items: center; gap: 4px; padding: 3px 8px; border-radius: 7px; background: #eef4ff; border: 1px solid #d5e2ff; color: #2b54c8; font: 600 11.5px/1.2 ui-monospace, SFMono-Regular, Menlo, monospace; text-decoration: none; white-space: nowrap; }
  .vn-domain-pill:hover { background: #e1ebff; border-color: #b4cbff; text-decoration: none; }
  .vn-src-pill { display: inline-flex; align-items: center; gap: 3px; padding: 2px 7px; border-radius: 6px; background: #eef4ff; border: 1px solid #d5e2ff; color: #2b54c8; font: 600 11px/1.2 ui-monospace, SFMono-Regular, Menlo, monospace; text-decoration: none; white-space: nowrap; }
  .vn-src-pill:hover { background: #e1ebff; text-decoration: none; }
  .vn-entry-pill { display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 5px; font-family: inherit; font-weight: 600; font-size: 11px; line-height: 1.25; white-space: nowrap; }
  .vn-vc-top-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(260px, 370px); gap: 18px; align-items: start; }
  .vn-vc-top-grid.no-offices { grid-template-columns: minmax(0, 1fr); }
  .vn-offices-box { background: #fafbfe; border: 1px solid #e7eaf3; border-radius: 10px; padding: 10px 12px; }
  .vn-offices-eyebrow { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: #65687a; margin: 0 0 7px; display: flex; align-items: center; justify-content: space-between; }
  .vn-offices-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 5px; }
  .vn-office-link { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; padding: 5px 7px; border-radius: 7px; text-decoration: none; color: #35384a; font-size: 12px; line-height: 1.35; transition: background-color 120ms ease, color 120ms ease; }
  .vn-office-link:hover { background: #eef1fc; color: #111322; text-decoration: none; }
  .vn-office-main { display: flex; align-items: flex-start; gap: 6px; min-width: 0; }
  .vn-office-link strong { color: #111322; font-weight: 600; }
  .vn-office-addr { color: #5b6075; }
  .vn-office-map { flex-shrink: 0; font-size: 11px; font-weight: 600; color: #2b54c8; opacity: 0.75; white-space: nowrap; margin-top: 1px; }
  .vn-office-link:hover .vn-office-map { opacity: 1; }
  .vn-vc-metrics-row { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; margin-top: 12px; }
  .vn-vc-metric { display: inline-flex; align-items: baseline; gap: 5px; padding: 5px 10px; border-radius: 8px; background: #fafbfe; border: 1px solid #e7eaf3; }
  .vn-vc-metric strong { font: 800 15px/1 ui-monospace, SFMono-Regular, Menlo, monospace; color: #111322; }
  .vn-vc-metric span { font-size: 12px; color: #65687a; }
  .vn-stage-compare { display: grid; grid-template-columns: minmax(0, 1fr) 24px minmax(0, 1fr); gap: 10px; align-items: center; margin-top: 14px; padding-top: 14px; border-top: 1px solid #eceff7; }
  .vn-stage-arrow { display: flex; align-items: center; justify-content: center; color: #9ea3b8; font-size: 16px; font-weight: 700; user-select: none; }
  .vn-stage-box { background: #fafbfe; border: 1px solid #e7eaf3; border-radius: 10px; padding: 11px 13px; cursor: pointer; transition: border-color 140ms ease, background-color 140ms ease; }
  .vn-stage-box:hover { border-color: #cfd6f2; background: #f6f8fe; }
  .vn-stage-box-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin-bottom: 8px; }
  .vn-stage-box-title { font-size: 12.5px; font-weight: 700; color: #111322; }
  .vn-stage-box-sub { font-size: 11px; color: #65687a; }
  .vn-stage-track { display: flex; width: 100%; height: 8px; border-radius: 999px; overflow: hidden; background: #e8ebf4; gap: 2px; margin-bottom: 10px; }
  .vn-stage-cells { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; }
  .vn-stage-cell { background: #ffffff; border: 1px solid #eceff7; border-radius: 7px; padding: 6px 8px; min-width: 0; }
  .vn-stage-cell.is-zero { opacity: 0.48; }
  .vn-stage-cell-top { display: flex; align-items: center; gap: 5px; font-size: 11px; font-weight: 600; color: #4c5166; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .vn-stage-dot { width: 7px; height: 7px; border-radius: 2px; flex-shrink: 0; }
  .vn-stage-cell-val { display: flex; align-items: baseline; gap: 4px; margin-top: 3px; }
  .vn-stage-cell-pct { font: 800 14.5px/1.1 ui-monospace, SFMono-Regular, Menlo, monospace; color: #111322; }
  .vn-stage-cell-cnt { font: 500 11px/1 ui-monospace, SFMono-Regular, Menlo, monospace; color: #747990; }
  .vn-entry-pill.is-seed { background: #fef7ec; color: #a85507; border: 1px solid #f7dfba; }
  .vn-entry-pill.is-series-a { background: #ecfdf5; color: #0f766e; border: 1px solid #c6f0e3; }
  .vn-entry-pill.is-series-b { background: #eef1fc; color: #273287; border: 1px solid #cfd6f2; }
  .vn-entry-pill.is-growth { background: #f5f3ff; color: #6d28d9; border: 1px solid #ddd6fe; }

  /* Show Page Multi-Column Deck (fuller vertical records inside ~360px columns) */
  .vn-show-grid { display: grid; grid-template-columns: minmax(0, 1fr) 270px; gap: 16px; align-items: start; margin-top: 14px; }
  .vn-port-deck { display: grid; grid-template-columns: repeat(auto-fill, minmax(350px, 1fr)); gap: 14px; padding: 14px; align-items: start; }
  .vn-port-all-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(350px, 1fr)); gap: 14px; padding: 14px; align-items: start; }
  .vn-col-item { padding: 12px 13px; border-bottom: 1px solid #eef0f7; background: #ffffff; transition: background-color 120ms ease; }
  .vn-col-item:last-of-type { border-bottom: 0; }
  .vn-col-item:hover { background: #fcfcfe; }
  .vn-port-all-grid .vn-col-item { border: 1px solid #e4e7f2; border-radius: 11px; box-shadow: 0 1px 2px rgba(20,24,48,0.025); }
  .vn-mini-rounds { display: grid; gap: 4px; margin-top: 8px; }
  .vn-mini-rnd { padding: 5px 8px; border: 1px solid #e8ebf4; border-radius: 6px; background: #fafbfe; font-size: 11.5px; line-height: 1.32; min-width: 0; overflow-wrap: anywhere; }
  .vn-mini-rnd.is-vc { background: #f2f4fd; border-color: #cfd6f2; }
  .vn-mini-rnd-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap; }
  .vn-mini-rnd-left { display: inline-flex; align-items: baseline; gap: 5px; flex-wrap: wrap; min-width: 0; }
  .vn-mini-rnd-inv { margin-top: 2px; font-size: 11px; color: #5b6075; line-height: 1.3; }
  .vn-col-more { width: 100%; appearance: none; border: 0; border-top: 1px solid #eceff7; background: #fafbfe; padding: 9px 13px; display: flex; align-items: center; justify-content: space-between; font-family: inherit; font-size: 12.5px; font-weight: 600; color: #35384a; cursor: pointer; }
  .vn-col-more:hover { background: #f3f5fc; color: #3b49b8; }
  .vn-comp-card { padding: 14px 16px; border-bottom: 1px solid #eceff7; }
  .vn-comp-card:last-child { border-bottom: 0; }
  .vn-rnd-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; padding: 6px 10px; border: 1px solid #e7eaf3; border-radius: 7px; font-size: 12px; line-height: 1.35; background: #fafbfe; min-width: 0; overflow-wrap: anywhere; }
  .vn-rnd-row.is-vc { background: #f2f4fd; border-color: #cfd6f2; }
  .vn-stage-track { display: flex; width: 100%; height: 6px; border-radius: 999px; overflow: hidden; background: #eceef6; gap: 1px; }
  .vn-side-card { background: #ffffff; border: 1px solid #e4e7f2; border-radius: 12px; padding: 14px 15px; margin-bottom: 14px; }
  .vn-side-card h3 { margin: 0 0 10px; font-size: 13.5px; font-weight: 700; color: #111322; }
  .vn-chip-wrap { display: flex; flex-wrap: wrap; gap: 5px; }
  .vn-chip { display: inline-flex; align-items: center; gap: 4px; padding: 3px 8px; border-radius: 6px; border: 1px solid #e4e7f2; background: #fafbfe; color: #272b3c; font-size: 12px; font-weight: 500; text-decoration: none; }
  .vn-chip:hover { border-color: #3b49b8; color: #273287; background: #eef1fc; text-decoration: none; }
  .vn-foot { max-width: 1180px; margin: 24px auto 0; padding: 16px 24px 36px; border-top: 1px solid #e4e7f2; display: flex; justify-content: space-between; flex-wrap: wrap; gap: 10px; font-size: 12.5px; color: #65687a; }
  .vn-foot a { color: #5b6075; text-decoration: none; }
  .vn-foot a:hover { color: #3b49b8; text-decoration: underline; }

  @media (max-width: 900px) {
    .vn-show-grid { grid-template-columns: minmax(0, 1fr); }
    .vn-vc-top-grid { grid-template-columns: minmax(0, 1fr); gap: 12px; }
    .vn-stage-compare { grid-template-columns: minmax(0, 1fr); gap: 10px; }
    .vn-stage-arrow { display: none; }
    .vn-deck-grid, .vn-port-deck, .vn-port-all-grid { grid-template-columns: minmax(0, 1fr); }
  }
  @media (max-width: 720px) {
    .vn-topbar-inner { padding: 7px 12px; gap: 8px; justify-content: flex-start; overflow-x: auto; scrollbar-width: none; }
    .vn-topbar-inner::-webkit-scrollbar { display: none; }
    .vn-topbar-left { flex-shrink: 0; min-width: auto; }
    .vn-brand { font-size: 15px; }
    .vn-brand img { width: 22px; height: 22px; }
    .vn-nav a { height: 28px; padding: 0 9px; font-size: 12.5px; }
    .vn-sister, .vn-login-btn { height: 28px; padding: 0 9px; font-size: 12px; }
    .vn-wrap { padding: 14px 12px 36px; }
    .vn-stage-cells { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .vn-toolbar { padding: 10px 11px; gap: 8px; }
    .vn-deck-grid, .vn-port-deck, .vn-port-all-grid { padding: 10px; gap: 10px; }
    .vn-comp-card { padding: 12px 12px; }
    .vn-search { max-width: none; flex: 1 1 100%; }
  }
"""

def _vn_sector_style(sec: str) -> tuple[str, str, str]:
    s = (sec or "").lower()
    if "defense" in s or "space" in s: return ("#fdf2f2", "#991b1b", "#f8d7da")
    if "climate" in s or "energy" in s or "industr" in s: return ("#ecfdf5", "#166534", "#c6f0d6")
    if "bio" in s or "health" in s: return ("#f0fdfa", "#0f766e", "#bceee6")
    if "robot" in s or "hardware" in s or "physical" in s: return ("#fefce8", "#92400e", "#f7e6a3")
    if "fintech" in s or "bank" in s: return ("#ecfeff", "#155e75", "#bae6fd")
    if "cyber" in s or "security" in s: return ("#f5f3ff", "#5b21b6", "#ddd6fe")
    if "dev" in s or "infra" in s: return ("#eef1fc", "#273287", "#cfd6f2")
    if "commerce" in s or "logistics" in s: return ("#fff7ed", "#9a3412", "#fed7aa")
    return ("#f1f3f9", "#35384a", "#e1e4ef")

def _vn_stage_cls(bucket: str) -> str:
    b = (bucket or "").lower()
    if "seed" in b: return "is-seed"
    if "series a" in b: return "is-series-a"
    if "series b" in b: return "is-series-b"
    return "is-growth"

def _vn_stage_svg(cls: str) -> str:
    if cls == "is-seed":
        return '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="#a85507" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 20h10"/><path d="M10 20c5.5-2.5.8-6.4 3-10"/><path d="M9.5 9.4c1.1.8 1.8 2.2 2.3 3.7-2 .4-3.5.4-4.8-.3-1.2-.6-2.3-1.9-3-4.2 2.8-.5 4.4 0 5.5.8z"/><path d="M14.1 6a7 7 0 0 0-1.1 4c1.9-.1 3.3-.6 4.3-1.4 1-1 1.6-2.3 1.7-4.6-2.7.1-4 1-4.9 2z"/></svg>'
    if cls == "is-series-a":
        return '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="#0f766e" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 14a1 1 0 0 1-.78-1.63l9.9-10.2a.5.5 0 0 1 .86.46l-1.92 6.02A1 1 0 0 0 13 10h7a1 1 0 0 1 .78 1.63l-9.9 10.2a.5.5 0 0 1-.86-.46l1.92-6.02A1 1 0 0 0 11 14z"/></svg>'
    if cls == "is-series-b":
        return '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="#3b49b8" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/><path d="m22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65"/><path d="m22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65"/></svg>'
    return '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="#6d28d9" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/><polyline points="16 7 22 7 22 13"/></svg>'

def render_vn_native_layout(
    *,
    title: str,
    description: str,
    canonical_path: str,
    body_html: str,
    json_ld: Optional[list[dict[str, Any]]] = None,
    noindex: bool = False,
    og_image: Optional[str] = None,
    active_nav: str = "portfolios",
    wide: bool = False,
) -> str:
    canonical = f"{SITE_URL}{canonical_path}"
    og_img_url = og_image if (og_image and og_image.startswith("http")) else f"{SITE_URL}{og_image or '/og/default.png'}"
    robots_meta = "noindex,follow" if noindex else "index,follow"
    ld_scripts = "".join(
        f'<script type="application/ld+json">{json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")}</script>'
        for obj in (json_ld or [])
    )
    port_cls = ' class="is-active" aria-current="page"' if active_nav == "portfolios" else ""
    home_cls = ' class="is-active" aria-current="page"' if active_nav == "home" else ""
    wrap_cls = "vn-wrap is-wide" if wide else "vn-wrap"
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="referrer" content="origin">
  <meta name="robots" content="{robots_meta}">
  <title>{esc(title)}</title>
  <meta name="description" content="{esc(description)}">
  <link rel="canonical" href="{esc(canonical)}">
  <link rel="alternate" type="application/rss+xml" title="Venture News RSS" href="/rss">
  <link rel="shortcut icon" href="/vn-logo.svg">
  <meta property="og:site_name" content="{SITE_NAME}">
  <meta property="og:type" content="website">
  <meta property="og:title" content="{esc(title)}">
  <meta property="og:description" content="{esc(description)}">
  <meta property="og:url" content="{esc(canonical)}">
  <meta property="og:image" content="{esc(og_img_url)}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{esc(title)}">
  <meta name="twitter:description" content="{esc(description)}">
  <meta name="twitter:image" content="{esc(og_img_url)}">
  <script>try{{if(localStorage.getItem('venture-news.theme.v1')==='dark')document.documentElement.setAttribute('data-theme','dark');}}catch(_){{}}</script>
  {ld_scripts}
  <style>{VN_NATIVE_PORTFOLIO_CSS}</style>
  <script defer src="/pulse.js"></script>
</head>
<body class="vn-native-body">
  <header class="vn-topbar">
    <div class="vn-topbar-inner">
      <div class="vn-topbar-left">
        <a class="vn-brand" href="/"><img src="/vn-logo.svg" alt=""><span>Venture News</span></a>
        <button id="vn-theme-toggle" class="vn-theme-btn" type="button" aria-label="Toggle dark mode"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg></button>
        <nav class="vn-nav" aria-label="Primary navigation">
          <a href="/"{home_cls}><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/></svg><span>Home</span></a>
          <a href="/portfolios"{port_cls}><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M16 20V4a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/><rect width="20" height="14" x="2" y="6" rx="2"/></svg><span>Portfolios</span></a>
          <a href="/chat"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/></svg><span>Chat</span></a>
          <a href="/submit" class="is-submit"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="M12 5v14"/></svg><span>Submit</span></a>
        </nav>
      </div>
      <div class="vn-topbar-right">
        <a class="vn-sister is-tn" href="https://tradernews.fyi" target="_blank" rel="noopener"><span>Trader News</span><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 17 17 7"/><path d="M7 7h10v10"/></svg></a>
        <a class="vn-sister is-ml" href="https://mlnews.fyi" target="_blank" rel="noopener"><span>ML News</span><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 17 17 7"/><path d="M7 7h10v10"/></svg></a>
        <a class="vn-sister is-f1" href="https://f1news.fyi" target="_blank" rel="noopener"><span>F1 News</span><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 17 17 7"/><path d="M7 7h10v10"/></svg></a>
        <a class="vn-login-btn" href="/login">Sign in</a>
      </div>
    </div>
  </header>
  <main class="{wrap_cls}">
    {body_html}
  </main>
  <footer class="vn-foot">
    <div><a href="/">Venture News</a> · Global startup funding rounds, founder essays &amp; VC portfolios</div>
    <div style="display:flex;gap:14px;flex-wrap:wrap">
      <a href="/">Live Radar</a>
      <a href="/today">Today</a>
      <a href="/archive">Archive</a>
      <a href="/this-week">This Week</a>
      <a href="/portfolios">Portfolios</a>
      <a href="/startups">Startups</a>
      <a href="/sectors">Sectors</a>
      <a href="/sources">Sources</a>
      <a href="/rss">RSS</a>
    </div>
  </footer>
  <script>(function(){{var b=document.getElementById('vn-theme-toggle');if(!b)return;var sun='<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>';var moon='<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>';var sync=function(){{b.innerHTML=document.documentElement.getAttribute('data-theme')==='dark'?sun:moon;}};sync();b.addEventListener('click',function(){{var d=document.documentElement.getAttribute('data-theme')==='dark';if(d){{document.documentElement.removeAttribute('data-theme');try{{localStorage.setItem('venture-news.theme.v1','light');}}catch(_){{}}}}else{{document.documentElement.setAttribute('data-theme','dark');try{{localStorage.setItem('venture-news.theme.v1','dark');}}catch(_){{}}}}sync();}});}})();</script>
  <script src="/analytics.js" defer></script>
  <script src="/portfolios-menu.js" defer></script>
</body>
</html>"""


KNOWN_VC_DOMAINS: dict[str, str] = {
    "index-ventures": "indexventures.com",
    "benchmark": "benchmark.com",
    "point-nine-capital": "pointnine.com",
    "sequoia-capital": "sequoiacap.com",
    "y-combinator": "ycombinator.com",
    "andreessen-horowitz": "a16z.com",
    "accel": "accel.com",
    "general-catalyst": "generalcatalyst.com",
    "lightspeed-venture-partners": "lsvp.com",
    "bessemer-venture-partners": "bvp.com",
    "thrive-capital": "thrivecap.com",
    "insight-partners": "insightpartners.com",
    "coatue": "coatue.com",
    "coatue-management": "coatue.com",
    "salesforce-ventures": "salesforceventures.com",
    "sv-angel": "svangel.com",
    "dst-global": "dst-global.com",
    "kleiner-perkins": "kleinerperkins.com",
    "lux-capital": "luxcapital.com",
    "tiger-global-management": "tigerglobal.com",
    "redpoint-ventures": "redpoint.com",
    "founders-fund": "foundersfund.com",
    "ivp": "ivp.com",
    "khosla-ventures": "khoslaventures.com",
    "menlo-ventures": "menlovc.com",
    "dcvc": "dcvc.com",
    "nvidia": "nvidia.com",
    "balderton-capital": "balderton.com",
    "altimeter-capital": "altimeter.com",
    "gv": "gv.com",
    "google-ventures": "gv.com",
    "nea": "nea.com",
    "new-enterprise-associates": "nea.com",
    "creandum": "creandum.com",
    "t-rowe-price": "troweprice.com",
    "greenoaks": "greenoaks.com",
    "peak-xv-partners": "peakxv.com",
    "spark-capital": "sparkcapital.com",
    "ribbit-capital": "ribbitcap.com",
    "goldman-sachs": "goldmansachs.com",
    "seedcamp": "seedcamp.com",
    "crv": "crv.com",
    "tcv": "tcv.com",
    "general-atlantic": "generalatlantic.com",
    "felicis": "felicis.com",
    "union-square-ventures": "usv.com",
    "headline": "headline.com",
    "valor-equity-partners": "valorep.com",
    "battery-ventures": "battery.com",
    "radical-ventures": "radical.vc",
    "gic": "gic.com.sg",
    "8vc": "8vc.com",
    "lead-edge-capital": "leadedge.com",
    "bpifrance": "bpifrance.com",
    "fj-labs": "fjlabs.com",
    "kima-ventures": "kimaventures.com",
    "blackrock": "blackrock.com",
    "atreides-management": "atreidesmgmt.com",
    "amplify-partners": "amplifypartners.com",
    "temasek": "temasek.com.sg",
    "greylock": "greylock.com",
    "greylock-partners": "greylock.com",
    "northzone": "northzone.com",
    "eclipse": "eclipse.vc",
    "b-capital": "b.capital",
    "alven": "alven.co",
    "fidelity": "fidelity.com",
    "bain-capital-ventures": "baincapitalventures.com",
    "sofina": "sofinagroup.com",
    "atomico": "atomico.com",
    "first-round-capital": "firstround.com",
    "eight-roads-ventures": "eightroads.com",
    "hv-capital": "hvcapital.com",
    "speedinvest": "speedinvest.com",
    "iconiq-growth": "iconiqcapital.com",
    "iconiq": "iconiqcapital.com",
    "hummingbird-ventures": "hummingbird.vc",
    "boxgroup": "boxgroup.com",
    "initialized-capital": "initialized.com",
    "root-ventures": "root.vc",
    "acton-capital": "actoncapital.com",
    "goodwater-capital": "goodwatercap.com",
    "sapphire-ventures": "sapphireventures.com",
    "norwest-venture-partners": "nvp.com",
    "conviction": "conviction.com",
    "baillie-gifford": "bailliegifford.com",
    "softbank": "softbank.com",
    "paradigm": "paradigm.xyz",
}

KNOWN_VC_REGIONS: dict[str, str] = {
    "balderton-capital": "UK & Europe",
    "creandum": "UK & Europe",
    "seedcamp": "UK & Europe",
    "northzone": "UK & Europe",
    "alven": "UK & Europe",
    "bpifrance": "UK & Europe",
    "kima-ventures": "UK & Europe",
    "atomico": "UK & Europe",
    "hv-capital": "UK & Europe",
    "speedinvest": "UK & Europe",
    "hummingbird-ventures": "UK & Europe",
    "acton-capital": "UK & Europe",
    "sofina": "UK & Europe",
    "baillie-gifford": "UK & Europe",
    "point-nine-capital": "UK & Europe",
    "index-ventures": "Global (UK/EU & US)",
}

def _vc_domain_for(slug: str, website: str = "") -> str:
    dom = domain_of(website) if website else ""
    if dom:
        return dom
    return KNOWN_VC_DOMAINS.get(slug, "")


class VentureSEO:
    def __init__(self, connect_fn: Callable[[], sqlite3.Connection]):
        self.connect = connect_fn
        self._cache_lock = threading.Lock()
        self._rounds_cache: dict[str, Any] = {"ts": 0.0, "data": None}
        self._inv_cache: dict[str, Any] = {"ts": 0.0, "rounds_id": None, "data": None}

    def _load_all_rounds(self) -> list[dict[str, Any]]:
        now = time.time()
        cached = self._rounds_cache.get("data")
        if cached is not None and (now - self._rounds_cache["ts"]) < 45.0:
            return cached
        with self._cache_lock:
            now = time.time()
            cached = self._rounds_cache.get("data")
            if cached is not None and (now - self._rounds_cache["ts"]) < 45.0:
                return cached
            with self.connect() as conn:
                rows = conn.execute(
                    """
                    SELECT r.id, r.company_slug, r.announced_date, r.amount_usd, r.amount_display,
                           r.stage, r.stage_group, r.valuation_usd, r.valuation_display,
                           r.lead_investors_json, r.investors_json, r.founders_json,
                           r.summary, r.news_links_json, r.source,
                           c.name, c.domain, c.website, c.description, c.short_description,
                           c.sector, c.hq, c.founded_year, c.favicon_url
                    FROM funding_rounds r
                    JOIN companies c ON c.slug = r.company_slug
                    ORDER BY r.announced_date DESC, COALESCE(r.amount_usd, 0) DESC
                    """
                ).fetchall()
            out = []
            for row in rows:
                d = dict(row)
                d["lead_investors"] = parse_json_list(d.get("lead_investors_json", ""))
                d["investors"] = parse_json_list(d.get("investors_json", ""))
                d["founders"] = parse_json_list(d.get("founders_json", ""))
                d["news_links"] = parse_json_list(d.get("news_links_json", ""))
                out.append(d)
            self._rounds_cache = {"ts": time.time(), "data": out}
            return out

    def _load_vc_profiles(self) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
        profiles: dict[str, dict[str, Any]] = {}
        alias_map: dict[str, str] = {}
        try:
            with self.connect() as conn:
                rows = conn.execute("SELECT * FROM vc_profiles").fetchall()
            for row in rows:
                d = dict(row)
                d["aliases"] = parse_json_list(d.get("aliases_json") or "")
                d["focus_stages"] = parse_json_list(d.get("focus_stages_json") or "")
                d["focus_sectors"] = parse_json_list(d.get("focus_sectors_json") or "")
                d["offices"] = parse_json_list(d.get("offices_json") or "")
                profiles[d["slug"]] = d
                alias_map[d["slug"]] = d["slug"]
                alias_map[slugify(d["name"])] = d["slug"]
                for al in d["aliases"]:
                    if al:
                        alias_map[slugify(al)] = d["slug"]
        except Exception:
            pass
        return profiles, alias_map

    @staticmethod
    def _entry_bucket(stage_str: str, stage_group_str: str = "") -> str:
        s = (stage_str or stage_group_str or "").strip().lower()
        if any(k in s for k in ("pre-seed", "preseed", "seed", "angel")):
            return "Pre-Seed & Seed"
        if "series a" in s or s == "a":
            return "Series A"
        if "series b" in s or s == "b":
            return "Series B"
        return "Growth / C+"

    @staticmethod
    def _stage_rank(stage_str: str, stage_group_str: str = "") -> int:
        b = VentureSEO._entry_bucket(stage_str, stage_group_str)
        return {"Pre-Seed & Seed": 0, "Series A": 1, "Series B": 2, "Growth / C+": 3}.get(b, 3)

    def _build_investor_index(self, rounds: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        now = time.time()
        rid = id(rounds)
        cached = self._inv_cache.get("data")
        if cached is not None and self._inv_cache.get("rounds_id") == rid and (now - self._inv_cache["ts"]) < 45.0:
            return cached
        with self._cache_lock:
            now = time.time()
            cached = self._inv_cache.get("data")
            if cached is not None and self._inv_cache.get("rounds_id") == rid and (now - self._inv_cache["ts"]) < 45.0:
                return cached
            inv_map = self._compute_investor_index(rounds)
            self._inv_cache = {"ts": time.time(), "rounds_id": rid, "data": inv_map}
            return inv_map

    def _compute_investor_index(self, rounds: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        profiles, alias_map = self._load_vc_profiles()
        by_company: dict[str, list[dict[str, Any]]] = {}
        for r in rounds:
            by_company.setdefault(r["company_slug"], []).append(r)
        for cs, rlist in by_company.items():
            rlist.sort(key=lambda x: ((x.get("announced_date") or "9999-99-99"), self._stage_rank(x.get("stage") or "", x.get("stage_group") or "")))

        inv_map: dict[str, dict[str, Any]] = {}
        # Pre-seed enriched VC profiles even if they have few rounds
        for pslug, prof in profiles.items():
            inv_map[pslug] = {
                "slug": pslug,
                "name": prof["name"],
                "profile": prof,
                "rounds": [],
                "company_slugs": set(),
                "companies": [],
                "lead_count": 0,
                "total_usd": 0.0,
                "sectors": Counter(),
                "stages": Counter(),
                "entry_stages": Counter(),
                "co_investors": Counter(),
                "co_investor_slugs": {},
            }

        for r in rounds:
            lead_slugs = {alias_map.get(slugify(x), slugify(x)) for x in r["lead_investors"] if str(x or "").strip()}
            all_raw = list(dict.fromkeys(r["lead_investors"] + r["investors"]))
            round_slugs: list[tuple[str, str]] = []
            seen_rs: set[str] = set()
            for raw_name in all_raw:
                nm = str(raw_name or "").strip()
                if not nm or len(nm) < 2:
                    continue
                c_slug = alias_map.get(slugify(nm), slugify(nm))
                if c_slug in seen_rs:
                    continue
                seen_rs.add(c_slug)
                canon_name = profiles[c_slug]["name"] if c_slug in profiles else nm
                round_slugs.append((c_slug, canon_name))

            for slug, name in round_slugs:
                if slug not in inv_map:
                    inv_map[slug] = {
                        "slug": slug,
                        "name": name,
                        "profile": profiles.get(slug),
                        "rounds": [],
                        "company_slugs": set(),
                        "companies": [],
                        "lead_count": 0,
                        "total_usd": 0.0,
                        "sectors": Counter(),
                        "stages": Counter(),
                        "entry_stages": Counter(),
                        "co_investors": Counter(),
                        "co_investor_slugs": {},
                    }
                entry = inv_map[slug]
                entry["rounds"].append(r)
                entry["company_slugs"].add(r["company_slug"])
                if slug in lead_slugs:
                    entry["lead_count"] += 1
                if r.get("amount_usd"):
                    entry["total_usd"] += float(r["amount_usd"])
                if r.get("sector"):
                    entry["sectors"][r["sector"]] += 1
                if r.get("stage_group"):
                    entry["stages"][r["stage_group"]] += 1
                for o_slug, o_name in round_slugs:
                    if o_slug != slug:
                        entry["co_investors"][o_name] += 1
                        entry["co_investor_slugs"][o_name] = o_slug

        # Compute per-company entry-stage & multi-round portfolio dossiers for each investor
        for slug, entry in inv_map.items():
            portfolio = []
            for c_slug in entry["company_slugs"]:
                all_c_rounds = by_company.get(c_slug) or []
                if not all_c_rounds:
                    continue
                vc_rounds = []
                for cr in all_c_rounds:
                    r_invs = {alias_map.get(slugify(x), slugify(x)) for x in (cr["lead_investors"] + cr["investors"]) if str(x or "").strip()}
                    if slug in r_invs:
                        r_leads = {alias_map.get(slugify(x), slugify(x)) for x in cr["lead_investors"] if str(x or "").strip()}
                        vc_rounds.append((cr, slug in r_leads))
                if not vc_rounds:
                    continue
                first_r, led_entry = vc_rounds[0]
                follow_ons = [x[0] for x in vc_rounds[1:]]
                ebucket = self._entry_bucket(first_r.get("stage") or "", first_r.get("stage_group") or "")
                entry["entry_stages"][ebucket] += 1
                latest_r = all_c_rounds[-1]
                highest_r = max(all_c_rounds, key=lambda x: (self._stage_rank(x.get("stage") or "", x.get("stage_group") or ""), x.get("announced_date") or ""))
                cbucket = self._entry_bucket(highest_r.get("stage") or "", highest_r.get("stage_group") or "")
                tot_raised = sum(float(x.get("amount_usd") or 0) for x in all_c_rounds)
                # Gather unique co-investors across rounds where this VC participated
                co_list: list[tuple[str, str]] = []
                seen_co: set[str] = set()
                for vr, _ in vc_rounds:
                    for raw_i in (vr["lead_investors"] + vr["investors"]):
                        oslug = alias_map.get(slugify(raw_i), slugify(raw_i))
                        if oslug and oslug != slug and oslug not in seen_co:
                            seen_co.add(oslug)
                            oname = profiles[oslug]["name"] if oslug in profiles else str(raw_i).strip()
                            co_list.append((oslug, oname))
                portfolio.append({
                    "company_slug": c_slug,
                    "name": latest_r["name"],
                    "website": latest_r.get("website") or "",
                    "favicon_url": latest_r.get("favicon_url") or "",
                    "description": latest_r.get("description") or latest_r.get("short_description") or latest_r.get("summary") or "",
                    "short_description": latest_r.get("short_description") or "",
                    "sector": latest_r.get("sector") or "AI & Software",
                    "hq": latest_r.get("hq") or "",
                    "total_raised_usd": tot_raised,
                    "first_round": first_r,
                    "latest_round": latest_r,
                    "led_entry": led_entry,
                    "entry_bucket": ebucket,
                    "current_bucket": cbucket,
                    "entry_rank": self._stage_rank(first_r.get("stage") or "", first_r.get("stage_group") or ""),
                    "follow_ons": follow_ons,
                    "all_rounds": all_c_rounds,
                    "vc_round_ids": {vr["id"] for vr, _ in vc_rounds},
                    "latest_date": latest_r.get("announced_date") or "",
                    "co_investors": co_list,
                })
            portfolio.sort(key=lambda x: (x["latest_date"], x["total_raised_usd"]), reverse=True)
            entry["companies"] = portfolio
        return inv_map

    def _round_card_html(self, r: dict[str, Any]) -> str:
        c_slug = r["company_slug"]
        short_d = r.get("short_description") or r.get("description") or r.get("summary") or ""
        if len(short_d) > 150:
            short_d = short_d[:147].rstrip() + "…"
        sec = r.get("sector") or "AI & Software"
        sec_slug = slugify(sec)
        stage_grp = r.get("stage_group") or "Seed"
        stage_slug = STAGE_GROUP_TO_SLUG.get(stage_grp, "seed")
        leads = r.get("lead_investors") or r.get("investors") or []
        lead_html = ""
        if leads:
            lead_name = str(leads[0])
            lead_html = f'<span>Lead: <a href="/investor/{esc(slugify(lead_name))}">{esc(lead_name)}</a></span>'
        site_html = ""
        if r.get("website"):
            site_html = f'<a href="{esc(with_ref(r["website"]))}" target="_blank" rel="noopener">{esc(domain_of(r["website"]) or "Website")} ↗</a>'
        hq_html = f'<span>{esc(r["hq"])}</span>' if r.get("hq") else ""
        date_html = f'<span>{esc(fmt_date(r.get("announced_date", "")))}</span>' if r.get("announced_date") else ""
        return (
            '<div class="seo-row-card">'
            '<div>'
            f'<div class="seo-row-title"><a href="/startup/{esc(c_slug)}">{esc(r["name"])}</a></div>'
            f'<div class="seo-row-desc">{esc(short_d)}</div>'
            '<div class="seo-row-meta">'
            f'<a href="/stage/{esc(stage_slug)}">{esc(r.get("stage") or stage_grp)}</a>'
            f'<a href="/sector/{esc(sec_slug)}">{esc(sec)}</a>'
            f'{lead_html}{hq_html}{date_html}{site_html}'
            '</div>'
            '</div>'
            f'<div class="seo-amt">{esc(r.get("amount_display") or fmt_usd_clean(r.get("amount_usd")))}</div>'
            '</div>'
        )

    def handle(self, path: str, query: dict[str, list[str]]) -> Optional[tuple[int, str, str]]:
        """Return (status, content_type, body) if path is an SEO/RSS/sitemap route, else None."""
        clean_path = "/" + path.strip("/") if path != "/" else "/"

        if clean_path == "/robots.txt":
            return 200, "text/plain; charset=utf-8", self.render_robots()
        if clean_path == "/llms.txt":
            return 200, "text/plain; charset=utf-8", self.render_llms_txt(full=False)
        if clean_path == "/llms-full.txt":
            return 200, "text/plain; charset=utf-8", self.render_llms_txt(full=True)
        if clean_path == INDEXNOW_PATH:
            return 200, "text/plain; charset=utf-8", INDEXNOW_KEY
        if clean_path == "/sitemap.xml":
            return 200, "application/xml; charset=utf-8", self.render_sitemap()
        if clean_path in ("/rss", "/feed", "/feed.xml"):
            return 200, "application/rss+xml; charset=utf-8", self.render_rss(None)
        if clean_path.startswith("/rss/topic/"):
            tslug = unquote(clean_path.split("/", 3)[3]).strip().lower()
            if tslug.endswith(".xml"):
                tslug = tslug[:-4]
            return self.render_topic_rss(tslug)
        if clean_path.startswith("/rss/source/"):
            sdom = unquote(clean_path.split("/", 3)[3]).strip().lower()
            if sdom.endswith(".xml"):
                sdom = sdom[:-4]
            return self.render_source_rss(sdom)
        if clean_path.startswith("/rss/"):
            cat = clean_path.split("/", 2)[2].lower()
            if cat in ("funding", "opinions", "technical", "podcasts"):
                return 200, "application/rss+xml; charset=utf-8", self.render_rss(cat)
            return 404, "text/plain; charset=utf-8", "Unknown RSS feed"
        if clean_path == "/topics":
            return 200, "text/html; charset=utf-8", self.render_topics_page()
        if clean_path == "/sources":
            return 200, "text/html; charset=utf-8", self.render_sources_page()
        if clean_path.startswith("/source/"):
            sdom = unquote(clean_path.split("/", 2)[2]).strip().lower()
            return self.render_source_page(sdom)
        if clean_path == "/podcasts":
            return 200, "text/html; charset=utf-8", self.render_podcasts_page()
        if clean_path.startswith("/topic/"):
            tslug = unquote(clean_path.split("/", 2)[2]).strip().lower()
            return self.render_topic_page(tslug)
        if clean_path == "/startups":
            return 200, "text/html; charset=utf-8", self.render_startups_index()
        if clean_path.startswith("/startup/"):
            slug = clean_path.split("/", 2)[2]
            return self.render_startup_page(slug)
        if clean_path == "/portfolios":
            return 200, "text/html; charset=utf-8", self.render_portfolios_index()
        if clean_path == "/portfolios-menu.json":
            return 200, "application/json; charset=utf-8", self.render_portfolios_menu_json()
        if clean_path == "/investors":
            return 200, "text/html; charset=utf-8", self.render_investors_index()
        if clean_path.startswith("/investor/"):
            slug = clean_path.split("/", 2)[2]
            return self.render_investor_page(slug)
        if clean_path == "/sectors":
            return 200, "text/html; charset=utf-8", self.render_sectors_index()
        if clean_path.startswith("/sector/"):
            slug = clean_path.split("/", 2)[2]
            return self.render_sector_page(slug)
        if clean_path == "/stages":
            return 200, "text/html; charset=utf-8", self.render_stages_index()
        if clean_path.startswith("/stage/"):
            slug = clean_path.split("/", 2)[2]
            return self.render_stage_page(slug)
        if clean_path == "/regions":
            return 200, "text/html; charset=utf-8", self.render_regions_index()
        if clean_path.startswith("/region/"):
            slug = clean_path.split("/", 2)[2].lower()
            return self.render_region_page(slug)
        if clean_path == "/cities":
            return 200, "text/html; charset=utf-8", self.render_cities_index()
        if clean_path.startswith("/city/"):
            slug = clean_path.split("/", 2)[2].lower()
            return self.render_city_page(slug)
        if clean_path == "/biggest-rounds":
            return 200, "text/html; charset=utf-8", self.render_biggest_rounds_page()
        if clean_path == "/feed.json":
            return 200, "application/feed+json; charset=utf-8", self.render_json_feed()
        if clean_path == "/network.opml":
            return 200, "text/x-opml; charset=utf-8", self.render_network_opml()
        if clean_path == "/subscribe":
            return 200, "text/html; charset=utf-8", self.render_subscribe_page()
        if clean_path == "/today":
            return 200, "text/html; charset=utf-8", self.render_today_page()
        if clean_path == "/archive":
            return 200, "text/html; charset=utf-8", self.render_archive_page()
        if clean_path.startswith("/daily/"):
            iso_d = clean_path.split("/", 2)[2].strip()
            return self.render_daily_edition_page(iso_d)
        if clean_path == "/2026":
            return 200, "text/html; charset=utf-8", self.render_year_review_2026()
        if clean_path == "/this-week":
            return 200, "text/html; charset=utf-8", self.render_this_week_page()
        if clean_path.startswith("/og/") and clean_path.endswith(".png"):
            return self.render_og_image(clean_path[4:-4])
        if clean_path.startswith("/funding/"):
            ym = clean_path.split("/", 2)[2]
            return self.render_month_page(ym)
        return None

    def render_robots(self) -> str:
        return "\n".join([
            "User-agent: *",
            "Allow: /",
            "Disallow: /vote",
            "Disallow: /vote-url",
            "Disallow: /hide",
            "Disallow: /login",
            "Disallow: /oauth-",
            "Disallow: /p",
            "Disallow: /stats-data",
            "Disallow: /cohort-visit",
            "Disallow: /visited.json",
            "Disallow: /saved.json",
            "Disallow: /venture-click",
            "",
            f"Sitemap: {SITE_URL}/sitemap.xml",
            f"# LLMs / AI Answer Engines: {SITE_URL}/llms.txt",
            "",
        ])

    def render_llms_txt(self, full: bool = False) -> str:
        rounds = self._load_all_rounds()
        inv_map = self._build_investor_index(rounds)
        top_invs = sorted(inv_map.values(), key=lambda x: (len(x["rounds"]), x["lead_count"]), reverse=True)[:15]
        sec_counts = Counter(r.get("sector") or "AI & Software" for r in rounds)
        today = datetime.date.today().isoformat()
        lines = [
            f"# {SITE_NAME}",
            "",
            "> Free, daily-updated global startup funding radar, company dossiers, active VC investor tracker, and curated founder essays, technical deep dives, and VC podcasts.",
            "",
            f"- Site: {SITE_URL}/",
            f"- Full live funding digest for AI agents: {SITE_URL}/llms-full.txt",
            f"- Sitemap: {SITE_URL}/sitemap.xml",
            f"- RSS Feeds: {SITE_URL}/rss | {SITE_URL}/rss/funding | {SITE_URL}/rss/opinions | {SITE_URL}/rss/technical | {SITE_URL}/rss/podcasts",
            f"- Snapshot Date: {today} ({len(rounds)} verified global startup funding rounds tracked)",
            "",
            "## Core Directories",
            f"- [2026 Startup Funding Year in Review]({SITE_URL}/2026): Full 2026 global venture capital report — total raised, stage & sector breakdowns, top 25 biggest rounds, most active VCs, top startup cities, and curated essays & podcasts.",
            f"- [Follow & Feeds Hub (RSS, JSON Feed & Network OPML)]({SITE_URL}/subscribe): Subscribe to Venture News via RSS 2.0, JSON Feed 1.1 (`/feed.json`), or the 1-click 4-site news.fyi OPML bundle (`/network.opml`).",
            f"- [Startup Funding Today — Live Daily Briefing]({SITE_URL}/today): Newly announced global startup funding rounds today with capital totals, lead investors, and curated essays & podcasts.",
            f"- [Daily Funding Archive]({SITE_URL}/archive): Permanent date-stamped daily startup funding editions (`/daily/YYYY-MM-DD`) listing every verified round, capital total, active investor, and curated read from that date.",
            f"- [Startup Funding This Week]({SITE_URL}/this-week): Live 7-day funding report with total capital, stage/sector charts, and every verified deal.",
            f"- [Recently Funded Startups]({SITE_URL}/startups): Daily log of newly funded startups with plain-English descriptions, investors, and direct homepages.",
            f"- [Active VC Investors]({SITE_URL}/investors): Track which venture firms and lead investors are actively deploying capital.",
            f"- [Funding by Sector]({SITE_URL}/sectors): Startup rounds organized across {len(sec_counts)} industries.",
            f"- [Funding by Stage]({SITE_URL}/stages): Pre-Seed & Seed, Series A, Series B, and Series C+ hubs.",
            f"- [Funding by Region]({SITE_URL}/regions): US, Europe, UK, India, Israel, APAC, Canada, LATAM, and MENA/Africa hubs.",
            f"- [Funding by City]({SITE_URL}/cities): Dedicated startup funding hubs for San Francisco, New York, London, Bengaluru, Paris, Tokyo, Tel Aviv, São Paulo, Austin, Berlin, and 30+ global startup hubs.",
            f"- [Biggest Funding Rounds]({SITE_URL}/biggest-rounds): Leaderboard of the largest verified startup funding rounds.",
            f"- [VC Portfolios Directory]({SITE_URL}/portfolios): Deep VC portfolio dossiers with first-check entry-stage breakdowns, full multi-round startup timelines, and co-investor graphs across US, UK, and European funds.",
            f"- [Curated Startup & VC Podcasts]({SITE_URL}/podcasts): Daily curated founder & investor podcast directory with direct Spotify & Apple Podcasts links and dedicated RSS (`/rss/podcasts`).",
            f"- [Curated Startup & VC Topics]({SITE_URL}/topics): Dedicated topic archives and per-topic RSS feeds (`/topic/<slug>`, `/rss/topic/<slug>`) across AI agents, fintech, bio-health, robotics, defense-space, climate, and enterprise SaaS.",
            f"- [Curated Venture & Startup Sources Directory]({SITE_URL}/sources): Every VC blog, founder newsletter, startup press outlet, and technical engineering publication tracked on Venture News, with per-source archive pages (`/source/<domain>`) and RSS feeds (`/rss/source/<domain>`).",
            "",
            "## Sector Hubs",
        ]
        for sec, cnt in sec_counts.most_common():
            lines.append(f"- [{sec}]({SITE_URL}/sector/{slugify(sec)}): {cnt} funded startups")
        lines.extend(["", "## Stage Hubs"])
        for s_slug, s_label, _, s_desc in STAGE_HUBS:
            lines.append(f"- [{s_label}]({SITE_URL}/stage/{s_slug}): {s_desc}")
        lines.extend(["", "## Most Active Investors"])
        for inv in top_invs:
            lines.append(f"- [{inv['name']}]({SITE_URL}/investor/{inv['slug']}): {len(inv['rounds'])} rounds ({inv['lead_count']} led)")

        limit = 80 if full else 15
        lines.extend(["", f"## Latest Verified Startup Funding Rounds (Top {min(limit, len(rounds))})"])
        for r in rounds[:limit]:
            amt = r.get("amount_display") or fmt_usd_clean(r.get("amount_usd"))
            stg = r.get("stage") or r.get("stage_group") or "Funding"
            sec = r.get("sector") or "AI & Software"
            leads = ", ".join((r.get("lead_investors") or r.get("investors") or [])[:3]) or "Undisclosed"
            desc = (r.get("description") or r.get("short_description") or r.get("summary") or "").replace("\n", " ").strip()
            hq = f" | HQ: {r['hq']}" if r.get("hq") else ""
            lines.append(
                f"- **{r['name']}** ({amt}, {stg}, {sec}, {r.get('announced_date', '')}{hq}) — Lead: {leads}. {desc} "
                f"Dossier: {SITE_URL}/startup/{r['company_slug']}"
            )
        if full:
            arts = fetch_arc_articles()[:30]
            if arts:
                lines.extend(["", "## Latest Curated Essays, Technical Posts & Podcasts"])
                for a in arts:
                    lines.append(f"- [{a.get('title', '')}]({a.get('url', '')}) ({a.get('category', '')}, {a.get('source', '')})")
        lines.append("")
        return "\n".join(lines)

    def render_sitemap(self) -> str:
        rounds = self._load_all_rounds()
        today = datetime.date.today().isoformat()
        urls: list[tuple[str, str, str, str]] = [
            ("/", today, "hourly", "1.0"),
            ("/2026", today, "daily", "0.95"),
            ("/today", today, "hourly", "0.95"),
            ("/subscribe", today, "weekly", "0.85"),
            ("/archive", today, "daily", "0.85"),
            ("/this-week", today, "daily", "0.95"),
            ("/startups", today, "daily", "0.9"),
            ("/biggest-rounds", today, "daily", "0.85"),
            ("/regions", today, "daily", "0.85"),
            ("/cities", today, "daily", "0.85"),
            ("/portfolios", today, "daily", "0.9"),
            ("/investors", today, "daily", "0.8"),
            ("/sectors", today, "daily", "0.8"),
            ("/stages", today, "daily", "0.8"),
            ("/topics", today, "daily", "0.85"),
            ("/sources", today, "daily", "0.85"),
            ("/podcasts", today, "daily", "0.85"),
        ]
        for tslug, tinfo in self._top_topics(min_count=2, limit=80):
            urls.append((f"/topic/{quote(tslug)}", tinfo["latest_date"] or today, "daily", "0.75"))
        for sdom, sinfo in self._top_sources(min_count=2, limit=100):
            urls.append((f"/source/{quote(sdom)}", sinfo["latest_date"] or today, "daily", "0.75"))
        for d_iso in self._daily_edition_dates(rounds)[:30]:
            urls.append((f"/daily/{d_iso}", d_iso, "weekly", "0.75"))
        # Regions
        for r_slug, _, _ in REGION_HUBS:
            urls.append((f"/region/{r_slug}", today, "daily", "0.8"))
        # Cities with >= 3 funded startups (high-signal hubs only)
        city_map = self._build_city_index(rounds)
        for c in sorted(city_map.values(), key=lambda x: len(x["rounds"]), reverse=True):
            if len(c["rounds"]) >= 3:
                dt = (c["rounds"][0].get("announced_date") or today)[:10]
                urls.append((f"/city/{c['slug']}", dt, "daily", "0.8"))
        # Stages
        for slug, _, _, _ in STAGE_HUBS:
            urls.append((f"/stage/{slug}", today, "daily", "0.8"))
        # Sectors
        sector_latest: dict[str, str] = {}
        months: dict[str, str] = {}
        company_latest: dict[str, str] = {}
        for r in rounds:
            dt = (r.get("announced_date") or today)[:10]
            sec_s = slugify(r.get("sector") or "AI & Software")
            if sec_s not in sector_latest or dt > sector_latest[sec_s]:
                sector_latest[sec_s] = dt
            ym = dt[:7]
            if re.match(r"^\d{4}-\d{2}$", ym):
                if ym not in months or dt > months[ym]:
                    months[ym] = dt
            cs = r["company_slug"]
            if cs not in company_latest or dt > company_latest[cs]:
                company_latest[cs] = dt

        for sec_s, dt in sorted(sector_latest.items()):
            urls.append((f"/sector/{sec_s}", dt, "daily", "0.8"))
        for ym, dt in sorted(months.items(), reverse=True):
            urls.append((f"/funding/{ym}", dt, "daily", "0.7"))
        # Enriched VC dossiers (0.85) + active investors with >= 2 rounds (0.7)
        inv_map = self._build_investor_index(rounds)
        for inv in sorted(inv_map.values(), key=lambda x: (1 if x.get("profile") else 0, len(x["rounds"])), reverse=True):
            if inv.get("profile") or len(inv["rounds"]) >= 2:
                dt = (inv["rounds"][0].get("announced_date") or today)[:10] if inv["rounds"] else today
                prio = "0.85" if inv.get("profile") else "0.7"
                freq = "daily" if inv.get("profile") else "weekly"
                urls.append((f"/investor/{inv['slug']}", dt, freq, prio))
        # Every startup dossier
        for cs, dt in sorted(company_latest.items(), key=lambda kv: kv[1], reverse=True):
            urls.append((f"/startup/{cs}", dt, "weekly", "0.75"))

        lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
        for loc, lastmod, freq, prio in urls:
            lines.append(
                f"  <url><loc>{esc(SITE_URL + loc)}</loc><lastmod>{esc(lastmod)}</lastmod>"
                f"<changefreq>{freq}</changefreq><priority>{prio}</priority></url>"
            )
        lines.append("</urlset>")
        return "\n".join(lines)

    def render_rss(self, category: Optional[str]) -> str:
        articles = fetch_arc_articles()
        cat_map = {
            "funding": ("funding", "Venture News — Latest Startup Funding Rounds"),
            "opinions": ("opinion", "Venture News — Founder & VC Essays"),
            "technical": ("technical", "Venture News — Technical Deep Dives"),
            "podcasts": ("podcast", "Venture News — Founder & VC Podcasts"),
        }
        if category and category in cat_map:
            want_cat, feed_title = cat_map[category]
            filtered = [a for a in articles if (a.get("category") or "").lower() == want_cat or (want_cat == "podcast" and ("podcast" in [str(t).lower() for t in (a.get("tags") or [])] or "podcasts.apple.com" in str(a.get("url") or "").lower() or "open.spotify.com/" in str(a.get("url") or "").lower()))]
            self_url = f"{SITE_URL}/rss/{category}"
        else:
            feed_title = "Venture News — Startup Funding Rounds, Essays & Podcasts"
            filtered = articles
            self_url = f"{SITE_URL}/rss"

        items_xml = []
        for a in filtered[:60]:
            title = a.get("title") or "Untitled"
            link = a.get("url") or f"{SITE_URL}/"
            if a.get("id"):
                comments = f"{SITE_URL}/item?id={a['id']}"
            else:
                comments = SITE_URL
            ts = int(a.get("time") or time.time())
            pub_date = email.utils.formatdate(ts, usegmt=True)
            src = a.get("source") or domain_of(link)
            tags = a.get("tags") or []
            cat_tags = "".join(f"<category>{esc(t)}</category>" for t in tags[:5])
            desc = f"{src} — Read and discuss on Venture News." if src else "Read and discuss on Venture News."
            items_xml.append(
                f"    <item>\n"
                f"      <title>{esc(title)}</title>\n"
                f"      <link>{esc(link)}</link>\n"
                f"      <guid isPermaLink=\"false\">{esc(link)}</guid>\n"
                f"      <pubDate>{esc(pub_date)}</pubDate>\n"
                f"      <comments>{esc(comments)}</comments>\n"
                f"      <description>{esc(desc)}</description>\n"
                f"      {cat_tags}\n"
                f"    </item>"
            )
        # Fallback to SQLite funding rounds if Arc feed is temporarily empty
        if not items_xml:
            for r in self._load_all_rounds()[:40]:
                link = f"{SITE_URL}/startup/{r['company_slug']}"
                title = f"{r['name']} raises {r.get('amount_display') or fmt_usd_clean(r.get('amount_usd'))} ({r.get('stage')})"
                desc = r.get("description") or r.get("short_description") or r.get("summary") or ""
                try:
                    dt = datetime.datetime.fromisoformat(r["announced_date"][:10] + "T12:00:00+00:00")
                    pub_date = email.utils.format_datetime(dt, usegmt=True)
                except Exception:
                    pub_date = email.utils.formatdate(usegmt=True)
                items_xml.append(
                    f"    <item>\n"
                    f"      <title>{esc(title)}</title>\n"
                    f"      <link>{esc(link)}</link>\n"
                    f"      <guid isPermaLink=\"true\">{esc(link)}</guid>\n"
                    f"      <pubDate>{esc(pub_date)}</pubDate>\n"
                    f"      <description>{esc(desc)}</description>\n"
                    f"    </item>"
                )

        now_rfc = email.utils.formatdate(usegmt=True)
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">\n'
            "  <channel>\n"
            f"    <title>{esc(feed_title)}</title>\n"
            f"    <link>{esc(SITE_URL)}/</link>\n"
            f"    <atom:link href=\"{esc(self_url)}\" rel=\"self\" type=\"application/rss+xml\" />\n"
            "    <description>Daily global startup funding radar, founder essays, technical deep dives, and VC podcasts.</description>\n"
            "    <language>en-us</language>\n"
            f"    <lastBuildDate>{esc(now_rfc)}</lastBuildDate>\n"
            + "\n".join(items_xml)
            + "\n  </channel>\n</rss>\n"
        )

    def render_startup_page(self, slug: str) -> tuple[int, str, str]:
        with self.connect() as conn:
            comp = conn.execute("SELECT * FROM companies WHERE slug = ?", (slug,)).fetchone()
            if not comp:
                return 404, "text/html; charset=utf-8", render_layout(
                    title=f"Startup Not Found | {SITE_NAME}",
                    description="This startup dossier could not be found on Venture News.",
                    canonical_path=f"/startup/{slug}",
                    body_html='<div class="seo-hero"><h1 class="seo-h1">Startup not found</h1><p class="seo-sub">Browse all recently funded startups on <a href="/startups">Venture News</a>.</p></div>',
                    noindex=True,
                )
            comp_d = dict(comp)
            rounds = [dict(r) for r in conn.execute(
                "SELECT * FROM funding_rounds WHERE company_slug = ? ORDER BY announced_date DESC",
                (slug,),
            ).fetchall()]
            people = [dict(p) for p in conn.execute(
                "SELECT name, role, org, kind, url FROM people WHERE company_slug = ?",
                (slug,),
            ).fetchall()]
            peers = [dict(r) for r in conn.execute(
                """
                SELECT r.company_slug, r.announced_date, r.amount_usd, r.amount_display,
                       r.stage, r.stage_group, r.lead_investors_json, r.investors_json,
                       c.name, c.website, c.description, c.short_description, c.sector, c.hq
                FROM funding_rounds r
                JOIN companies c ON c.slug = r.company_slug
                WHERE c.sector = ? AND r.company_slug != ?
                ORDER BY r.announced_date DESC
                LIMIT 6
                """,
                (comp_d["sector"], slug),
            ).fetchall()]

        for r in rounds:
            r["lead_investors"] = parse_json_list(r.get("lead_investors_json", ""))
            r["investors"] = parse_json_list(r.get("investors_json", ""))
            r["founders"] = parse_json_list(r.get("founders_json", ""))
            r["news_links"] = parse_json_list(r.get("news_links_json", ""))

        latest = rounds[0] if rounds else {}
        amt_str = latest.get("amount_display") or fmt_usd_clean(latest.get("amount_usd"))
        stage_str = latest.get("stage") or latest.get("stage_group") or "Funding"
        stage_grp = (latest.get("stage_group") or "seed").lower()
        stage_slug = STAGE_GROUP_TO_SLUG.get(stage_grp, "seed")
        stage_grp_label = STAGE_GROUP_TO_LABEL.get(stage_grp, stage_str)
        sec = comp_d.get("sector") or "AI & Software"
        sec_slug = slugify(sec)
        total_raised = sum(float(r.get("amount_usd") or 0) for r in rounds)

        # Combine investors across all rounds
        leads_all: list[str] = []
        invs_all: list[str] = []
        for r in rounds:
            for x in r["lead_investors"]:
                if x and x not in leads_all:
                    leads_all.append(x)
            for x in r["investors"]:
                if x and x not in invs_all:
                    invs_all.append(x)
        co_invs = [x for x in invs_all if x not in leads_all]

        # Combine founders
        founders_list: list[tuple[str, str]] = []
        seen_p = set()
        for p in people:
            nm = (p.get("name") or "").strip()
            if nm and nm.lower() not in seen_p:
                seen_p.add(nm.lower())
                founders_list.append((nm, p.get("role") or ""))
        for r in rounds:
            for f in r["founders"]:
                nm = (f.get("name") if isinstance(f, dict) else str(f or "")).strip()
                role = (f.get("role") if isinstance(f, dict) else "") or ""
                if nm and nm.lower() not in seen_p:
                    seen_p.add(nm.lower())
                    founders_list.append((nm, role))

        # Combine press links + related Venture News articles
        news_items: list[tuple[str, str, str]] = []
        seen_urls = set()
        for r in rounds:
            for nl in r["news_links"]:
                if isinstance(nl, dict) and nl.get("url"):
                    u = nl["url"]
                    if u not in seen_urls:
                        seen_urls.add(u)
                        news_items.append((nl.get("title") or comp_d["name"], u, nl.get("source") or domain_of(u)))
        comp_name_l = comp_d["name"].lower()
        for a in fetch_arc_articles():
            t = (a.get("title") or "")
            syms = [str(s).lower() for s in (a.get("symbols") or [])]
            if comp_name_l in t.lower() or slug.replace("-", "") in syms or comp_name_l in syms:
                u = a.get("url") or ""
                if u and u not in seen_urls:
                    seen_urls.add(u)
                    news_items.append((t, u, a.get("source") or domain_of(u)))

        desc_full = comp_d.get("description") or comp_d.get("short_description") or latest.get("summary") or f"{comp_d['name']} is a {sec} startup."
        meta_desc = f"{comp_d['name']} raised {amt_str} ({stage_str})"
        if leads_all:
            meta_desc += f" led by {leads_all[0]}"
        meta_desc += f". {desc_full}"
        if len(meta_desc) > 160:
            meta_desc = meta_desc[:157].rstrip() + "…"
        page_title = f"{comp_d['name']} — {amt_str} {stage_str} Funding, Investors & Founders | {SITE_NAME}"

        fav_html = ""
        if comp_d.get("favicon_url"):
            fav_html = f'<img class="seo-fav" src="{esc(comp_d["favicon_url"])}" alt="" loading="lazy" referrerpolicy="no-referrer">'
        website_btn = ""
        if comp_d.get("website"):
            website_btn = f'<a class="seo-cta-btn" href="{esc(with_ref(comp_d["website"]))}" target="_blank" rel="noopener">Visit {esc(domain_of(comp_d["website"]) or comp_d["name"])} ↗</a>'

        _, alias_map_s = self._load_vc_profiles()
        def _inv_link(nm: str) -> str:
            sl = alias_map_s.get(slugify(nm), slugify(nm))
            return f'<a href="/investor/{esc(sl)}">{esc(nm)}</a>'
        rounds_rows = "".join(
            f"<tr>"
            f"<td>{esc(fmt_date(r.get('announced_date', '')))}</td>"
            f"<td><a href=\"/stage/{esc(STAGE_GROUP_TO_SLUG.get(r.get('stage_group') or 'Seed', 'seed'))}\">{esc(r.get('stage') or r.get('stage_group'))}</a></td>"
            f"<td><strong>{esc(r.get('amount_display') or fmt_usd_clean(r.get('amount_usd')))}</strong></td>"
            f"<td>{esc(r.get('valuation_display') or '—')}</td>"
            f"<td>"
            + (", ".join(f"<strong>{_inv_link(x)}</strong>" for x in r["lead_investors"][:3]) if r["lead_investors"] else "")
            + (" · Co: " if (r["lead_investors"] and [x for x in r["investors"] if x not in r["lead_investors"]]) else "")
            + (", ".join(_inv_link(x) for x in [x for x in r["investors"] if x not in r["lead_investors"]][:4]))
            + ("—" if not (r["lead_investors"] or r["investors"]) else "")
            + f"</td>"
            f"</tr>"
            for r in rounds
        )

        inv_chips = []
        for x in leads_all:
            inv_chips.append(f'<a class="seo-chip" href="/investor/{esc(slugify(x))}">★ {esc(x)} <span class="seo-chip-sub">Lead</span></a>')
        for x in co_invs:
            inv_chips.append(f'<a class="seo-chip" href="/investor/{esc(slugify(x))}">{esc(x)}</a>')
        inv_html = f'<div class="seo-chip-list">{"".join(inv_chips)}</div>' if inv_chips else '<p class="seo-row-desc">No investors publicly disclosed for this round.</p>'

        founders_html = ""
        if founders_list:
            f_chips = "".join(
                f'<span class="seo-chip">{esc(nm)}' + (f' <span class="seo-chip-sub">{esc(role)}</span>' if role else '') + '</span>'
                for nm, role in founders_list
            )
            founders_html = f'<div class="seo-card"><h2>Founders &amp; People</h2><div class="seo-chip-list">{f_chips}</div></div>'

        news_html = ""
        if news_items:
            n_rows = "".join(
                f'<div class="seo-row-card"><div><div class="seo-row-title"><a href="{esc(with_ref(u))}" target="_blank" rel="nofollow ugc noopener">{esc(t)}</a></div>'
                f'<div class="seo-row-meta"><span>{esc(src)}</span></div></div></div>'
                for t, u, src in news_items[:8]
            )
            news_html = f'<div class="seo-card"><h2>Press &amp; Coverage</h2><div class="seo-list">{n_rows}</div></div>'

        peers_html = ""
        if peers:
            for p in peers:
                p["lead_investors"] = parse_json_list(p.get("lead_investors_json", ""))
                p["investors"] = parse_json_list(p.get("investors_json", ""))
            peers_html = (
                f'<div class="seo-card"><h2>More {esc(sec)} Funding Rounds</h2>'
                f'<div class="seo-list">{"".join(self._round_card_html(p) for p in peers)}</div>'
                f'<p style="margin:12px 0 0;font-size:13px"><a href="/sector/{esc(sec_slug)}">View all {esc(sec)} startups →</a></p></div>'
            )

        ym = (latest.get("announced_date") or "")[:7]
        ym_pill = f'<a class="seo-pill" href="/funding/{esc(ym)}">{esc(fmt_date(latest.get("announced_date", "")))}</a>' if re.match(r"^\d{4}-\d{2}$", ym) else ""
        city_info = normalize_city(comp_d.get("hq") or "")
        if city_info:
            hq_pill = f'<a class="seo-pill" href="/city/{esc(city_info[0])}">{esc(comp_d["hq"])}</a>'
        elif comp_d.get("hq"):
            hq_pill = f'<span class="seo-pill">{esc(comp_d["hq"])}</span>'
        else:
            hq_pill = ""

        faq_pairs = [
            (
                f"How much funding has {comp_d['name']} raised?",
                f"{comp_d['name']} announced a {amt_str} {stage_str} funding round"
                + (f" on {fmt_date(latest.get('announced_date', ''))}" if latest.get("announced_date") else "")
                + (f", bringing tracked funding on Venture News to {fmt_usd_clean(total_raised)} across {len(rounds)} rounds." if len(rounds) > 1 and total_raised > 0 else "."),
            ),
            (
                f"Who invested in {comp_d['name']}?",
                (f"Lead investors include {', '.join(leads_all[:4])}" if leads_all else f"Investors in {comp_d['name']} include {', '.join((leads_all + co_invs)[:6])}")
                + (f", alongside {', '.join(co_invs[:5])}." if leads_all and co_invs else ".")
                if (leads_all or co_invs)
                else f"Specific investors for {comp_d['name']}'s {stage_str} round were not publicly disclosed.",
            ),
            (
                f"What does {comp_d['name']} do?",
                desc_full,
            ),
        ]
        if founders_list or comp_d.get("hq"):
            f_str = ", ".join(nm for nm, _ in founders_list[:5])
            ans = ""
            if f_str:
                ans += f"{comp_d['name']}'s leadership includes {f_str}."
            if comp_d.get("hq"):
                ans += (" " if ans else "") + f"The company is headquartered in {comp_d['hq']}."
            faq_pairs.append((f"Who founded {comp_d['name']} and where is it based?", ans))
        faq_html, faq_ld = render_faq_card_and_ld(faq_pairs)

        body = f"""
<nav class="seo-crumb" aria-label="Breadcrumb">
  <a href="/">Venture News</a><span>/</span>
  <a href="/startups">Startups</a><span>/</span>
  <a href="/sector/{esc(sec_slug)}">{esc(sec)}</a><span>/</span>
  <span>{esc(comp_d['name'])}</span>
</nav>
<section class="seo-hero">
  <div class="seo-hero-top">
    <div class="seo-title-row">
      {fav_html}
      <h1 class="seo-h1">{esc(comp_d['name'])}</h1>
    </div>
    {website_btn}
  </div>
  <p class="seo-sub">{esc(desc_full)}</p>
  <div class="seo-pills">
    <span class="seo-pill is-accent">{esc(amt_str)} · {esc(stage_str)}</span>
    <a class="seo-pill" href="/sector/{esc(sec_slug)}">{esc(sec)}</a>
    <a class="seo-pill" href="/stage/{esc(stage_slug)}">{esc(stage_grp_label)}</a>
    {hq_pill}
    {ym_pill}
  </div>
  <div class="seo-stats">
    <div class="seo-stat"><div class="seo-stat-k">Latest Round</div><div class="seo-stat-v">{esc(amt_str)}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Stage</div><div class="seo-stat-v">{esc(stage_str)}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Tracked Total</div><div class="seo-stat-v">{esc(fmt_usd_clean(total_raised) if total_raised > 0 else amt_str)}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Investors</div><div class="seo-stat-v">{len(leads_all) + len(co_invs)}</div></div>
  </div>
  {render_share_bar(
      f"{SITE_URL}/startup/{slug}",
      f"{comp_d['name']} raised {amt_str} ({stage_str})" + (f" led by {leads_all[0]}" if leads_all else "") + f" — {comp_d.get('short_description') or sec}",
      f"**{comp_d['name']}** — {amt_str} {stage_str}" + (f" (Lead: {', '.join(leads_all[:2])})" if leads_all else "") + f"\n{desc_full}\nDossier: {SITE_URL}/startup/{slug}",
  )}
</section>
<div class="seo-grid">
  <div>
    <div class="seo-card">
      <h2>Funding History</h2>
      <table class="seo-table">
        <thead><tr><th>Date</th><th>Stage</th><th>Amount</th><th>Valuation</th><th>Lead Investors</th></tr></thead>
        <tbody>{rounds_rows}</tbody>
      </table>
    </div>
    {faq_html}
    {news_html}
    {peers_html}
  </div>
  <aside>
    <div class="seo-card">
      <h2>Investors</h2>
      {inv_html}
    </div>
    {founders_html}
    <div class="seo-card">
      <h2>Explore Live Radar</h2>
      <p class="seo-row-desc" style="margin-bottom:12px">Track newly funded startups updated daily across all stages and sectors — no paywall.</p>
      <a class="seo-cta-btn" href="/?startup={esc(slug)}">Open in Live Radar →</a>
      <p class="seo-row-desc" style="margin-top:14px">Founder or investor? Spot an error or want to update this dossier? <a href="mailto:{SITE_EMAIL}?subject=Update%20{quote(comp_d['name'])}%20dossier">Email {SITE_EMAIL}</a>.</p>
    </div>
  </aside>
</div>"""

        org_ld: dict[str, Any] = {
            "@context": "https://schema.org",
            "@type": "Organization",
            "name": comp_d["name"],
            "description": desc_full,
        }
        if comp_d.get("website"):
            org_ld["url"] = comp_d["website"]
        if founders_list:
            org_ld["founder"] = [{"@type": "Person", "name": nm} for nm, _ in founders_list]
        crumb_ld = {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Venture News", "item": f"{SITE_URL}/"},
                {"@type": "ListItem", "position": 2, "name": "Startups", "item": f"{SITE_URL}/startups"},
                {"@type": "ListItem", "position": 3, "name": sec, "item": f"{SITE_URL}/sector/{sec_slug}"},
                {"@type": "ListItem", "position": 4, "name": comp_d["name"], "item": f"{SITE_URL}/startup/{slug}"},
            ],
        }
        lds = [org_ld, crumb_ld] + ([faq_ld] if faq_ld else [])
        return 200, "text/html; charset=utf-8", render_layout(
            title=page_title,
            description=meta_desc,
            canonical_path=f"/startup/{slug}",
            body_html=body,
            json_ld=lds,
            active_nav="startups",
            og_image=f"/og/startup/{slug}.png",
        )

    def _render_native_radar_explorer(
        self,
        *,
        rounds: list[dict[str, Any]],
        max_client_items: int,
        dom_prefix: str,
        search_placeholder: str,
        default_sort: str = "newest",
    ) -> tuple[str, str]:
        """Reusable root-homepage Funding Radar panel (Stages | Sectors | All + sort + search + See N more)."""
        subset = rounds[:max_client_items]
        by_stage: dict[str, list[dict[str, Any]]] = {"Seed": [], "Series A": [], "Series B": [], "Series C+": []}
        compact_rows = []
        for r in subset:
            sec = str(r.get("sector") or "AI & Software").strip()
            leads = [x for x in (r.get("lead_investors") or r.get("investors") or []) if x]
            bkt = self._stage_bucket_label(r.get("stage") or "", r.get("stage_group") or "")
            by_stage[bkt].append(r)
            name = str(r.get("name") or "").strip()
            slug = str(r.get("company_slug") or slugify(name))
            amt_usd = float(r.get("amount_usd") or 0)
            amt_disp = r.get("amount_display") or (fmt_usd_clean(amt_usd) if amt_usd > 0 else "Undisclosed")
            website = str(r.get("website") or "").strip()
            dom = self._norm_source_domain(website) or domain_of(website)
            city = str(r.get("city") or "").strip()
            country = str(r.get("country") or "").strip()
            loc = f"{city}, {country}" if (city and country and country.lower() not in city.lower()) else (city or country)
            sbg, sfg, sbd = _vn_sector_style(sec)
            compact_rows.append({
                "n": name,
                "s": slug,
                "a": round(amt_usd),
                "ad": amt_disp,
                "b": bkt,
                "sc": _vn_stage_cls(bkt),
                "sec": sec,
                "ss": self._short_sector_label(sec),
                "sbg": sbg,
                "sfg": sfg,
                "sbd": sbd,
                "inv": leads[0] if leads else "",
                "invs": slugify(leads[0]) if leads else "",
                "d": str(r.get("short_description") or "").strip(),
                "w": with_ref(website) if website else "",
                "dom": dom,
                "loc": loc,
                "dt": str(r.get("announced_date") or "")[:10],
                "md": self._short_date_md(r.get("announced_date") or ""),
                "q": f"{name} {sec} {bkt} {' '.join(leads)} {r.get('short_description') or ''} {loc}".lower(),
            })

        lucide_arrow = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>'
        lucide_search = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#8c90a4" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>'

        PER_COL = 10
        ssr_stage_cols = []
        for bkt in ("Seed", "Series A", "Series B", "Series C+"):
            items = by_stage[bkt]
            if not items:
                continue
            scls = _vn_stage_cls(bkt)
            col_usd = sum(float(x.get("amount_usd") or 0) for x in items)
            cards_html = "".join(self._native_radar_card_html(x) for x in items[:PER_COL])
            rem = len(items) - PER_COL
            more_btn = (
                f'<button type="button" class="vn-col-more" data-expand-col="stage:{esc(bkt)}">'
                f'<span>See {rem} more</span>{lucide_arrow}</button>'
                if rem > 0 else ""
            )
            ssr_stage_cols.append(
                f'<section class="vn-col">'
                f'<div class="vn-col-head">'
                f'<span class="vn-col-title">{_vn_stage_svg(scls)}<span>{esc(bkt)}</span><span class="vn-col-cnt">{len(items)}</span></span>'
                f'<span class="vn-amt {scls}">{esc(fmt_usd_clean(col_usd) if col_usd > 0 else "—")}</span>'
                f'</div>'
                f'{cards_html}{more_btn}'
                f'</section>'
            )

        data_json = json.dumps(compact_rows, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
        p = esc(dom_prefix)
        panel_html = f"""
<section class="vn-panel" id="{p}-radar">
  <div class="vn-toolbar">
    <div class="vn-toolbar-row">
      <div class="vn-seg" role="tablist" aria-label="Group funding rounds">
        <button type="button" class="vn-seg-btn is-active" data-radar-view="stages">Stages</button>
        <button type="button" class="vn-seg-btn" data-radar-view="sectors">Sectors</button>
        <button type="button" class="vn-seg-btn" data-radar-view="all">All</button>
      </div>
      <div class="vn-sort-group" aria-label="Sort funding rounds">
        <button type="button" class="vn-sort-btn{" is-active" if default_sort == "newest" else ""}" data-radar-sort="newest">Newest</button>
        <button type="button" class="vn-sort-btn{" is-active" if default_sort == "largest" else ""}" data-radar-sort="largest">Largest</button>
        <button type="button" class="vn-sort-btn{" is-active" if default_sort == "smallest" else ""}" data-radar-sort="smallest">Smallest</button>
      </div>
    </div>
    <div class="vn-toolbar-row" style="flex-wrap:nowrap">
      <label class="vn-search" style="max-width:none;flex:1">{lucide_search}<input id="{p}-search" type="search" placeholder="{esc(search_placeholder)}" autocomplete="off"></label>
      <span class="vn-col-cnt" id="{p}-count" style="white-space:nowrap;flex-shrink:0">{len(subset):,} rounds</span>
    </div>
  </div>
  <div class="vn-today-deck" id="{p}-mount">{"".join(ssr_stage_cols)}</div>
</section>"""

        script_html = f"""
<script id="{p}-data" type="application/json">{data_json}</script>
<script>(function(){{
  var dataEl = document.getElementById('{p}-data');
  var root = document.getElementById('{p}-radar');
  var mount = document.getElementById('{p}-mount');
  var cntEl = document.getElementById('{p}-count');
  if (!dataEl || !root || !mount) return;
  var ALL = [];
  try {{ ALL = JSON.parse(dataEl.textContent || '[]'); }} catch (_) {{ return; }}
  var view = 'stages', sort = '{default_sort}', q = '', expanded = {{}}, allLimit = 40;
  var STAGE_ORDER = ['Seed', 'Series A', 'Series B', 'Series C+'];
  var EXT_SVG = '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 7h10v10"/><path d="M7 17 17 7"/></svg>';
  var ARR_SVG = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>';
  var STAGE_ICO = {{
    'is-seed': '{_vn_stage_svg("is-seed")}',
    'is-series-a': '{_vn_stage_svg("is-series-a")}',
    'is-series-b': '{_vn_stage_svg("is-series-b")}',
    'is-growth': '{_vn_stage_svg("is-growth")}'
  }};
  function esc(s) {{ return String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }}
  function fmtUsd(n) {{
    if (!n || n <= 0) return '—';
    if (n >= 1e9) return '$' + (n / 1e9).toFixed(2).replace(/\\.?0+$/, '') + 'B';
    if (n >= 1e6) return '$' + (n / 1e6).toFixed(1).replace(/\\.0$/, '') + 'M';
    if (n >= 1e3) return '$' + Math.round(n / 1e3) + 'K';
    return '$' + Math.round(n);
  }}
  function cardHtml(r) {{
    var init = esc((r.n || 'S').slice(0, 1).toUpperCase());
    var fav = r.dom
      ? '<img class="vn-radar-logo" src="https://www.google.com/s2/favicons?domain=' + encodeURIComponent(r.dom) + '&sz=64" alt="" loading="lazy" onerror="this.outerHTML=\\'<span class=\\\\&quot;vn-radar-mono\\\\&quot;>' + init + '</span>\\'">'
      : '<span class="vn-radar-mono">' + init + '</span>';
    var inv = r.inv ? '<a class="vn-radar-inv" href="/investor/' + esc(r.invs) + '" title="' + esc(r.inv) + '">' + esc(r.inv) + '</a>' : '';
    var domPill = (r.w && r.dom) ? '<a class="vn-domain-pill" href="' + esc(r.w) + '" target="_blank" rel="nofollow ugc noopener"><span>' + esc(r.dom) + '</span>' + EXT_SVG + '</a>' : '';
    var loc = r.loc ? '<span class="vn-radar-city">' + esc(r.loc) + '</span>' : '';
    var dt = r.md ? '<div class="vn-sub-date">' + esc(r.md) + '</div>' : '';
    var desc = r.d ? '<p class="vn-radar-desc">' + esc(r.d) + '</p>' : '';
    return '<article class="vn-radar-card">' +
      '<div class="vn-radar-top"><div class="vn-radar-id">' + fav + '<div style="min-width:0;flex:1">' +
      '<a class="vn-radar-name" href="/startup/' + esc(r.s) + '">' + esc(r.n) + '</a>' +
      '<div class="vn-radar-meta"><a class="vn-sec-pill" href="/sector/' + esc(r.sec.toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'')) + '" style="background:' + r.sbg + ';color:' + r.sfg + ';border:1px solid ' + r.sbd + '">' + esc(r.ss) + '</a>' + inv + '</div>' +
      '</div></div><div class="vn-radar-right"><div class="vn-amt ' + r.sc + '">' + esc(r.ad) + '</div>' + dt + '</div></div>' +
      desc + '<div class="vn-radar-foot">' + domPill + loc + '</div></article>';
  }}
  function sortedList() {{
    var list = q ? ALL.filter(function(r){{ return r.q.indexOf(q) !== -1; }}) : ALL.slice();
    list.sort(function(a, b) {{
      if (sort === 'largest') return (b.a - a.a) || b.dt.localeCompare(a.dt);
      if (sort === 'smallest') {{
        var aa = a.a > 0 ? a.a : 1e15, bb = b.a > 0 ? b.a : 1e15;
        return (aa - bb) || b.dt.localeCompare(a.dt);
      }}
      return b.dt.localeCompare(a.dt) || (b.a - a.a);
    }});
    return list;
  }}
  function render() {{
    var list = sortedList();
    if (cntEl) cntEl.textContent = list.length.toLocaleString() + (list.length === 1 ? ' round' : ' rounds');
    if (!list.length) {{
      mount.className = '';
      mount.innerHTML = '<div style="padding:20px;color:#65687a;font-size:13.5px">No matching funding rounds.</div>';
      return;
    }}
    if (view === 'all') {{
      mount.className = 'vn-today-all';
      var slice = list.slice(0, allLimit);
      var rem = list.length - slice.length;
      mount.innerHTML = slice.map(cardHtml).join('') + (rem > 0 ? '<div style="grid-column:1/-1"><button type="button" class="vn-col-more" style="border:1px solid #e4e7f2;border-radius:10px" data-expand-all="1"><span>Show ' + Math.min(60, rem) + ' more (' + rem + ' remaining)</span>' + ARR_SVG + '</button></div>' : '');
      return;
    }}
    mount.className = 'vn-today-deck';
    var groups = {{}};
    list.forEach(function(r){{
      var k = view === 'stages' ? r.b : r.sec;
      (groups[k] = groups[k] || []).push(r);
    }});
    var keys = view === 'stages'
      ? STAGE_ORDER.filter(function(k){{ return groups[k] && groups[k].length; }})
      : Object.keys(groups).sort(function(a, b){{ return groups[b].length - groups[a].length; }});
    mount.innerHTML = keys.map(function(k){{
      var items = groups[k];
      var tot = items.reduce(function(acc, x){{ return acc + (x.a || 0); }}, 0);
      var expKey = view + ':' + k;
      var lim = expanded[expKey] ? items.length : 10;
      var shown = items.slice(0, lim);
      var rem = items.length - shown.length;
      var headLeft = view === 'stages'
        ? (STAGE_ICO[items[0].sc] || '') + '<span>' + esc(k) + '</span><span class="vn-col-cnt">' + items.length + '</span>'
        : '<span class="vn-sec-pill" style="background:' + items[0].sbg + ';color:' + items[0].sfg + ';border:1px solid ' + items[0].sbd + '">' + esc(items[0].ss) + '</span><span class="vn-col-cnt">' + items.length + '</span>';
      var amtCls = view === 'stages' ? ('vn-amt ' + items[0].sc) : 'vn-amt';
      var moreBtn = rem > 0 ? '<button type="button" class="vn-col-more" data-expand-col="' + esc(expKey) + '"><span>See ' + rem + ' more</span>' + ARR_SVG + '</button>' : '';
      return '<section class="vn-col"><div class="vn-col-head"><span class="vn-col-title">' + headLeft + '</span><span class="' + amtCls + '">' + esc(fmtUsd(tot)) + '</span></div>' + shown.map(cardHtml).join('') + moreBtn + '</section>';
    }}).join('');
  }}
  root.addEventListener('click', function(ev){{
    var vBtn = ev.target.closest && ev.target.closest('[data-radar-view]');
    if (vBtn) {{
      view = vBtn.getAttribute('data-radar-view') || 'stages';
      root.querySelectorAll('[data-radar-view]').forEach(function(b){{ b.classList.toggle('is-active', b === vBtn); }});
      render(); return;
    }}
    var sBtn = ev.target.closest && ev.target.closest('[data-radar-sort]');
    if (sBtn) {{
      sort = sBtn.getAttribute('data-radar-sort') || 'newest';
      root.querySelectorAll('[data-radar-sort]').forEach(function(b){{ b.classList.toggle('is-active', b === sBtn); }});
      render(); return;
    }}
    var eBtn = ev.target.closest && ev.target.closest('[data-expand-col]');
    if (eBtn) {{
      expanded[eBtn.getAttribute('data-expand-col')] = true;
      render(); return;
    }}
    var aBtn = ev.target.closest && ev.target.closest('[data-expand-all]');
    if (aBtn) {{
      allLimit += 60;
      render(); return;
    }}
  }});
  var inp = document.getElementById('{p}-search');
  if (inp) inp.addEventListener('input', function(){{ q = (inp.value || '').trim().toLowerCase(); allLimit = 40; render(); }});
}})();</script>"""
        return panel_html, script_html

    def render_startups_index(self) -> str:
        rounds = self._load_all_rounds()
        rounds.sort(key=lambda r: (str(r.get("announced_date") or ""), float(r.get("amount_usd") or 0)), reverse=True)
        total_usd = sum(float(r.get("amount_usd") or 0) for r in rounds)
        months = sorted(
            {(r.get("announced_date") or "")[:7] for r in rounds if re.match(r"^\d{4}-\d{2}$", (r.get("announced_date") or "")[:7])},
            reverse=True,
        )
        sec_counts: Counter[str] = Counter()
        inv_counts: Counter[str] = Counter()
        for r in rounds:
            sec_counts[str(r.get("sector") or "AI & Software").strip()] += 1
            for inv in (r.get("lead_investors") or r.get("investors") or []):
                if inv:
                    inv_counts[inv] += 1

        month_chips = "".join(f'<a class="vn-chip" href="/funding/{esc(m)}">{esc(fmt_month(m))}</a>' for m in months[:12])
        stage_chips = "".join(f'<a class="vn-chip" href="/stage/{slug}">{esc(label)}</a>' for slug, label, _, _ in STAGE_HUBS)
        sec_chips = "".join(
            f'<a class="vn-chip" href="/sector/{esc(slugify(s))}"><span>{esc(s)}</span><span class="vn-col-cnt">{c}</span></a>'
            for s, c in sec_counts.most_common(12)
        )
        inv_chips = "".join(
            f'<a class="vn-chip" href="/investor/{esc(slugify(nm))}"><span>{esc(nm)}</span><span class="vn-col-cnt">{c}</span></a>'
            for nm, c in inv_counts.most_common(14)
        )

        nav_pills = (
            '<div class="vn-today-nav">'
            '<a class="vn-pill-link" href="/today">Today</a>'
            '<a class="vn-pill-link" href="/this-week">7-Day</a>'
            '<a class="vn-pill-link" href="/biggest-rounds">Biggest</a>'
            '<a class="vn-pill-link" href="/portfolios">Portfolios</a>'
            '</div>'
        )
        panel_html, script_html = self._render_native_radar_explorer(
            rounds=rounds,
            max_client_items=400,
            dom_prefix="vn-startups",
            search_placeholder=f"Filter latest {min(400, len(rounds)):,} startups, sectors, or investors...",
            default_sort="newest",
        )
        sub_line = f"<strong>{esc(fmt_usd_clean(total_usd))}</strong> across <strong>{len(rounds):,} verified rounds</strong> &middot; Seed through Series C+ (showing latest {min(400, len(rounds)):,})"
        col_ld = {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": f"Recently Funded Startups Directory — {SITE_NAME}",
            "url": f"{SITE_URL}/startups",
            "description": f"{len(rounds):,} verified global startup funding rounds totaling {fmt_usd_clean(total_usd)}.",
        }
        body = f"""
<nav class="vn-crumb"><a href="/">Venture News</a><span>/</span><span>Startups</span></nav>
<div class="vn-today-head">
  <div>
    <h1 class="vn-today-title">Recently Funded Startups</h1>
    <p class="vn-today-sub">{sub_line}</p>
  </div>
  {nav_pills}
</div>
<div class="vn-show-grid" style="margin-top:0">
  {panel_html}
  <aside>
    <section class="vn-side-card"><h3>By Stage</h3><div class="vn-chip-wrap">{stage_chips}</div></section>
    <section class="vn-side-card"><h3>Monthly Archives</h3><div class="vn-chip-wrap">{month_chips}</div></section>
    <section class="vn-side-card"><h3>Top Sectors</h3><div class="vn-chip-wrap">{sec_chips}</div></section>
    <section class="vn-side-card"><h3>Most Active Investors</h3><div class="vn-chip-wrap">{inv_chips}</div></section>
  </aside>
</div>
{script_html}"""
        return render_vn_native_layout(
            title=f"Recently Funded Startups Directory (Updated Daily) | {SITE_NAME}",
            description="Browse newly funded startups worldwide updated daily — Seed to Series C+ rounds, lead investors, founders, and direct company websites.",
            canonical_path="/startups",
            body_html=body,
            json_ld=[col_ld],
            active_nav="",
            wide=True,
        )

    def render_portfolios_menu_json(self) -> str:
        rounds = self._load_all_rounds()
        inv_map = self._build_investor_index(rounds)
        all_invs = [x for x in inv_map.values() if len(x["companies"]) >= 1]

        def _pack(inv: dict[str, Any]) -> dict[str, Any]:
            prof = inv.get("profile") or {}
            e_counts = inv["entry_stages"]
            top_e = e_counts.most_common(1)[0][0] if e_counts else "Seed"
            scls = _vn_stage_cls(top_e)
            short_stg = top_e.replace("Pre-Seed & ", "")
            vc_dom = _vc_domain_for(inv["slug"], prof.get("website") or "")
            fav = f"https://www.google.com/s2/favicons?domain={quote(vc_dom)}&sz=64" if vc_dom else ""
            offices = prof.get("offices") or []
            if offices and isinstance(offices[0], dict):
                city = str(offices[0].get("city") or "").strip()
            else:
                city = str(prof.get("hq") or "").strip()
            latest_dt = max((c.get("latest_date") or "" for c in inv["companies"]), default="")
            return {
                "slug": inv["slug"],
                "name": inv["name"],
                "companies": len(inv["companies"]),
                "rounds": len(inv["rounds"]),
                "stage": short_stg,
                "stage_cls": scls,
                "city": city,
                "favicon": fav,
                "enriched": bool(prof),
                "latest_date": latest_dt,
                "updated_at": str(prof.get("updated_at") or ""),
            }

        # Top funds: enriched deep dossiers first (by company count), then highest-activity funds
        top_sorted = sorted(
            all_invs,
            key=lambda x: (bool(x.get("profile")), len(x["companies"]), x["lead_count"]),
            reverse=True,
        )
        top_items = [_pack(x) for x in top_sorted[:5]]
        top_slugs = {x["slug"] for x in top_items[:3]}

        # Newest: most recently updated/added funds NOT already in top 5 (so every section shows distinct VCs!)
        top_all_slugs = {x["slug"] for x in top_items}
        newest_enriched = sorted(
            [x for x in all_invs if x.get("profile") and x["slug"] not in top_all_slugs],
            key=lambda x: (str((x.get("profile") or {}).get("updated_at") or ""), len(x["companies"])),
            reverse=True,
        )
        newest_active = sorted(
            [x for x in all_invs if x["slug"] not in top_all_slugs and len(x["companies"]) >= 2],
            key=lambda x: (max((c.get("latest_date") or "" for c in x["companies"]), default=""), len(x["companies"])),
            reverse=True,
        )
        newest_pick: list[dict[str, Any]] = []
        seen_new: set[str] = set()
        for src_list in (newest_enriched, newest_active):
            for x in src_list:
                if len(newest_pick) >= 4:
                    break
                if x["slug"] not in seen_new:
                    seen_new.add(x["slug"])
                    newest_pick.append(_pack(x))

        # Discover (Random) pool: 40 active funds (>=3 companies) excluding top 5 & newest
        exclude_disc = top_all_slugs | seen_new
        disc_candidates = sorted(
            [x for x in all_invs if len(x["companies"]) >= 3 and x["slug"] not in exclude_disc],
            key=lambda x: (len(x["companies"]), x["lead_count"]),
            reverse=True,
        )[:40]
        discover_pool = [_pack(x) for x in disc_candidates]

        return json.dumps({
            "ok": True,
            "total_vcs": len(all_invs),
            "top": top_items,
            "newest": newest_pick,
            "discover_pool": discover_pool,
        })

    def render_portfolios_index(self) -> str:
        rounds = self._load_all_rounds()
        inv_map = self._build_investor_index(rounds)
        # Unified VC grid: all deep dossiers first, then all active venture funds with >=3 companies
        grid_vcs = sorted(
            [x for x in inv_map.values() if x.get("profile") or len(x["companies"]) >= 3],
            key=lambda x: (bool(x.get("profile")), len(x["companies"]), x["lead_count"], x["total_usd"]),
            reverse=True,
        )[:72]
        grid_slugs = {x["slug"] for x in grid_vcs}
        other_invs = sorted(
            [x for x in inv_map.values() if x["slug"] not in grid_slugs and len(x["companies"]) >= 2],
            key=lambda x: (len(x["companies"]), x["lead_count"], x["total_usd"]),
            reverse=True,
        )[:96]

        svg_arrow = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>'
        svg_chev = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>'
        svg_pin = '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink:0" aria-hidden="true"><path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/></svg>'

        fund_cards = []
        for inv in grid_vcs:
            prof = inv.get("profile") or {}
            is_deep = bool(prof)
            reg = prof.get("region") or KNOWN_VC_REGIONS.get(inv["slug"], "US")
            reg_key = "eu" if any(k in reg.lower() for k in ("uk", "eu", "europe")) else ("us" if "us" in reg.lower() else "global")
            n_co = len(inv["companies"])
            e_counts = inv["entry_stages"]
            top_entry = e_counts.most_common(1)[0][0] if e_counts else "Multi-Stage"
            scls = _vn_stage_cls(top_entry)
            entry_filter_key = "seed" if scls == "is-seed" else ("series-a" if scls == "is-series-a" else "multi")
            lead_pct = round(100 * inv["lead_count"] / max(1, len(inv["rounds"])))
            vc_dom = _vc_domain_for(inv["slug"], prof.get("website") or "")
            if vc_dom:
                logo_html = f'<img class="vn-fund-logo" src="https://www.google.com/s2/favicons?domain={quote(vc_dom)}&sz=128" alt="" loading="lazy" referrerpolicy="no-referrer">'
            else:
                initials = "".join(w[0] for w in inv["name"].split()[:2] if w).upper()[:2] or "?"
                logo_html = f'<span class="vn-fund-mono">{esc(initials)}</span>'

            offices = prof.get("offices") or []
            if offices and isinstance(offices[0], dict):
                off_lbl = " · ".join(str(o.get("city") or "").strip() for o in offices[:3] if o.get("city"))
            else:
                off_lbl = prof.get("hq") or ""

            # Standout portfolio companies (prioritizing multi-round dossiers)
            preview_cos = sorted(
                inv["companies"],
                key=lambda x: (len(x["all_rounds"]) >= 2, len(x["all_rounds"]), x["total_raised_usd"]),
                reverse=True,
            )[:6]

            sample_chips = []
            for c in preview_cos[:3]:
                cfav = f'<img src="{esc(c["favicon_url"])}" alt="" loading="lazy" referrerpolicy="no-referrer">' if c.get("favicon_url") else ""
                sample_chips.append(f'<a class="vn-fund-sample-chip" href="/startup/{esc(c["company_slug"])}">{cfav}<span>{esc(c["name"])}</span></a>')
            if n_co > 3:
                sample_chips.append(f'<span style="font-size:11.5px;color:#747990;font-weight:600">+{n_co - 3} more</span>')

            mini_rows = []
            for c in preview_cos:
                fr = c["first_round"]
                fr_yr = (fr.get("announced_date") or "")[:4]
                fr_stg = fr.get("stage") or fr.get("stage_group") or "Seed"
                c_scls = _vn_stage_cls(c["entry_bucket"])
                sec = c.get("sector") or "AI & Software"
                sbg, sink, sbdr = _vn_sector_style(sec)
                short_d = (c.get("short_description") or "").strip()
                if not short_d:
                    raw_d = (c.get("description") or "").split(".")[0].strip()
                    short_d = (raw_d[:50].rsplit(" ", 1)[0] + "…") if len(raw_d) > 50 else raw_d
                tot_lbl = fmt_usd_clean(c["total_raised_usd"]) if c["total_raised_usd"] > 0 else (fr.get("amount_display") or "Undisclosed")
                fav_img = f'<img class="vn-fav" src="{esc(c["favicon_url"])}" alt="" loading="lazy" referrerpolicy="no-referrer">' if c.get("favicon_url") else ""
                mini_rows.append(
                    f'<a class="vn-fund-mini-row" href="/startup/{esc(c["company_slug"])}">'
                    f'<div style="display:flex;align-items:flex-start;gap:8px;min-width:0;flex:1">'
                    f'{fav_img}'
                    f'<div style="min-width:0;flex:1">'
                    f'<div style="font-weight:700;font-size:13px;color:#111322;line-height:1.25;margin-bottom:3px">{esc(c["name"])}</div>'
                    f'<div style="display:flex;align-items:center;gap:4px;flex-wrap:wrap;margin-bottom:3px">'
                    f'<span class="vn-sec-pill" style="background:{sbg};color:{sink};border:1px solid {sbdr}">{esc(sec)}</span>'
                    f'<span class="vn-entry-pill {c_scls}">{esc(fr_stg)}' + (f" '{esc(fr_yr[2:])}" if len(fr_yr) == 4 else "") + '</span>'
                    f'</div>'
                    + (f'<div style="font-size:12px;color:#5b6075;line-height:1.3">{esc(short_d)}</div>' if short_d else "")
                    + f'</div></div>'
                    f'<div style="text-align:right;flex-shrink:0">'
                    f'<div class="vn-amt {c_scls}" style="font-size:12.5px">{esc(tot_lbl)}</div>'
                    f'<div class="vn-sub-date" style="font-size:11px">{len(c["all_rounds"])} {"rd" if len(c["all_rounds"]) == 1 else "rds"}</div>'
                    f'</div></a>'
                )

            q_blob = (inv["name"] + " " + off_lbl + " " + reg + " " + " ".join(c["name"] for c in inv["companies"][:15])).lower()
            loc_html = f'<div class="vn-fund-loc">{svg_pin}<span>{esc(off_lbl)}</span></div>' if off_lbl else f'<div class="vn-fund-loc"><span>{esc(reg)}</span></div>'
            fund_cards.append(
                f'<article class="vn-fund-card vp-col{" is-deep" if is_deep else ""}" data-reg="{esc(reg_key)}" data-stage="{esc(entry_filter_key)}" data-cos="{n_co}" data-lead="{lead_pct}" data-deep="{1 if is_deep else 0}" data-name="{esc(inv["name"].lower())}" data-q="{esc(q_blob)}">'
                f'<a class="vn-fund-top" href="/investor/{esc(inv["slug"])}">'
                f'<div class="vn-fund-id">{logo_html}<div style="min-width:0;flex:1"><div class="vn-fund-name">{esc(inv["name"])}</div>{loc_html}</div></div>'
                f'<span class="vn-entry-pill {scls}" style="flex-shrink:0">{_vn_stage_svg(scls)}<span>{esc(top_entry.replace("Pre-Seed & ", ""))}</span></span>'
                f'</a>'
                f'<div class="vn-fund-meta">'
                f'<span><strong>{n_co}</strong> companies</span>'
                f'<span>·</span>'
                f'<span><strong>{len(inv["rounds"])}</strong> rounds</span>'
                f'<span>·</span>'
                f'<span><strong>{lead_pct}%</strong> led</span>'
                f'</div>'
                f'<div class="vn-fund-sample">{"".join(sample_chips)}</div>'
                f'<div class="vn-fund-mini">{"".join(mini_rows)}</div>'
                f'<div class="vn-fund-actions">'
                f'<a class="vn-fund-cta" href="/investor/{esc(inv["slug"])}"><span>View all {n_co} companies</span>{svg_arrow}</a>'
                f'<button type="button" class="vn-fund-expand vp-expand-btn" aria-expanded="false"><span>Preview</span>{svg_chev}</button>'
                f'</div>'
                f'</article>'
            )

        more_chips = "".join(
            f'<a class="vn-chip" href="/investor/{esc(inv["slug"])}"><strong>{esc(inv["name"])}</strong> <span style="color:#747990;font-family:ui-monospace,monospace;font-size:11px">{len(inv["companies"])}</span></a>'
            for inv in other_invs
        )

        ld = {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": f"VC Portfolios | {SITE_NAME}",
            "url": f"{SITE_URL}/portfolios",
            "description": "Explore venture capital firms, their portfolio companies, first-check entry stages, and round-by-round co-investors.",
            "mainEntity": {
                "@type": "ItemList",
                "numberOfItems": len(grid_vcs),
                "itemListElement": [
                    {"@type": "ListItem", "position": i + 1, "item": {"@type": "Organization", "name": inv["name"], "url": f"{SITE_URL}/investor/{inv['slug']}"}}
                    for i, inv in enumerate(grid_vcs[:40])
                ],
            },
        }

        ctrl_js = """<script>
(function(){
  var stgBtns=document.querySelectorAll(".vp-stg"),regBtns=document.querySelectorAll(".vp-reg"),sortBtns=document.querySelectorAll(".vp-sort");
  var grid=document.getElementById("vp-deck-grid"),inp=document.getElementById("vp-q"),expAll=document.getElementById("vp-expand-all");
  var curStg="all",curReg="all",curSort="active",allOpen=false;
  function apply(){
    var q=(inp&&inp.value||"").trim().toLowerCase();
    var cols=Array.prototype.slice.call(grid.querySelectorAll(".vp-col"));
    cols.sort(function(a,b){
      if(curSort==="lead") return (Number(b.getAttribute("data-lead"))-Number(a.getAttribute("data-lead")))||(Number(b.getAttribute("data-cos"))-Number(a.getAttribute("data-cos")));
      if(curSort==="az") return (a.getAttribute("data-name")||"").localeCompare(b.getAttribute("data-name")||"");
      return (Number(b.getAttribute("data-deep"))-Number(a.getAttribute("data-deep")))||(Number(b.getAttribute("data-cos"))-Number(a.getAttribute("data-cos")));
    });
    cols.forEach(function(c){
      grid.appendChild(c);
      var okS=(curStg==="all")||(c.getAttribute("data-stage")===curStg);
      var okR=(curReg==="all")||(c.getAttribute("data-reg")===curReg);
      var okQ=(!q)||(c.getAttribute("data-q")||"").indexOf(q)!==-1;
      c.style.display=(okS&&okR&&okQ)?"flex":"none";
    });
  }
  grid.addEventListener("click",function(e){
    var btn=e.target&&e.target.closest?e.target.closest(".vp-expand-btn"):null;
    if(!btn) return;
    var card=btn.closest(".vn-fund-card");
    if(!card) return;
    var open=card.classList.toggle("is-expanded");
    btn.setAttribute("aria-expanded",open?"true":"false");
    btn.firstElementChild.textContent=open?"Hide":"Preview";
  });
  if(expAll){
    expAll.addEventListener("click",function(){
      allOpen=!allOpen;
      grid.querySelectorAll(".vn-fund-card").forEach(function(card){
        if(card.style.display==="none") return;
        card.classList.toggle("is-expanded",allOpen);
        var b=card.querySelector(".vp-expand-btn");
        if(b){ b.setAttribute("aria-expanded",allOpen?"true":"false"); b.firstElementChild.textContent=allOpen?"Hide":"Preview"; }
      });
      expAll.querySelector("span").textContent=allOpen?"Collapse previews":"Expand previews";
    });
  }
  stgBtns.forEach(function(b){b.addEventListener("click",function(){curStg=b.getAttribute("data-v");stgBtns.forEach(function(x){x.classList.toggle("is-active",x===b);});apply();});});
  regBtns.forEach(function(b){b.addEventListener("click",function(){curReg=b.getAttribute("data-v");regBtns.forEach(function(x){x.classList.toggle("is-active",x===b);});apply();});});
  sortBtns.forEach(function(b){b.addEventListener("click",function(){curSort=b.getAttribute("data-v");sortBtns.forEach(function(x){x.classList.toggle("is-active",x===b);});apply();});});
  if(inp) inp.addEventListener("input",apply);
})();
</script>"""

        body = f"""
<div style="margin:0 0 14px;display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap">
  <div>
    <h1 style="margin:0 0 4px;font-size:22px;font-weight:800;letter-spacing:-0.025em;color:#111322">VC Portfolios</h1>
    <p style="margin:0;font-size:13.5px;color:#5b6075">Browse venture capital funds, preview portfolio companies inline, or open full stage &amp; sector dossiers.</p>
  </div>
  <a class="vn-domain-pill" href="/" style="font-family:inherit;font-size:12.5px;padding:6px 11px"><span>Live Funding Radar</span>{svg_arrow}</a>
</div>
<section class="vn-panel">
  <div class="vn-toolbar">
    <div class="vn-toolbar-row">
      <div class="vn-seg" role="tablist" aria-label="Entry stage filter">
        <button type="button" class="vn-seg-btn vp-stg is-active" data-v="all">All</button>
        <button type="button" class="vn-seg-btn vp-stg" data-v="seed">Seed</button>
        <button type="button" class="vn-seg-btn vp-stg" data-v="series-a">Series A</button>
        <button type="button" class="vn-seg-btn vp-stg" data-v="multi">Multi-Stage</button>
      </div>
      <div class="vn-seg" role="tablist" aria-label="Region filter">
        <button type="button" class="vn-seg-btn vp-reg is-active" data-v="all">All Regions</button>
        <button type="button" class="vn-seg-btn vp-reg" data-v="us">US</button>
        <button type="button" class="vn-seg-btn vp-reg" data-v="eu">UK &amp; Europe</button>
      </div>
    </div>
    <div class="vn-toolbar-row">
      <div class="vn-search">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#8c90a4" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>
        <input id="vp-q" type="search" placeholder="Search VCs, offices, or portfolio companies…" aria-label="Search VCs">
      </div>
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
        <button type="button" id="vp-expand-all" class="vn-fund-expand" style="height:32px"><span>Expand previews</span>{svg_chev}</button>
        <div class="vn-sort-group" role="group" aria-label="Sort VCs">
          <button type="button" class="vn-sort-btn vp-sort is-active" data-v="active">Most Active</button>
          <button type="button" class="vn-sort-btn vp-sort" data-v="lead">Lead %</button>
          <button type="button" class="vn-sort-btn vp-sort" data-v="az">A–Z</button>
        </div>
      </div>
    </div>
  </div>
  <div id="vp-deck-grid" class="vn-fund-grid">{"".join(fund_cards)}</div>
</section>
<section class="vn-panel" style="margin-top:16px;padding:14px 16px">
  <div style="font-size:13.5px;font-weight:700;color:#111322;margin:0 0 10px">More Tracked Investors</div>
  <div class="vn-chip-wrap">{more_chips}</div>
</section>
{ctrl_js}"""
        return render_vn_native_layout(
            title=f"VC Portfolios — Venture Capital Firms, Entry Stages & Rounds | {SITE_NAME}",
            description="Browse venture capital firms, office locations, portfolio companies, first-check entry stages, co-investors, and round press links on Venture News.",
            canonical_path="/portfolios",
            body_html=body,
            json_ld=[ld],
            og_image="/og/portfolios.png",
        )

    def render_investors_index(self) -> str:
        return self.render_portfolios_index()

    def render_investor_page(self, slug: str) -> tuple[int, str, str]:
        rounds = self._load_all_rounds()
        profiles, alias_map = self._load_vc_profiles()
        canon_slug = alias_map.get(slug, slug)
        inv_map = self._build_investor_index(rounds)
        inv = inv_map.get(canon_slug)
        if not inv:
            return 404, "text/html; charset=utf-8", render_vn_native_layout(
                title=f"Investor Not Found | {SITE_NAME}",
                description="This investor page was not found on Venture News.",
                canonical_path=f"/investor/{slug}",
                body_html='<div class="vn-panel" style="padding:24px"><h1 style="margin:0 0 6px;font-size:20px">Investor not found</h1><p style="margin:0;color:#5b6075">Browse VC portfolios on <a href="/portfolios">Venture News</a>.</p></div>',
                noindex=True,
            )
        prof = inv.get("profile") or {}
        inv_rounds = inv["rounds"]
        companies = inv["companies"]
        n_cos = len(companies)
        lead_pct = round(100 * inv["lead_count"] / max(1, len(inv_rounds)))
        top_sectors = inv["sectors"].most_common(8)
        co_invs = inv["co_investors"].most_common(16)
        co_slugs = inv.get("co_investor_slugs") or {}

        vc_dom = domain_of(prof.get("website") or "")
        vc_fav = f"https://www.google.com/s2/favicons?domain={quote(vc_dom)}&sz=64" if vc_dom else "/vn-logo.svg"
        offices = prof.get("offices") or []
        office_items = []
        pin_svg = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="#65687a" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink:0;margin-top:2px" aria-hidden="true"><path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/></svg>'
        for o in offices[:6]:
            if isinstance(o, dict):
                city = str(o.get("city") or "").strip()
                addr = str(o.get("address") or "").strip()
                q_str = addr or city
                if q_str:
                    maps_url = f"https://www.google.com/maps/search/?api=1&query={quote(q_str)}"
                    text_html = f'<div><strong>{esc(city)}</strong>' + (f' <span class="vn-office-addr">· {esc(addr)}</span>' if addr else '') + '</div>' if city else f'<div><span class="vn-office-addr">{esc(addr)}</span></div>'
                    office_items.append(
                        f'<li><a class="vn-office-link" href="{esc(maps_url)}" target="_blank" rel="noopener" title="Open {esc(q_str)} in Google Maps">'
                        f'<span class="vn-office-main">{pin_svg}{text_html}</span>'
                        f'<span class="vn-office-map">Maps ↗</span>'
                        f'</a></li>'
                    )
            elif isinstance(o, str) and o.strip():
                q_str = o.strip()
                maps_url = f"https://www.google.com/maps/search/?api=1&query={quote(q_str)}"
                office_items.append(
                    f'<li><a class="vn-office-link" href="{esc(maps_url)}" target="_blank" rel="noopener">'
                    f'<span class="vn-office-main">{pin_svg}<span>{esc(q_str)}</span></span>'
                    f'<span class="vn-office-map">Maps ↗</span></a></li>'
                )
        if not office_items and prof.get("hq"):
            q_str = str(prof["hq"]).strip()
            maps_url = f"https://www.google.com/maps/search/?api=1&query={quote(q_str)}"
            office_items.append(
                f'<li><a class="vn-office-link" href="{esc(maps_url)}" target="_blank" rel="noopener">'
                f'<span class="vn-office-main">{pin_svg}<strong>{esc(q_str)}</strong></span>'
                f'<span class="vn-office-map">Maps ↗</span></a></li>'
            )

        # Entry-stage vs Current-stage distribution (using exact homepage stage colors!)
        stage_defs = [
            ("Pre-Seed & Seed", "is-seed", "#d97706"),
            ("Series A", "is-series-a", "#0f766e"),
            ("Series B", "is-series-b", "#3b49b8"),
            ("Growth / C+", "is-growth", "#7c3aed"),
        ]
        e_counts = inv["entry_stages"]
        c_counts: Counter[str] = Counter(c.get("current_bucket") or c["entry_bucket"] for c in companies)
        primary_entry = e_counts.most_common(1)[0][0] if e_counts else "Multi-Stage"

        def _stage_box(title_txt: str, sub_txt: str, counts_map: Counter[str], target_mode: str) -> str:
            segs = []
            cells = []
            for bname, _, bcol in stage_defs:
                cnt = counts_map.get(bname, 0)
                pct = round(100 * cnt / n_cos) if n_cos > 0 else 0
                short_nm = bname.replace("Pre-Seed & ", "")
                if cnt > 0 and n_cos > 0:
                    segs.append(f'<div style="width:{max(pct, 3)}%;background:{bcol};height:100%" title="{esc(short_nm)}: {cnt} ({pct}%)"></div>')
                cells.append(
                    f'<div class="vn-stage-cell{" is-zero" if cnt == 0 else ""}">'
                    f'<div class="vn-stage-cell-top"><span class="vn-stage-dot" style="background:{bcol}"></span><span>{esc(short_nm)}</span></div>'
                    f'<div class="vn-stage-cell-val"><span class="vn-stage-cell-pct">{pct}%</span><span class="vn-stage-cell-cnt">({cnt})</span></div>'
                    f'</div>'
                )
            return (
                f'<div class="vn-stage-box vp-stage-jump" data-mode="{esc(target_mode)}" title="Click to group portfolio by {esc(title_txt)}">'
                f'<div class="vn-stage-box-head"><span class="vn-stage-box-title">{esc(title_txt)}</span><span class="vn-stage-box-sub">{esc(sub_txt)}</span></div>'
                f'<div class="vn-stage-track">{"".join(segs)}</div>'
                f'<div class="vn-stage-cells">{"".join(cells)}</div>'
                f'</div>'
            )

        stage_compare_html = ""
        if n_cos > 0:
            entry_box = _stage_box("First-Check Entry Stage", "Where they first invest", e_counts, "entry")
            cur_box = _stage_box("Current Portfolio Stage", "Where companies are now", c_counts, "stages")
            stage_compare_html = (
                f'<div class="vn-stage-compare">'
                f'{entry_box}'
                f'<div class="vn-stage-arrow" aria-hidden="true">→</div>'
                f'{cur_box}'
                f'</div>'
            )

        # Render a sleek, column-proportioned (~360px) "fuller" company record with full multi-round timeline & press links
        def _company_col_card(co: dict[str, Any], *, show_current_stage_pill: bool = False, extra_cls: str = "") -> str:
            fr = co["first_round"]
            lr = co.get("latest_round") or co["all_rounds"][-1]
            fr_yr = (fr.get("announced_date") or "")[:4]
            fr_stg = fr.get("stage") or fr.get("stage_group") or "Seed"
            cur_stg = lr.get("stage") or lr.get("stage_group") or fr_stg
            entry_scls = _vn_stage_cls(co["entry_bucket"])
            cur_scls = _vn_stage_cls(co.get("current_bucket") or co["entry_bucket"])
            sec = co.get("sector") or "AI & Software"
            sbg, sink, sbdr = _vn_sector_style(sec)
            short_d = (co.get("short_description") or "").strip()
            if not short_d:
                raw_d = (co.get("description") or "").split(".")[0].strip()
                short_d = (raw_d[:56].rsplit(" ", 1)[0] + "…") if len(raw_d) > 56 else raw_d
            c_dom = domain_of(co.get("website") or "")
            fav_img = f'<img class="vn-fav" src="{esc(co["favicon_url"])}" alt="" loading="lazy" referrerpolicy="no-referrer">' if co.get("favicon_url") else ""
            tot_lbl = fmt_usd_clean(co["total_raised_usd"]) if co["total_raised_usd"] > 0 else (lr.get("amount_display") or "Undisclosed")
            led_badge = '<span style="font-size:10.5px;font-weight:700;padding:2px 5px;border-radius:5px;background:#eef1fc;color:#273287;border:1px solid #cfd6f2">★ Led</span>' if co["led_entry"] else ""
            yr_short = f" '{fr_yr[2:]}" if len(fr_yr) == 4 else ""

            rnd_rows = []
            for r in co["all_rounds"]:
                is_vc_in = r["id"] in co["vc_round_ids"]
                r_date = (r.get("announced_date") or "")[:7]
                r_stg = r.get("stage") or r.get("stage_group") or "Funding"
                r_amt = r.get("amount_display") or fmt_usd_clean(r.get("amount_usd"))
                r_leads = r.get("lead_investors") or []
                r_others = [x for x in (r.get("investors") or []) if x not in r_leads]
                inv_parts = []
                if r_leads:
                    l_html = ", ".join(
                        f'<a href="/investor/{esc(alias_map.get(slugify(x), slugify(x)))}" style="color:#111322;font-weight:600;text-decoration:none">{esc(x)}</a>'
                        for x in r_leads[:2]
                    )
                    inv_parts.append(f"Lead: {l_html}")
                if r_others:
                    c_html = ", ".join(
                        f'<a href="/investor/{esc(alias_map.get(slugify(x), slugify(x)))}" style="color:#5b6075;text-decoration:none">{esc(x)}</a>'
                        for x in r_others[:3]
                    )
                    inv_parts.append(f"Co: {c_html}")

                src_pill = ""
                nlinks = r.get("news_links") or []
                if nlinks and isinstance(nlinks[0], dict) and nlinks[0].get("url"):
                    nu = str(nlinks[0]["url"])
                    ndom = domain_of(nu) or str(nlinks[0].get("source") or "source")
                    ntitle = str(nlinks[0].get("title") or f"{co['name']} {r_stg}")
                    src_pill = f'<a class="vn-src-pill" style="font-size:10.5px;padding:1px 6px" href="{esc(with_ref(nu))}" target="_blank" rel="noopener" title="{esc(ntitle)}">{esc(ndom)} ↗</a>'

                dot = f'<span style="color:#3b49b8;font-size:10px" title="{esc(inv["name"])} invested">●</span>' if is_vc_in else '<span style="color:#cbd0df;font-size:10px">○</span>'
                rnd_rows.append(
                    f'<div class="vn-mini-rnd {"is-vc" if is_vc_in else ""}">'
                    f'<div class="vn-mini-rnd-top">'
                    f'<span class="vn-mini-rnd-left">{dot}<span class="vn-sub-date" style="font-size:11px">{esc(r_date or "—")}</span>'
                    f'<strong style="color:#111322">{esc(r_stg)}</strong>'
                    f'<span style="font:700 11.5px ui-monospace,monospace;color:#111322">{esc(r_amt)}</span></span>'
                    f'{src_pill}'
                    f'</div>'
                    + (f'<div class="vn-mini-rnd-inv">{" · ".join(inv_parts)}</div>' if inv_parts else "")
                    + f'</div>'
                )

            q_blob = (co["name"] + " " + sec + " " + (co.get("hq") or "") + " " + short_d + " " + cur_stg + " " + fr_stg + " " + " ".join(nm for _, nm in co["co_investors"])).lower()
            pills_html = (
                f'<span class="vn-entry-pill {cur_scls}">Now: {esc(cur_stg)}</span>'
                if show_current_stage_pill
                else f'<a class="vn-sec-pill" style="background:{sbg};color:{sink};border:1px solid {sbdr}" href="/sector/{esc(slugify(sec))}">{esc(sec)}</a>'
            )
            return (
                f'<article class="vn-col-item vp-co {extra_cls}" data-amt="{co["total_raised_usd"]}" data-latest="{esc(co["latest_date"])}" data-rds="{len(co["all_rounds"])}" data-q="{esc(q_blob)}">'
                f'<div style="display:flex;align-items:flex-start;justify-content:space-between;gap:8px;margin-bottom:5px">'
                f'<div style="display:flex;align-items:center;gap:7px;min-width:0;flex:1">'
                f'{fav_img}<a href="/startup/{esc(co["company_slug"])}" style="font-size:14.5px;font-weight:700;color:#111322;text-decoration:none;line-height:1.2">{esc(co["name"])}</a>'
                f'</div>'
                f'<div style="text-align:right;flex-shrink:0">'
                f'<div class="vn-amt {cur_scls}" style="font-size:13.5px">{esc(tot_lbl)}</div>'
                f'<div class="vn-sub-date" style="font-size:11px">{len(co["all_rounds"])} {"rd" if len(co["all_rounds"]) == 1 else "rds"}</div>'
                f'</div></div>'
                f'<div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;margin-bottom:6px">'
                f'{pills_html}'
                f'<span class="vn-entry-pill {entry_scls}">First: {esc(fr_stg)}{esc(yr_short)}</span>'
                f'{led_badge}'
                + (f'<span style="font-size:11.5px;color:#65687a">{esc(co["hq"])}</span>' if co.get("hq") else "")
                + f'</div>'
                f'<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">'
                + (f'<span style="font-size:12.5px;color:#35384a;line-height:1.35">{esc(short_d)}</span>' if short_d else "")
                + (f'<a class="vn-domain-pill" style="font-size:11px;padding:2px 7px" href="{esc(with_ref(co["website"]))}" target="_blank" rel="noopener">{esc(c_dom)} ↗</a>' if (c_dom and co.get("website")) else "")
                + f'</div>'
                f'<div class="vn-mini-rounds">{"".join(rnd_rows)}</div>'
                f'</article>'
            )

        def _deck_column(title_html: str, amt_html: str, items: list[dict[str, Any]], *, show_cur_pill: bool = False, initial_limit: int = 6) -> str:
            ordered = sorted(items, key=lambda c: (c["total_raised_usd"], len(c["all_rounds"]), c["latest_date"]), reverse=True)
            cards_html = []
            for idx_i, co in enumerate(ordered):
                xcls = "vp-extra" if idx_i >= initial_limit else ""
                cards_html.append(_company_col_card(co, show_current_stage_pill=show_cur_pill, extra_cls=xcls))
            more_n = max(0, len(ordered) - initial_limit)
            more_btn = (
                f'<button type="button" class="vn-col-more vp-col-toggle" data-more="{more_n}">'
                f'<span>Show {more_n} more</span><span>→</span></button>'
                if more_n > 0
                else ""
            )
            return (
                f'<section class="vn-col vp-col" data-total="{len(ordered)}">'
                f'<div class="vn-col-head" style="cursor:default">'
                f'<span class="vn-col-title">{title_html}<span class="vn-col-cnt vp-col-cnt">{len(ordered)}</span></span>'
                f'{amt_html}'
                f'</div>'
                f'<div class="vp-col-list">{"".join(cards_html)}</div>'
                f'{more_btn}'
                f'</section>'
            )

        # View 1 (Default): Individual columns by CURRENT / LATEST STAGE (e.g. all Index Ventures companies currently at Series A)
        cur_stage_cols = []
        for bname, bcls, _ in stage_defs:
            bcos = [c for c in companies if (c.get("current_bucket") or c["entry_bucket"]) == bname]
            if not bcos:
                continue
            short_lbl = bname.replace("Pre-Seed & ", "")
            t_html = f'{_vn_stage_svg(bcls)}<span>{esc(short_lbl)}</span>'
            a_html = f'<span class="vn-amt {bcls}" style="font-size:12.5px">{esc(fmt_usd_clean(sum(c["total_raised_usd"] for c in bcos)))}</span>'
            cur_stage_cols.append(_deck_column(t_html, a_html, bcos))

        # View 2: Individual columns by SECTOR
        sec_groups: dict[str, list[dict[str, Any]]] = {}
        for c in companies:
            sec_groups.setdefault(c.get("sector") or "AI & Software", []).append(c)
        sector_cols = []
        for sname, scos in sorted(sec_groups.items(), key=lambda kv: (len(kv[1]), sum(x["total_raised_usd"] for x in kv[1])), reverse=True):
            sbg, sink, sbdr = _vn_sector_style(sname)
            t_html = f'<span class="vn-sec-pill" style="background:{sbg};color:{sink};border:1px solid {sbdr};font-size:12px;padding:3px 8px">{esc(sname)}</span>'
            a_html = f'<span class="vn-amt" style="font-size:12.5px;color:#35384a">{esc(fmt_usd_clean(sum(c["total_raised_usd"] for c in scos)))}</span>'
            sector_cols.append(_deck_column(t_html, a_html, scos, show_cur_pill=True))

        # View 3: Individual columns by FIRST-CHECK ENTRY STAGE
        entry_stage_cols = []
        for bname, bcls, _ in stage_defs:
            bcos = [c for c in companies if c["entry_bucket"] == bname]
            if not bcos:
                continue
            short_lbl = bname.replace("Pre-Seed & ", "")
            t_html = f'{_vn_stage_svg(bcls)}<span>First Check: {esc(short_lbl)}</span>'
            a_html = f'<span class="vn-amt {bcls}" style="font-size:12.5px">{esc(fmt_usd_clean(sum(c["total_raised_usd"] for c in bcos)))}</span>'
            entry_stage_cols.append(_deck_column(t_html, a_html, bcos))

        # View 4: All Companies (3-column uniform card grid)
        all_ordered = sorted(companies, key=lambda c: (c["total_raised_usd"], len(c["all_rounds"]), c["latest_date"]), reverse=True)
        all_cards = "".join(_company_col_card(c) for c in all_ordered)

        co_chips = "".join(
            f'<a class="vn-chip" href="/investor/{esc(co_slugs.get(nm, slugify(nm)))}">{esc(nm)} <span style="color:#747990;font-family:ui-monospace,monospace;font-size:11px">{c}</span></a>'
            for nm, c in co_invs
        )

        meta_desc = f"{inv['name']} portfolio ({n_cos} startups, {len(inv_rounds)} rounds, {lead_pct}% led): browse companies by current stage, sector, or first-check entry ({primary_entry}) with round-by-round co-investors & press links."
        col_ld = {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": f"{inv['name']} Portfolio & Rounds | {SITE_NAME}",
            "url": f"{SITE_URL}/investor/{canon_slug}",
            "description": meta_desc,
            "mainEntity": {
                "@type": "ItemList",
                "numberOfItems": min(n_cos, 40),
                "itemListElement": [
                    {"@type": "ListItem", "position": i + 1, "item": {"@type": "Organization", "name": c["name"], "url": f"{SITE_URL}/startup/{c['company_slug']}"}}
                    for i, c in enumerate(companies[:40])
                ],
            },
        }
        _, faq_ld = render_faq_card_and_ld([
            (f"What stage does {inv['name']} typically first invest at?", f"Across {n_cos} portfolio companies on Venture News, {inv['name']}'s primary first-check entry stage is {primary_entry}."),
            (f"Who does {inv['name']} co-invest with most often?", f"Frequent co-investors include {', '.join(nm for nm, _ in co_invs[:5])}." if co_invs else f"{inv['name']} invests across {', '.join(s for s, _ in top_sectors[:3]) or 'technology'}."),
        ])

        show_js = """<script>
(function(){
  var modeBtns=document.querySelectorAll(".vp-mode"),sortBtns=document.querySelectorAll(".vp-sort"),inp=document.getElementById("vp-show-q");
  var views={stages:document.getElementById("vp-view-stages"),sectors:document.getElementById("vp-view-sectors"),entry:document.getElementById("vp-view-entry"),all:document.getElementById("vp-view-all")};
  var curMode="stages",curSort="largest";
  function cmp(a,b){
    if(curSort==="newest") return (b.getAttribute("data-latest")||"").localeCompare(a.getAttribute("data-latest")||"");
    if(curSort==="rounds") return (Number(b.getAttribute("data-rds"))-Number(a.getAttribute("data-rds")))||(Number(b.getAttribute("data-amt"))-Number(a.getAttribute("data-amt")));
    return (Number(b.getAttribute("data-amt"))-Number(a.getAttribute("data-amt")))||(Number(b.getAttribute("data-rds"))-Number(a.getAttribute("data-rds")));
  }
  function apply(){
    var q=(inp&&inp.value||"").trim().toLowerCase();
    Object.keys(views).forEach(function(k){if(views[k]) views[k].style.display=(k===curMode)?"":"none";});
    var active=views[curMode];
    if(!active) return;
    if(curMode==="all"){
      var cards=Array.prototype.slice.call(active.querySelectorAll(".vp-co"));
      cards.sort(cmp);
      cards.forEach(function(c){
        active.appendChild(c);
        c.style.display=(!q||(c.getAttribute("data-q")||"").indexOf(q)!==-1)?"":"none";
      });
      return;
    }
    active.querySelectorAll(".vp-col").forEach(function(col){
      var list=col.querySelector(".vp-col-list");
      var expanded=col.getAttribute("data-expanded")==="1";
      var cards=Array.prototype.slice.call(list.querySelectorAll(".vp-co"));
      cards.sort(cmp);
      var matched=0;
      cards.forEach(function(c){
        list.appendChild(c);
        var ok=(!q)||(c.getAttribute("data-q")||"").indexOf(q)!==-1;
        if(ok){
          matched++;
          c.style.display=(q||expanded||matched<=6)?"":"none";
        } else {
          c.style.display="none";
        }
      });
      var cntEl=col.querySelector(".vp-col-cnt");
      if(cntEl) cntEl.textContent=String(matched);
      var btn=col.querySelector(".vp-col-toggle");
      if(btn){
        if(q||matched<=6){ btn.style.display="none"; }
        else {
          btn.style.display="flex";
          btn.firstElementChild.textContent=expanded?"Show fewer":"Show "+(matched-6)+" more";
          btn.lastElementChild.textContent=expanded?"↑":"→";
        }
      }
      col.style.display=matched>0?"flex":"none";
    });
  }
  document.querySelectorAll(".vp-col-toggle").forEach(function(btn){
    btn.addEventListener("click",function(){
      var col=btn.closest(".vp-col");
      if(!col) return;
      col.setAttribute("data-expanded",col.getAttribute("data-expanded")==="1"?"0":"1");
      apply();
    });
  });
  modeBtns.forEach(function(b){b.addEventListener("click",function(){curMode=b.getAttribute("data-v");modeBtns.forEach(function(x){x.classList.toggle("is-active",x===b);});apply();});});
  document.querySelectorAll(".vp-stage-jump").forEach(function(box){
    box.addEventListener("click",function(){
      var m=box.getAttribute("data-mode");
      if(!m) return;
      curMode=m;
      modeBtns.forEach(function(x){x.classList.toggle("is-active",x.getAttribute("data-v")===m);});
      apply();
    });
  });
  sortBtns.forEach(function(b){b.addEventListener("click",function(){curSort=b.getAttribute("data-v");sortBtns.forEach(function(x){x.classList.toggle("is-active",x===b);});apply();});});
  if(inp) inp.addEventListener("input",apply);
  apply();
})();
</script>"""

        offices_aside = (
            f'<div class="vn-offices-box">'
            f'<div class="vn-offices-eyebrow"><span>Offices</span><span>{len(office_items)}</span></div>'
            f'<ul class="vn-offices-list">{"".join(office_items)}</ul>'
            f'</div>'
            if office_items
            else ""
        )

        body = f"""
<nav class="vn-crumb"><a href="/">Venture News</a><span>/</span><a href="/portfolios">Portfolios</a><span>/</span><span style="color:#111322;font-weight:600">{esc(inv['name'])}</span></nav>
<section class="vn-panel" style="padding:18px 20px">
  <div class="vn-vc-top-grid{"" if office_items else " no-offices"}">
    <div style="min-width:0">
      <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:8px">
        <img class="vn-fav" src="{esc(vc_fav)}" alt="" style="width:30px;height:30px;border-radius:8px" referrerpolicy="no-referrer">
        <h1 style="margin:0;font-size:24px;font-weight:800;letter-spacing:-0.025em;color:#111322">{esc(inv['name'])}</h1>
        {f'<a class="vn-domain-pill" href="{esc(with_ref(prof["website"]))}" target="_blank" rel="noopener">{esc(vc_dom)} ↗</a>' if (vc_dom and prof.get("website")) else ''}
        {f'<span style="font-size:12px;color:#65687a">Est. {esc(str(prof["founded_year"]))}</span>' if prof.get("founded_year") else ''}
      </div>
      {f'<p style="margin:0;font-size:13.5px;color:#35384a;max-width:660px;line-height:1.5">{esc(prof["thesis"])}</p>' if prof.get("thesis") else ''}
      <div class="vn-vc-metrics-row">
        <div class="vn-vc-metric"><strong>{n_cos}</strong><span>companies</span></div>
        <div class="vn-vc-metric"><strong>{len(inv_rounds)}</strong><span>rounds</span></div>
        <div class="vn-vc-metric"><strong>{lead_pct}%</strong><span>led ({inv['lead_count']}/{len(inv_rounds)})</span></div>
        <a class="vn-domain-pill" href="/" style="font-family:inherit;font-size:12.5px;padding:6px 11px">Live Radar →</a>
      </div>
    </div>
    {offices_aside}
  </div>
  {stage_compare_html}
</section>

<section class="vn-panel" style="margin-top:14px;overflow:hidden">
  <div class="vn-toolbar">
    <div class="vn-toolbar-row">
      <div class="vn-seg" role="tablist" aria-label="Group portfolio by">
        <button type="button" class="vn-seg-btn vp-mode is-active" data-v="stages">Stages</button>
        <button type="button" class="vn-seg-btn vp-mode" data-v="sectors">Sectors</button>
        <button type="button" class="vn-seg-btn vp-mode" data-v="entry">First Check</button>
        <button type="button" class="vn-seg-btn vp-mode" data-v="all">All</button>
      </div>
      <div class="vn-sort-group" role="group" aria-label="Sort portfolio companies">
        <button type="button" class="vn-sort-btn vp-sort is-active" data-v="largest">Largest</button>
        <button type="button" class="vn-sort-btn vp-sort" data-v="newest">Newest</button>
        <button type="button" class="vn-sort-btn vp-sort" data-v="rounds">Most Rounds</button>
      </div>
    </div>
    <div class="vn-toolbar-row">
      <div class="vn-search" style="max-width:420px">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#8c90a4" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>
        <input id="vp-show-q" type="search" placeholder="Search portfolio companies, sectors, stages, or co-investors…" aria-label="Search portfolio">
      </div>
      <span style="font-size:12px;color:#65687a">● {esc(inv['name'])} invested · ○ other round</span>
    </div>
  </div>
  <div id="vp-view-stages" class="vn-port-deck">{"".join(cur_stage_cols)}</div>
  <div id="vp-view-sectors" class="vn-port-deck" style="display:none">{"".join(sector_cols)}</div>
  <div id="vp-view-entry" class="vn-port-deck" style="display:none">{"".join(entry_stage_cols)}</div>
  <div id="vp-view-all" class="vn-port-all-grid" style="display:none">{all_cards}</div>
</section>

{f'<section class="vn-panel" style="margin-top:14px;padding:14px 16px"><div style="font-size:13.5px;font-weight:700;color:#111322;margin:0 0 10px">Top Co-Investors</div><div class="vn-chip-wrap">{co_chips}</div></section>' if co_chips else ''}
{show_js}"""
        return 200, "text/html; charset=utf-8", render_vn_native_layout(
            title=f"{inv['name']} Portfolio, Stages, Sectors & Rounds | {SITE_NAME}",
            description=meta_desc,
            canonical_path=f"/investor/{canon_slug}",
            body_html=body,
            json_ld=[col_ld] + ([faq_ld] if faq_ld else []),
            noindex=(not prof and len(inv_rounds) < 2),
            og_image=f"/og/investor/{canon_slug}.png",
        )

    def render_sectors_index(self) -> str:
        rounds = self._load_all_rounds()
        by_sec: dict[str, dict[str, Any]] = {}
        for r in rounds:
            sec = r.get("sector") or "AI & Software"
            s = slugify(sec)
            if s not in by_sec:
                by_sec[s] = {"slug": s, "name": sec, "count": 0, "total_usd": 0.0}
            by_sec[s]["count"] += 1
            by_sec[s]["total_usd"] += float(r.get("amount_usd") or 0)
        cards = "".join(
            f'<a class="seo-hub-card" href="/sector/{esc(v["slug"])}">'
            f'<div class="seo-hub-name">{esc(v["name"])}</div>'
            f'<div class="seo-hub-meta">{v["count"]} funded startups · {esc(fmt_usd_clean(v["total_usd"]))}</div>'
            f'</a>'
            for v in sorted(by_sec.values(), key=lambda x: x["count"], reverse=True)
        )
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><span>Sectors</span></nav>
<section class="seo-hero">
  <h1 class="seo-h1">Startup Funding by Sector</h1>
  <p class="seo-sub">Explore newly funded startups by industry — updated daily across AI Infrastructure, Biotech, Fintech, Defense &amp; Space, Robotics, and more.</p>
</section>
<div class="seo-hub-grid">{cards}</div>"""
        return render_layout(
            title=f"Startup Funding by Sector (Updated Daily) | {SITE_NAME}",
            description="Browse daily startup funding rounds grouped by sector: AI Infrastructure, Bio & Health, Fintech, Cybersecurity, Robotics, Defense & Space, and SaaS.",
            canonical_path="/sectors",
            body_html=body,
            active_nav="sectors",
        )

    def render_sector_page(self, slug: str) -> tuple[int, str, str]:
        rounds = self._load_all_rounds()
        matched = [r for r in rounds if slugify(r.get("sector") or "AI & Software") == slug]
        if not matched:
            return 404, "text/html; charset=utf-8", render_layout(
                title=f"Sector Not Found | {SITE_NAME}",
                description="This sector page was not found on Venture News.",
                canonical_path=f"/sector/{slug}",
                body_html='<div class="seo-hero"><h1 class="seo-h1">Sector not found</h1><p class="seo-sub">See all sectors on <a href="/sectors">Venture News</a>.</p></div>',
                noindex=True,
            )
        sec_name = matched[0]["sector"]
        total_usd = sum(float(r.get("amount_usd") or 0) for r in matched)
        inv_counts = Counter()
        for r in matched:
            for x in (r["lead_investors"] or r["investors"]):
                if x:
                    inv_counts[x] += 1
        top_invs = "".join(
            f'<a class="seo-chip" href="/investor/{esc(slugify(nm))}">{esc(nm)} <span class="seo-chip-sub">({c})</span></a>'
            for nm, c in inv_counts.most_common(12)
        )
        cards = "".join(self._round_card_html(r) for r in matched[:120])
        top_names = ", ".join(r["name"] for r in matched[:5])
        top_inv_names = ", ".join(nm for nm, _ in inv_counts.most_common(5))
        faq_html, faq_ld = render_faq_card_and_ld([
            (
                f"Which {sec_name} startups recently raised funding?",
                f"Recent {sec_name} funding rounds tracked on Venture News include {top_names}, among {len(matched)} total tracked rounds ({fmt_usd_clean(total_usd)} combined).",
            ),
            (
                f"Who are the most active investors in {sec_name}?",
                f"Active investors backing {sec_name} startups include {top_inv_names}." if top_inv_names else f"Venture capital funds globally back {sec_name} startups from Seed to Series C+.",
            ),
        ])
        item_list_ld = {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "name": f"{sec_name} Startup Funding Rounds",
            "numberOfItems": len(matched),
            "itemListElement": [
                {"@type": "ListItem", "position": idx + 1, "name": r["name"], "url": f"{SITE_URL}/startup/{r['company_slug']}"}
                for idx, r in enumerate(matched[:20])
            ],
        }
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><a href="/sectors">Sectors</a><span>/</span><span>{esc(sec_name)}</span></nav>
<section class="seo-hero">
  <h1 class="seo-h1">{esc(sec_name)} Startup Funding Rounds</h1>
  <p class="seo-sub">Latest {esc(sec_name)} startups getting funded globally, updated daily on Venture News.</p>
  <div class="seo-stats">
    <div class="seo-stat"><div class="seo-stat-k">Funded Startups</div><div class="seo-stat-v">{len(matched)}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Total Capital</div><div class="seo-stat-v">{esc(fmt_usd_clean(total_usd))}</div></div>
  </div>
</section>
<div class="seo-grid">
  <div>
    <div class="seo-card"><h2>Latest {esc(sec_name)} Rounds</h2><div class="seo-list">{cards}</div></div>
    {faq_html}
  </div>
  <aside>
    <div class="seo-card"><h2>Active Investors in {esc(sec_name)}</h2><div class="seo-chip-list">{top_invs or '<span class="seo-row-desc">—</span>'}</div></div>
    <div class="seo-card"><h2>Other Sectors</h2><p class="seo-row-desc"><a href="/sectors">Browse all sectors →</a></p></div>
  </aside>
</div>"""
        return 200, "text/html; charset=utf-8", render_layout(
            title=f"{sec_name} Startup Funding Rounds (Updated Daily) | {SITE_NAME}",
            description=f"Track the latest {sec_name} startup funding rounds ({len(matched)} rounds, {fmt_usd_clean(total_usd)} logged), lead investors, and direct company websites.",
            canonical_path=f"/sector/{slug}",
            body_html=body,
            json_ld=[item_list_ld] + ([faq_ld] if faq_ld else []),
            active_nav="sectors",
        )

    def render_stages_index(self) -> str:
        rounds = self._load_all_rounds()
        cards = []
        for slug, label, grp, desc in STAGE_HUBS:
            m = [r for r in rounds if (r.get("stage_group") or "seed").lower() == grp]
            tot = sum(float(r.get("amount_usd") or 0) for r in m)
            cards.append(
                f'<a class="seo-hub-card" href="/stage/{slug}">'
                f'<div class="seo-hub-name">{esc(label)}</div>'
                f'<div class="seo-hub-meta">{len(m)} rounds · {esc(fmt_usd_clean(tot))}</div>'
                f'<div class="seo-row-desc" style="margin-top:6px">{esc(desc)}</div>'
                f'</a>'
            )
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><span>Stages</span></nav>
<section class="seo-hero">
  <h1 class="seo-h1">Startup Funding by Stage</h1>
  <p class="seo-sub">Track global startup funding rounds from Pre-Seed &amp; Seed through Series A, Series B, and Series C+.</p>
</section>
<div class="seo-hub-grid">{"".join(cards)}</div>"""
        return render_layout(
            title=f"Startup Funding Rounds by Stage (Seed to Series C+) | {SITE_NAME}",
            description="Browse daily startup funding rounds by stage: Seed & Pre-Seed, Series A, Series B, and Series C+.",
            canonical_path="/stages",
            body_html=body,
            active_nav="stages",
        )

    def render_stage_page(self, slug: str) -> tuple[int, str, str]:
        grp = STAGE_SLUG_TO_GROUP.get(slug)
        if not grp:
            return 404, "text/html; charset=utf-8", render_layout(
                title=f"Stage Not Found | {SITE_NAME}",
                description="This funding stage page was not found.",
                canonical_path=f"/stage/{slug}",
                body_html='<div class="seo-hero"><h1 class="seo-h1">Stage not found</h1><p class="seo-sub">Browse all stages on <a href="/stages">Venture News</a>.</p></div>',
                noindex=True,
            )
        label, desc = next((l, d) for s, l, _, d in STAGE_HUBS if s == slug)
        rounds = [r for r in self._load_all_rounds() if (r.get("stage_group") or "seed").lower() == grp]
        total_usd = sum(float(r.get("amount_usd") or 0) for r in rounds)
        cards = "".join(self._round_card_html(r) for r in rounds[:120])
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><a href="/stages">Stages</a><span>/</span><span>{esc(label)}</span></nav>
<section class="seo-hero">
  <h1 class="seo-h1">Latest {esc(label)} Startup Funding Rounds</h1>
  <p class="seo-sub">{esc(desc)}</p>
  <div class="seo-stats">
    <div class="seo-stat"><div class="seo-stat-k">Tracked Rounds</div><div class="seo-stat-v">{len(rounds)}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Total Capital</div><div class="seo-stat-v">{esc(fmt_usd_clean(total_usd))}</div></div>
  </div>
</section>
<div class="seo-card"><h2>{esc(label)} Rounds (Newest First)</h2><div class="seo-list">{cards}</div></div>"""
        return 200, "text/html; charset=utf-8", render_layout(
            title=f"Latest {label} Startup Funding Rounds (Updated Daily) | {SITE_NAME}",
            description=f"{desc} Currently tracking {len(rounds)} {label} rounds totaling {fmt_usd_clean(total_usd)}.",
            canonical_path=f"/stage/{slug}",
            body_html=body,
            active_nav="stages",
        )

    def render_month_page(self, ym: str) -> tuple[int, str, str]:
        if not re.match(r"^\d{4}-\d{2}$", ym):
            return 404, "text/html; charset=utf-8", render_vn_native_layout(
                title=f"Archive Not Found | {SITE_NAME}",
                description="Monthly funding digest not found.",
                canonical_path=f"/funding/{ym}",
                body_html='<div class="vn-panel" style="padding:20px"><h1 class="vn-today-title">Archive not found</h1><p class="vn-today-sub"><a href="/startups">Browse all funded startups</a>.</p></div>',
                noindex=True,
                active_nav="",
            )
        all_rounds = self._load_all_rounds()
        months_avail = sorted(
            {str(r.get("announced_date") or "")[:7] for r in all_rounds if re.match(r"^\d{4}-\d{2}$", str(r.get("announced_date") or "")[:7])},
            reverse=True,
        )
        rounds = [r for r in all_rounds if (r.get("announced_date") or "").startswith(ym)]
        if not rounds:
            return 404, "text/html; charset=utf-8", render_vn_native_layout(
                title=f"No Rounds for {ym} | {SITE_NAME}",
                description="No startup funding rounds recorded for this month.",
                canonical_path=f"/funding/{ym}",
                body_html='<div class="vn-panel" style="padding:20px"><h1 class="vn-today-title">No rounds found</h1><p class="vn-today-sub"><a href="/startups">Browse all funded startups</a>.</p></div>',
                noindex=True,
                active_nav="",
            )
        month_label = fmt_month(ym)
        # Default sort: newest first (matching homepage Funding Radar), ties by largest
        rounds.sort(key=lambda r: (str(r.get("announced_date") or ""), float(r.get("amount_usd") or 0)), reverse=True)
        total_usd = sum(float(r.get("amount_usd") or 0) for r in rounds)

        sec_counts: Counter[str] = Counter()
        inv_counts: Counter[str] = Counter()
        by_stage: dict[str, list[dict[str, Any]]] = {"Seed": [], "Series A": [], "Series B": [], "Series C+": []}
        compact_rows = []
        for r in rounds:
            sec = str(r.get("sector") or "AI & Software").strip()
            sec_counts[sec] += 1
            leads = [x for x in (r.get("lead_investors") or r.get("investors") or []) if x]
            for inv in leads:
                inv_counts[inv] += 1
            bkt = self._stage_bucket_label(r.get("stage") or "", r.get("stage_group") or "")
            by_stage[bkt].append(r)
            name = str(r.get("name") or "").strip()
            slug = str(r.get("company_slug") or slugify(name))
            amt_usd = float(r.get("amount_usd") or 0)
            amt_disp = r.get("amount_display") or (fmt_usd_clean(amt_usd) if amt_usd > 0 else "Undisclosed")
            website = str(r.get("website") or "").strip()
            dom = self._norm_source_domain(website) or domain_of(website)
            city = str(r.get("city") or "").strip()
            country = str(r.get("country") or "").strip()
            loc = f"{city}, {country}" if (city and country and country.lower() not in city.lower()) else (city or country)
            sbg, sfg, sbd = _vn_sector_style(sec)
            compact_rows.append({
                "n": name,
                "s": slug,
                "a": round(amt_usd),
                "ad": amt_disp,
                "b": bkt,
                "sc": _vn_stage_cls(bkt),
                "sec": sec,
                "ss": self._short_sector_label(sec),
                "sbg": sbg,
                "sfg": sfg,
                "sbd": sbd,
                "inv": leads[0] if leads else "",
                "invs": slugify(leads[0]) if leads else "",
                "d": str(r.get("short_description") or "").strip(),
                "w": with_ref(website) if website else "",
                "dom": dom,
                "loc": loc,
                "dt": str(r.get("announced_date") or "")[:10],
                "md": self._short_date_md(r.get("announced_date") or ""),
                "q": f"{name} {sec} {bkt} {' '.join(leads)} {r.get('short_description') or ''} {loc}".lower(),
            })

        top_sec = sec_counts.most_common(1)[0][0] if sec_counts else ""
        lucide_prev = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg>'
        lucide_next = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg>'
        lucide_arrow = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>'
        lucide_search = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#8c90a4" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>'

        prev_m = next((m for m in months_avail if m < ym), None)
        next_m = next((m for m in reversed(months_avail) if m > ym), None)
        nav_pills = (
            '<div class="vn-today-nav">'
            + (f'<a class="vn-pill-link" href="/funding/{esc(prev_m)}">{lucide_prev}<span>{esc(fmt_month(prev_m))}</span></a>' if prev_m else "")
            + (f'<a class="vn-pill-link" href="/funding/{esc(next_m)}"><span>{esc(fmt_month(next_m))}</span>{lucide_next}</a>' if next_m else "")
            + '<a class="vn-pill-link" href="/today">Today</a>'
            + '<a class="vn-pill-link" href="/this-week">7-Day</a>'
            + '<a class="vn-pill-link" href="/startups">All Startups</a>'
            + '</div>'
        )

        # Server-render top 10 per stage column for instant first paint & SEO (zero DOM bloat)
        PER_COL = 10
        ssr_stage_cols = []
        for bkt in ("Seed", "Series A", "Series B", "Series C+"):
            items = by_stage[bkt]
            if not items:
                continue
            scls = _vn_stage_cls(bkt)
            col_usd = sum(float(x.get("amount_usd") or 0) for x in items)
            cards_html = "".join(self._native_radar_card_html(x) for x in items[:PER_COL])
            rem = len(items) - PER_COL
            more_btn = (
                f'<button type="button" class="vn-col-more" data-expand-col="stage:{esc(bkt)}">'
                f'<span>See {rem} more</span>{lucide_arrow}</button>'
                if rem > 0 else ""
            )
            ssr_stage_cols.append(
                f'<section class="vn-col">'
                f'<div class="vn-col-head">'
                f'<span class="vn-col-title">{_vn_stage_svg(scls)}<span>{esc(bkt)}</span><span class="vn-col-cnt">{len(items)}</span></span>'
                f'<span class="vn-amt {scls}">{esc(fmt_usd_clean(col_usd) if col_usd > 0 else "—")}</span>'
                f'</div>'
                f'{cards_html}{more_btn}'
                f'</section>'
            )

        sec_chips = "".join(
            f'<a class="vn-chip" href="/sector/{esc(slugify(s))}"><span>{esc(s)}</span><span class="vn-col-cnt">{c}</span></a>'
            for s, c in sec_counts.most_common(12)
        )
        inv_chips = "".join(
            f'<a class="vn-chip" href="/investor/{esc(slugify(nm))}"><span>{esc(nm)}</span><span class="vn-col-cnt">{c}</span></a>'
            for nm, c in inv_counts.most_common(16)
        )
        month_chips = "".join(
            f'<a class="vn-chip" href="/funding/{esc(m)}"'
            + (' style="background:#eef1fc;border-color:#cfd6f2;color:#273287;font-weight:700"' if m == ym else '')
            + f'>{esc(fmt_month(m))}</a>'
            for m in months_avail[:12]
        )

        sub_line = f"<strong>{esc(fmt_usd_clean(total_usd))}</strong> across <strong>{len(rounds):,} verified rounds</strong>" + (f" &middot; {esc(top_sec)} leading" if top_sec else "")
        data_json = json.dumps(compact_rows, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

        month_js = f"""
<script id="vn-month-data" type="application/json">{data_json}</script>
<script>(function(){{
  var dataEl = document.getElementById('vn-month-data');
  var root = document.getElementById('vn-month-radar');
  var mount = document.getElementById('vn-month-mount');
  var cntEl = document.getElementById('vn-month-count');
  if (!dataEl || !root || !mount) return;
  var ALL = [];
  try {{ ALL = JSON.parse(dataEl.textContent || '[]'); }} catch (_) {{ return; }}
  var view = 'stages', sort = 'newest', q = '', expanded = {{}}, allLimit = 40;
  var STAGE_ORDER = ['Seed', 'Series A', 'Series B', 'Series C+'];
  var EXT_SVG = '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 7h10v10"/><path d="M7 17 17 7"/></svg>';
  var ARR_SVG = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>';
  var STAGE_ICO = {{
    'is-seed': '{_vn_stage_svg("is-seed")}',
    'is-series-a': '{_vn_stage_svg("is-series-a")}',
    'is-series-b': '{_vn_stage_svg("is-series-b")}',
    'is-growth': '{_vn_stage_svg("is-growth")}'
  }};
  function esc(s) {{ return String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }}
  function fmtUsd(n) {{
    if (!n || n <= 0) return '—';
    if (n >= 1e9) return '$' + (n / 1e9).toFixed(2).replace(/\\.?0+$/, '') + 'B';
    if (n >= 1e6) return '$' + (n / 1e6).toFixed(1).replace(/\\.0$/, '') + 'M';
    if (n >= 1e3) return '$' + Math.round(n / 1e3) + 'K';
    return '$' + Math.round(n);
  }}
  function cardHtml(r) {{
    var init = esc((r.n || 'S').slice(0, 1).toUpperCase());
    var fav = r.dom
      ? '<img class="vn-radar-logo" src="https://www.google.com/s2/favicons?domain=' + encodeURIComponent(r.dom) + '&sz=64" alt="" loading="lazy" onerror="this.outerHTML=\\'<span class=\\\\&quot;vn-radar-mono\\\\&quot;>' + init + '</span>\\'">'
      : '<span class="vn-radar-mono">' + init + '</span>';
    var inv = r.inv ? '<a class="vn-radar-inv" href="/investor/' + esc(r.invs) + '" title="' + esc(r.inv) + '">' + esc(r.inv) + '</a>' : '';
    var domPill = (r.w && r.dom) ? '<a class="vn-domain-pill" href="' + esc(r.w) + '" target="_blank" rel="nofollow ugc noopener"><span>' + esc(r.dom) + '</span>' + EXT_SVG + '</a>' : '';
    var loc = r.loc ? '<span class="vn-radar-city">' + esc(r.loc) + '</span>' : '';
    var dt = r.md ? '<div class="vn-sub-date">' + esc(r.md) + '</div>' : '';
    var desc = r.d ? '<p class="vn-radar-desc">' + esc(r.d) + '</p>' : '';
    return '<article class="vn-radar-card">' +
      '<div class="vn-radar-top"><div class="vn-radar-id">' + fav + '<div style="min-width:0;flex:1">' +
      '<a class="vn-radar-name" href="/startup/' + esc(r.s) + '">' + esc(r.n) + '</a>' +
      '<div class="vn-radar-meta"><a class="vn-sec-pill" href="/sector/' + esc(r.sec.toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'')) + '" style="background:' + r.sbg + ';color:' + r.sfg + ';border:1px solid ' + r.sbd + '">' + esc(r.ss) + '</a>' + inv + '</div>' +
      '</div></div><div class="vn-radar-right"><div class="vn-amt ' + r.sc + '">' + esc(r.ad) + '</div>' + dt + '</div></div>' +
      desc + '<div class="vn-radar-foot">' + domPill + loc + '</div></article>';
  }}
  function sortedList() {{
    var list = q ? ALL.filter(function(r){{ return r.q.indexOf(q) !== -1; }}) : ALL.slice();
    list.sort(function(a, b) {{
      if (sort === 'largest') return (b.a - a.a) || b.dt.localeCompare(a.dt);
      if (sort === 'smallest') {{
        var aa = a.a > 0 ? a.a : 1e15, bb = b.a > 0 ? b.a : 1e15;
        return (aa - bb) || b.dt.localeCompare(a.dt);
      }}
      return b.dt.localeCompare(a.dt) || (b.a - a.a);
    }});
    return list;
  }}
  function render() {{
    var list = sortedList();
    if (cntEl) cntEl.textContent = list.length.toLocaleString() + (list.length === 1 ? ' round' : ' rounds');
    if (!list.length) {{
      mount.className = '';
      mount.innerHTML = '<div style="padding:20px;color:#65687a;font-size:13.5px">No matching funding rounds.</div>';
      return;
    }}
    if (view === 'all') {{
      mount.className = 'vn-today-all';
      var slice = list.slice(0, allLimit);
      var rem = list.length - slice.length;
      mount.innerHTML = slice.map(cardHtml).join('') + (rem > 0 ? '<div style="grid-column:1/-1"><button type="button" class="vn-col-more" style="border:1px solid #e4e7f2;border-radius:10px" data-expand-all="1"><span>Show ' + Math.min(60, rem) + ' more (' + rem + ' remaining)</span>' + ARR_SVG + '</button></div>' : '');
      return;
    }}
    mount.className = 'vn-today-deck';
    var groups = {{}};
    list.forEach(function(r){{
      var k = view === 'stages' ? r.b : r.sec;
      (groups[k] = groups[k] || []).push(r);
    }});
    var keys = view === 'stages'
      ? STAGE_ORDER.filter(function(k){{ return groups[k] && groups[k].length; }})
      : Object.keys(groups).sort(function(a, b){{ return groups[b].length - groups[a].length; }});
    mount.innerHTML = keys.map(function(k){{
      var items = groups[k];
      var tot = items.reduce(function(acc, x){{ return acc + (x.a || 0); }}, 0);
      var expKey = view + ':' + k;
      var lim = expanded[expKey] ? items.length : 10;
      var shown = items.slice(0, lim);
      var rem = items.length - shown.length;
      var headLeft = view === 'stages'
        ? (STAGE_ICO[items[0].sc] || '') + '<span>' + esc(k) + '</span><span class="vn-col-cnt">' + items.length + '</span>'
        : '<span class="vn-sec-pill" style="background:' + items[0].sbg + ';color:' + items[0].sfg + ';border:1px solid ' + items[0].sbd + '">' + esc(items[0].ss) + '</span><span class="vn-col-cnt">' + items.length + '</span>';
      var amtCls = view === 'stages' ? ('vn-amt ' + items[0].sc) : 'vn-amt';
      var moreBtn = rem > 0 ? '<button type="button" class="vn-col-more" data-expand-col="' + esc(expKey) + '"><span>See ' + rem + ' more</span>' + ARR_SVG + '</button>' : '';
      return '<section class="vn-col"><div class="vn-col-head"><span class="vn-col-title">' + headLeft + '</span><span class="' + amtCls + '">' + esc(fmtUsd(tot)) + '</span></div>' + shown.map(cardHtml).join('') + moreBtn + '</section>';
    }}).join('');
  }}
  root.addEventListener('click', function(ev){{
    var vBtn = ev.target.closest && ev.target.closest('[data-month-view]');
    if (vBtn) {{
      view = vBtn.getAttribute('data-month-view') || 'stages';
      root.querySelectorAll('[data-month-view]').forEach(function(b){{ b.classList.toggle('is-active', b === vBtn); }});
      render(); return;
    }}
    var sBtn = ev.target.closest && ev.target.closest('[data-month-sort]');
    if (sBtn) {{
      sort = sBtn.getAttribute('data-month-sort') || 'newest';
      root.querySelectorAll('[data-month-sort]').forEach(function(b){{ b.classList.toggle('is-active', b === sBtn); }});
      render(); return;
    }}
    var eBtn = ev.target.closest && ev.target.closest('[data-expand-col]');
    if (eBtn) {{
      expanded[eBtn.getAttribute('data-expand-col')] = true;
      render(); return;
    }}
    var aBtn = ev.target.closest && ev.target.closest('[data-expand-all]');
    if (aBtn) {{
      allLimit += 60;
      render(); return;
    }}
  }});
  var inp = document.getElementById('vn-month-search');
  if (inp) inp.addEventListener('input', function(){{ q = (inp.value || '').trim().toLowerCase(); allLimit = 40; render(); }});
}})();</script>"""

        col_ld = {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": f"Startup Funding Rounds in {month_label} — {SITE_NAME}",
            "url": f"{SITE_URL}/funding/{ym}",
            "description": f"{len(rounds)} verified startup funding rounds totaling {fmt_usd_clean(total_usd)} in {month_label}.",
        }
        body = f"""
<nav class="vn-crumb"><a href="/">Venture News</a><span>/</span><a href="/startups">Startups</a><span>/</span><span>{esc(month_label)}</span></nav>
<div class="vn-today-head">
  <div>
    <h1 class="vn-today-title">Startup Funding — {esc(month_label)}</h1>
    <p class="vn-today-sub">{sub_line}</p>
  </div>
  {nav_pills}
</div>
<div class="vn-show-grid" style="margin-top:0">
  <section class="vn-panel" id="vn-month-radar">
    <div class="vn-toolbar">
      <div class="vn-toolbar-row">
        <div class="vn-seg" role="tablist" aria-label="Group funding rounds">
          <button type="button" class="vn-seg-btn is-active" data-month-view="stages">Stages</button>
          <button type="button" class="vn-seg-btn" data-month-view="sectors">Sectors</button>
          <button type="button" class="vn-seg-btn" data-month-view="all">All</button>
        </div>
        <div class="vn-sort-group" aria-label="Sort funding rounds">
          <button type="button" class="vn-sort-btn is-active" data-month-sort="newest">Newest</button>
          <button type="button" class="vn-sort-btn" data-month-sort="largest">Largest</button>
          <button type="button" class="vn-sort-btn" data-month-sort="smallest">Smallest</button>
        </div>
      </div>
      <div class="vn-toolbar-row" style="flex-wrap:nowrap">
        <label class="vn-search" style="max-width:none;flex:1">{lucide_search}<input id="vn-month-search" type="search" placeholder="Filter {len(rounds):,} startups, sectors, or investors..." autocomplete="off"></label>
        <span class="vn-col-cnt" id="vn-month-count" style="white-space:nowrap;flex-shrink:0">{len(rounds):,} rounds</span>
      </div>
    </div>
    <div class="vn-today-deck" id="vn-month-mount">{"".join(ssr_stage_cols)}</div>
  </section>
  <aside>
    <section class="vn-side-card"><h3>Top Sectors ({esc(month_label)})</h3><div class="vn-chip-wrap">{sec_chips}</div></section>
    <section class="vn-side-card"><h3>Active Investors ({esc(month_label)})</h3><div class="vn-chip-wrap">{inv_chips}</div></section>
    <section class="vn-side-card"><h3>Monthly Archives</h3><div class="vn-chip-wrap">{month_chips}</div></section>
  </aside>
</div>
{month_js}"""
        return 200, "text/html; charset=utf-8", render_vn_native_layout(
            title=f"Startup Funding Rounds in {month_label} ({len(rounds)} Deals) | {SITE_NAME}",
            description=f"Browse {len(rounds)} global startup funding rounds totaling {fmt_usd_clean(total_usd)} announced in {month_label}, with lead investors and direct links.",
            canonical_path=f"/funding/{ym}",
            body_html=body,
            json_ld=[col_ld],
            active_nav="",
            wide=True,
        )

    def render_regions_index(self) -> str:
        rounds = self._load_all_rounds()
        by_reg: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rounds:
            reg = classify_region(r.get("hq") or "")
            if reg:
                by_reg[reg].append(r)
        cards = []
        for slug, label, desc in REGION_HUBS:
            m = by_reg.get(slug) or []
            tot = sum(float(r.get("amount_usd") or 0) for r in m)
            cards.append(
                f'<a class="seo-hub-card" href="/region/{slug}">'
                f'<div class="seo-hub-name">{esc(label)}</div>'
                f'<div class="seo-hub-meta">{len(m)} rounds · {esc(fmt_usd_clean(tot))}</div>'
                f'<div class="seo-row-desc" style="margin-top:6px">{esc(desc)}</div>'
                f'</a>'
            )
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><span>Regions</span></nav>
<section class="seo-hero">
  <h1 class="seo-h1">Global Startup Funding by Region</h1>
  <p class="seo-sub">Track newly funded startups across the United States, Europe, the UK, India, Israel, Asia-Pacific, Canada, Latin America, and MENA &amp; Africa — updated daily.</p>
</section>
<div class="seo-hub-grid">{"".join(cards)}</div>"""
        return render_layout(
            title=f"Global Startup Funding by Region (Updated Daily) | {SITE_NAME}",
            description="Browse daily startup funding rounds by region: United States, Europe, UK, India, Israel, Asia-Pacific, Canada, Latin America, and Middle East & Africa.",
            canonical_path="/regions",
            body_html=body,
            active_nav="regions",
        )

    def render_region_page(self, slug: str) -> tuple[int, str, str]:
        if slug not in REGION_SLUG_MAP:
            return 404, "text/html; charset=utf-8", render_layout(
                title=f"Region Not Found | {SITE_NAME}",
                description="This funding region page was not found.",
                canonical_path=f"/region/{slug}",
                body_html='<div class="seo-hero"><h1 class="seo-h1">Region not found</h1><p class="seo-sub">Browse all regions on <a href="/regions">Venture News</a>.</p></div>',
                noindex=True,
            )
        label, desc = REGION_SLUG_MAP[slug]
        matched = [r for r in self._load_all_rounds() if classify_region(r.get("hq") or "") == slug]
        total_usd = sum(float(r.get("amount_usd") or 0) for r in matched)
        sec_counts = Counter(r.get("sector") or "AI & Software" for r in matched)
        inv_counts = Counter()
        for r in matched:
            for x in (r["lead_investors"] or r["investors"]):
                if x:
                    inv_counts[x] += 1
        top_secs = "".join(
            f'<a class="seo-chip" href="/sector/{esc(slugify(s))}">{esc(s)} <span class="seo-chip-sub">({c})</span></a>'
            for s, c in sec_counts.most_common(8)
        )
        top_invs = "".join(
            f'<a class="seo-chip" href="/investor/{esc(slugify(nm))}">{esc(nm)} <span class="seo-chip-sub">({c})</span></a>'
            for nm, c in inv_counts.most_common(12)
        )
        cards = "".join(self._round_card_html(r) for r in matched[:120])
        top_names = ", ".join(r["name"] for r in matched[:5])
        faq_html, faq_ld = render_faq_card_and_ld([
            (
                f"Which {label} startups recently raised funding?",
                f"Recently funded {label} startups tracked on Venture News include {top_names}, among {len(matched)} rounds totaling {fmt_usd_clean(total_usd)}."
                if matched else f"Venture News tracks {label} startup funding rounds daily.",
            ),
            (
                f"What sectors are getting funded in {label}?",
                f"Top sectors in {label} include {', '.join(s for s, _ in sec_counts.most_common(4))}."
                if sec_counts else f"{label} startups raise across AI, fintech, biotech, and SaaS.",
            ),
        ])
        item_list_ld = {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "name": f"{label} Startup Funding Rounds",
            "numberOfItems": len(matched),
            "itemListElement": [
                {"@type": "ListItem", "position": idx + 1, "name": r["name"], "url": f"{SITE_URL}/startup/{r['company_slug']}"}
                for idx, r in enumerate(matched[:20])
            ],
        }
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><a href="/regions">Regions</a><span>/</span><span>{esc(label)}</span></nav>
<section class="seo-hero">
  <h1 class="seo-h1">{esc(label)} Startup Funding Rounds</h1>
  <p class="seo-sub">{esc(desc)}</p>
  <div class="seo-stats">
    <div class="seo-stat"><div class="seo-stat-k">Tracked Rounds</div><div class="seo-stat-v">{len(matched)}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Total Capital</div><div class="seo-stat-v">{esc(fmt_usd_clean(total_usd))}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Top Sector</div><div class="seo-stat-v" style="font-size:16px">{esc(sec_counts.most_common(1)[0][0] if sec_counts else "—")}</div></div>
  </div>
</section>
<div class="seo-grid">
  <div>
    <div class="seo-card"><h2>Latest {esc(label)} Rounds</h2><div class="seo-list">{cards or '<p class="seo-row-desc">No rounds recorded yet.</p>'}</div></div>
    {faq_html}
  </div>
  <aside>
    <div class="seo-card"><h2>Top Sectors in {esc(label)}</h2><div class="seo-chip-list">{top_secs or '<span class="seo-row-desc">—</span>'}</div></div>
    <div class="seo-card"><h2>Active Investors in {esc(label)}</h2><div class="seo-chip-list">{top_invs or '<span class="seo-row-desc">—</span>'}</div></div>
    <div class="seo-card"><h2>Other Regions</h2><p class="seo-row-desc"><a href="/regions">Browse all regions →</a></p></div>
  </aside>
</div>"""
        return 200, "text/html; charset=utf-8", render_layout(
            title=f"{label} Startup Funding Rounds (Updated Daily) | {SITE_NAME}",
            description=f"Track the latest {label} startup funding rounds ({len(matched)} rounds, {fmt_usd_clean(total_usd)} logged), lead investors, and direct company websites.",
            canonical_path=f"/region/{slug}",
            body_html=body,
            json_ld=[item_list_ld] + ([faq_ld] if faq_ld else []),
            active_nav="regions",
            og_image=f"/og/region/{slug}.png",
        )

    def _build_city_index(self, rounds: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        city_map: dict[str, dict[str, Any]] = {}
        for r in rounds:
            ci = normalize_city(r.get("hq") or "")
            if not ci:
                continue
            cslug, cname = ci
            if cslug not in city_map:
                city_map[cslug] = {
                    "slug": cslug,
                    "name": cname,
                    "rounds": [],
                    "total_usd": 0.0,
                    "sectors": Counter(),
                    "investors": Counter(),
                    "regions": Counter(),
                }
            entry = city_map[cslug]
            entry["rounds"].append(r)
            entry["total_usd"] += float(r.get("amount_usd") or 0)
            entry["sectors"][r.get("sector") or "AI & Software"] += 1
            reg = classify_region(r.get("hq") or "")
            if reg:
                entry["regions"][reg] += 1
            for inv in (r.get("lead_investors") or r.get("investors") or []):
                if inv:
                    entry["investors"][inv] += 1
        return city_map

    def render_cities_index(self) -> str:
        rounds = self._load_all_rounds()
        city_map = self._build_city_index(rounds)
        ranked = sorted(
            [c for c in city_map.values() if len(c["rounds"]) >= 2],
            key=lambda x: (len(x["rounds"]), x["total_usd"]),
            reverse=True,
        )
        cards = []
        ld_items = []
        for idx, c in enumerate(ranked[:80], 1):
            top_sec = c["sectors"].most_common(1)[0][0] if c["sectors"] else "AI & Software"
            reg_slug = c["regions"].most_common(1)[0][0] if c["regions"] else None
            reg_lbl = REGION_SLUG_MAP[reg_slug][0] if (reg_slug and reg_slug in REGION_SLUG_MAP) else ""
            cards.append(
                f'<a class="seo-hub-card" href="/city/{esc(c["slug"])}">'
                f'<div class="seo-hub-name">{esc(c["name"])}</div>'
                f'<div class="seo-hub-meta">{len(c["rounds"])} rounds · {esc(fmt_usd_clean(c["total_usd"]))}</div>'
                f'<div class="seo-row-desc" style="margin-top:5px">{esc(top_sec)}' + (f' · {esc(reg_lbl)}' if reg_lbl else '') + '</div>'
                f'</a>'
            )
            if idx <= 25:
                ld_items.append({"@type": "ListItem", "position": idx, "name": f"{c['name']} Startups", "url": f"{SITE_URL}/city/{c['slug']}"})
        top5 = ", ".join(f"{c['name']} ({len(c['rounds'])} rounds)" for c in ranked[:5])
        faq_html, faq_ld = render_faq_card_and_ld([
            (
                "Which cities have the most startup funding rounds right now?",
                f"Top global startup cities tracked on Venture News include {top5}.",
            ),
            (
                "How often are city startup funding hubs updated?",
                "Every city hub updates automatically each day as newly announced Seed through Series C+ funding rounds are verified and logged.",
            ),
        ])
        item_list_ld = {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "name": "Top Global Startup Funding Cities",
            "numberOfItems": len(ranked),
            "itemListElement": ld_items,
        }
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><span>Cities</span></nav>
<section class="seo-hero">
  <h1 class="seo-h1">Global Startup Funding by City</h1>
  <p class="seo-sub">Explore recently funded startups, total capital raised, top sectors, and active local investors across {len(ranked)} global startup hubs — updated daily.</p>
  <div class="seo-pills">
    <a class="seo-pill" href="/regions">By Region</a>
    <a class="seo-pill" href="/sectors">By Sector</a>
    <a class="seo-pill" href="/stages">By Stage</a>
    <a class="seo-pill" href="/biggest-rounds">Biggest Rounds</a>
  </div>
</section>
<div class="seo-hub-grid" style="margin-bottom:18px">{"".join(cards)}</div>
{faq_html}"""
        return render_layout(
            title=f"Global Startup Funding by City (Updated Daily) | {SITE_NAME}",
            description="Track newly funded startups by city across San Francisco, New York, London, Bengaluru, Paris, Tokyo, Tel Aviv, Austin, Berlin, Singapore, and 40+ global hubs.",
            canonical_path="/cities",
            body_html=body,
            json_ld=[item_list_ld] + ([faq_ld] if faq_ld else []),
            active_nav="cities",
        )

    def render_city_page(self, slug: str) -> tuple[int, str, str]:
        rounds = self._load_all_rounds()
        city_map = self._build_city_index(rounds)
        c = city_map.get(slug)
        if not c:
            return 404, "text/html; charset=utf-8", render_layout(
                title=f"City Not Found | {SITE_NAME}",
                description="This startup city page was not found on Venture News.",
                canonical_path=f"/city/{slug}",
                body_html='<div class="seo-hero"><h1 class="seo-h1">City not found</h1><p class="seo-sub">Browse all startup hubs on <a href="/cities">Venture News</a>.</p></div>',
                noindex=True,
            )
        cname = c["name"]
        matched = c["rounds"]
        total_usd = c["total_usd"]
        reg_slug = c["regions"].most_common(1)[0][0] if c["regions"] else None
        reg_lbl = REGION_SLUG_MAP[reg_slug][0] if (reg_slug and reg_slug in REGION_SLUG_MAP) else None

        top_secs = "".join(
            f'<a class="seo-chip" href="/sector/{esc(slugify(s))}">{esc(s)} <span class="seo-chip-sub">({cnt})</span></a>'
            for s, cnt in c["sectors"].most_common(8)
        )
        top_invs = "".join(
            f'<a class="seo-chip" href="/investor/{esc(slugify(nm))}">{esc(nm)} <span class="seo-chip-sub">({cnt})</span></a>'
            for nm, cnt in c["investors"].most_common(12)
        )
        other_cities = sorted(
            [x for x in city_map.values() if x["slug"] != slug and len(x["rounds"]) >= 3],
            key=lambda x: len(x["rounds"]),
            reverse=True,
        )[:10]
        other_chips = "".join(
            f'<a class="seo-chip" href="/city/{esc(x["slug"])}">{esc(x["name"])} <span class="seo-chip-sub">({len(x["rounds"])})</span></a>'
            for x in other_cities
        )
        cards = "".join(self._round_card_html(r) for r in matched[:120])
        top_names = ", ".join(r["name"] for r in matched[:5])
        top_sec_str = ", ".join(s for s, _ in c["sectors"].most_common(4))
        md_brief = (
            f"{cname} Startup Funding ({datetime.date.today().isoformat()}) — {len(matched)} rounds · {fmt_usd_clean(total_usd)} logged:\n"
            + "\n".join(
                f"- **{r['name']}** ({r.get('amount_display') or fmt_usd_clean(r.get('amount_usd'))}, {r.get('stage') or 'Funding'}) — {r.get('short_description') or r.get('sector') or ''}"
                for r in matched[:6]
            )
            + f"\nLive {cname} tracker: {SITE_URL}/city/{slug}"
        )
        tweet_txt = f"{cname} Startup Funding: {len(matched)} verified rounds totaling {fmt_usd_clean(total_usd)} tracked on Venture News (top sectors: {top_sec_str})."

        faq_html, faq_ld = render_faq_card_and_ld([
            (
                f"Which {cname} startups recently raised funding?",
                f"Recently funded {cname} startups tracked on Venture News include {top_names}, among {len(matched)} verified rounds totaling {fmt_usd_clean(total_usd)}.",
            ),
            (
                f"What sectors are getting funded in {cname}?",
                f"The most active startup sectors in {cname} are {top_sec_str}." if top_sec_str else f"{cname} startups raise across AI, fintech, biotech, and SaaS.",
            ),
            (
                f"Who are the most active VC investors in {cname}?",
                f"Active investors backing {cname} startups include {', '.join(nm for nm, _ in c['investors'].most_common(6))}."
                if c["investors"] else f"Global and local VC funds back {cname} startups from Seed to Series C+.",
            ),
        ])
        item_list_ld = {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "name": f"{cname} Startup Funding Rounds",
            "numberOfItems": len(matched),
            "itemListElement": [
                {"@type": "ListItem", "position": idx + 1, "name": r["name"], "url": f"{SITE_URL}/startup/{r['company_slug']}"}
                for idx, r in enumerate(matched[:20])
            ],
        }
        reg_pill = f'<a class="seo-pill" href="/region/{esc(reg_slug)}">{esc(reg_lbl)}</a>' if (reg_slug and reg_lbl) else ""
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><a href="/cities">Cities</a><span>/</span><span>{esc(cname)}</span></nav>
<section class="seo-hero">
  <h1 class="seo-h1">{esc(cname)} Startup Funding Rounds</h1>
  <p class="seo-sub">Latest newly funded startups headquartered in {esc(cname)} — updated daily with round sizes, lead investors, and direct homepages.</p>
  <div class="seo-pills">{reg_pill}<a class="seo-cta-btn" href="/">Open Live Funding Radar →</a></div>
  <div class="seo-stats">
    <div class="seo-stat"><div class="seo-stat-k">Funded Startups</div><div class="seo-stat-v">{len(matched)}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Total Capital</div><div class="seo-stat-v">{esc(fmt_usd_clean(total_usd))}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Top Sector</div><div class="seo-stat-v" style="font-size:16px">{esc(c["sectors"].most_common(1)[0][0] if c["sectors"] else "—")}</div></div>
  </div>
  {render_share_bar(f"{SITE_URL}/city/{slug}", tweet_txt, md_brief)}
</section>
<div class="seo-grid">
  <div>
    <div class="seo-card"><h2>Latest {esc(cname)} Funding Rounds ({len(matched)})</h2><div class="seo-list">{cards}</div></div>
    {faq_html}
  </div>
  <aside>
    <div class="seo-card"><h2>Top Sectors in {esc(cname)}</h2><div class="seo-chip-list">{top_secs or '<span class="seo-row-desc">—</span>'}</div></div>
    <div class="seo-card"><h2>Active Investors in {esc(cname)}</h2><div class="seo-chip-list">{top_invs or '<span class="seo-row-desc">—</span>'}</div></div>
    <div class="seo-card"><h2>Top Global Startup Cities</h2><div class="seo-chip-list">{other_chips}</div></div>
  </aside>
</div>"""
        return 200, "text/html; charset=utf-8", render_layout(
            title=f"{cname} Startup Funding Rounds ({len(matched)} Deals · Updated Daily) | {SITE_NAME}",
            description=f"Track the latest {cname} startup funding rounds ({len(matched)} deals, {fmt_usd_clean(total_usd)} logged), top sectors, active VCs, and direct startup websites.",
            canonical_path=f"/city/{slug}",
            body_html=body,
            json_ld=[item_list_ld] + ([faq_ld] if faq_ld else []),
            noindex=(len(matched) < 3),
            active_nav="cities",
        )

    def render_biggest_rounds_page(self) -> str:
        rounds = [r for r in self._load_all_rounds() if (r.get("amount_usd") or 0) > 0]
        ranked = sorted(rounds, key=lambda r: float(r.get("amount_usd") or 0), reverse=True)
        top_100 = ranked[:100]
        total_top = sum(float(r.get("amount_usd") or 0) for r in top_100)
        rows = []
        for idx, r in enumerate(top_100, 1):
            leads = r.get("lead_investors") or r.get("investors") or []
            lead_html = f'<a href="/investor/{esc(slugify(leads[0]))}">{esc(leads[0])}</a>' if leads else "—"
            sec = r.get("sector") or "AI & Software"
            rows.append(
                f'<tr>'
                f'<td><strong>#{idx}</strong></td>'
                f'<td><a href="/startup/{esc(r["company_slug"])}"><strong>{esc(r["name"])}</strong></a>'
                f'<div class="seo-row-desc">{esc(r.get("short_description") or "")}</div></td>'
                f'<td><strong style="color:var(--seo-accent)">{esc(r.get("amount_display") or fmt_usd_clean(r.get("amount_usd")))}</strong></td>'
                f'<td>{esc(r.get("stage") or r.get("stage_group"))}</td>'
                f'<td><a href="/sector/{esc(slugify(sec))}">{esc(sec)}</a></td>'
                f'<td>{lead_html}</td>'
                f'<td style="white-space:nowrap">{esc(fmt_date(r.get("announced_date", "")))}</td>'
                f'</tr>'
            )
        top5 = ", ".join(f"{r['name']} ({r.get('amount_display') or fmt_usd_clean(r.get('amount_usd'))})" for r in top_100[:5])
        faq_html, faq_ld = render_faq_card_and_ld([
            (
                "What are the biggest recent startup funding rounds?",
                f"The largest recent startup funding rounds tracked on Venture News include {top5}.",
            ),
            (
                "How often is this funding leaderboard updated?",
                "The Biggest Funding Rounds leaderboard updates automatically every day as new verified Seed through Series C+ and Growth announcements are logged.",
            ),
        ])
        item_list_ld = {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "name": "Biggest Startup Funding Rounds",
            "numberOfItems": len(top_100),
            "itemListElement": [
                {"@type": "ListItem", "position": idx + 1, "name": r["name"], "url": f"{SITE_URL}/startup/{r['company_slug']}"}
                for idx, r in enumerate(top_100[:20])
            ],
        }
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><span>Biggest Funding Rounds</span></nav>
<section class="seo-hero">
  <h1 class="seo-h1">Biggest Startup Funding Rounds (Live Leaderboard)</h1>
  <p class="seo-sub">The largest verified startup funding announcements tracked on Venture News, ranked by round size and updated daily.</p>
  <div class="seo-stats">
    <div class="seo-stat"><div class="seo-stat-k">Top {len(top_100)} Combined</div><div class="seo-stat-v">{esc(fmt_usd_clean(total_top))}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Largest Round</div><div class="seo-stat-v">{esc(top_100[0].get("amount_display") if top_100 else "—")}</div></div>
  </div>
</section>
<div class="seo-card">
  <h2>Top {len(top_100)} Largest Funding Rounds</h2>
  <div style="overflow-x:auto">
    <table class="seo-table">
      <thead><tr><th>#</th><th>Startup</th><th>Amount</th><th>Stage</th><th>Sector</th><th>Lead Investor</th><th>Date</th></tr></thead>
      <tbody>{"".join(rows)}</tbody>
    </table>
  </div>
</div>
{faq_html}"""
        return render_layout(
            title=f"Biggest Startup Funding Rounds (2026 Live Leaderboard) | {SITE_NAME}",
            description=f"See the largest recent startup funding rounds ({fmt_usd_clean(total_top)} across the top {len(top_100)} deals), ranked by size with lead investors and dossiers.",
            canonical_path="/biggest-rounds",
            body_html=body,
            json_ld=[item_list_ld] + ([faq_ld] if faq_ld else []),
            active_nav="biggest",
            og_image="/og/biggest-rounds.png",
        )

    def _weekly_rounds(self, days: int = 7) -> list[dict[str, Any]]:
        rounds = self._load_all_rounds()
        cutoff = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
        recent = [r for r in rounds if (r.get("announced_date") or "")[:10] >= cutoff]
        if len(recent) < 5:
            recent = rounds[:30]
        return recent

    def _today_rounds(self) -> tuple[list[dict[str, Any]], str]:
        rounds = self._load_all_rounds()
        today_dt = datetime.date.today()
        today_iso = today_dt.isoformat()
        exact = [r for r in rounds if (r.get("announced_date") or "")[:10] == today_iso]
        if len(exact) >= 3:
            return exact, "Today"
        cut_48h = (today_dt - datetime.timedelta(days=1)).isoformat()
        recent_48h = [r for r in rounds if (r.get("announced_date") or "")[:10] >= cut_48h]
        if len(recent_48h) >= 3:
            return recent_48h, "Last 48 Hours"
        return rounds[:15], "Latest Session"

    def _build_topic_index(self) -> dict[str, dict[str, Any]]:
        skip = {
            "macro", "opinion", "technical", "company", "podcast", "funding", "news",
            "seed", "pre-seed", "series-a", "series-b", "series-c", "series-d", "growth",
        }
        arts = fetch_arc_articles()
        topics: dict[str, dict[str, Any]] = {}
        for a in arts:
            tags = [str(t).strip().lower() for t in (a.get("tags") or []) if str(t).strip()]
            clean = [t for t in tags if t not in skip and not t.startswith("geo:") and re.match(r"^[a-z0-9][a-z0-9-]{1,48}$", t)]
            ts = int(a.get("time") or 0)
            dt = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d") if ts else ""
            for t in set(clean):
                entry = topics.setdefault(t, {"slug": t, "label": format_topic_label(t), "articles": [], "related": Counter(), "latest_ts": 0, "latest_date": ""})
                entry["articles"].append(a)
                if ts > entry["latest_ts"]:
                    entry["latest_ts"] = ts
                    entry["latest_date"] = dt
                for other in set(clean):
                    if other != t:
                        entry["related"][other] += 1
        for entry in topics.values():
            entry["articles"].sort(key=lambda x: int(x.get("time") or 0), reverse=True)
        return topics

    def _top_topics(self, min_count: int = 2, limit: int = 100) -> list[tuple[str, dict[str, Any]]]:
        tmap = self._build_topic_index()
        ranked = [(k, v) for k, v in tmap.items() if len(v["articles"]) >= min_count]
        ranked.sort(key=lambda kv: (len(kv[1]["articles"]), kv[1]["latest_ts"]), reverse=True)
        return ranked[:limit]

    def _vn_article_row(self, a: dict[str, Any]) -> str:
        url = a.get("url") or "/"
        cat = (a.get("category") or "venture").title()
        src = a.get("source") or domain_of(url)
        dom = self._norm_source_domain(url)
        src_html = (
            f'<a href="/source/{esc(quote(dom))}" style="color:inherit;text-decoration:none;font-weight:600">{esc(src)}</a>'
            if dom else f"<span>{esc(src)}</span>"
        )
        disc = f'<a href="/item?id={a["id"]}">Discuss</a>' if a.get("id") else ""
        return (
            '<div class="seo-row-card"><div>'
            f'<div class="seo-row-title"><a href="{esc(with_ref(url))}" target="_blank" rel="nofollow ugc noopener">{esc(a.get("title") or "")}</a></div>'
            f'<div class="seo-row-meta"><span>{esc(cat)}</span>{src_html}{disc}</div>'
            '</div></div>'
        )

    @staticmethod
    def _norm_source_domain(url_or_dom: str) -> str:
        raw = (url_or_dom or "").strip().lower()
        if not raw:
            return ""
        host = domain_of(raw) if "://" in raw else raw.split("/")[0].split(":")[0]
        for pref in ("www.", "m.", "amp."):
            if host.startswith(pref):
                host = host[len(pref):]
        if host in SISTER_HOSTS or not re.match(r"^[a-z0-9][a-z0-9.-]{2,100}\.[a-z]{2,16}$", host):
            return ""
        return host

    def _build_source_index(self) -> dict[str, dict[str, Any]]:
        skip_tags = {"funding", "opinion", "technical", "podcast", "news", "venture", "startup", "startups"}
        arts = fetch_arc_articles()
        sources: dict[str, dict[str, Any]] = {}
        for a in arts:
            dom = self._norm_source_domain(a.get("url") or "")
            if not dom:
                continue
            ts = int(a.get("time") or 0)
            dt = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d") if ts else ""
            cat = str(a.get("category") or "funding").strip().lower()
            src_name = str(a.get("source") or "").strip()
            entry = sources.setdefault(dom, {
                "domain": dom,
                "names": Counter(),
                "articles": [],
                "categories": Counter(),
                "topics": Counter(),
                "latest_ts": 0,
                "latest_date": "",
            })
            if src_name and src_name.lower() != dom:
                entry["names"][src_name] += 1
            entry["articles"].append(a)
            entry["categories"][cat] += 1
            for t in (a.get("tags") or []):
                tl = str(t).strip().lower()
                if tl and tl not in skip_tags and not tl.startswith("geo:") and re.match(r"^[a-z0-9][a-z0-9-]{1,48}$", tl):
                    entry["topics"][tl] += 1
            if ts > entry["latest_ts"]:
                entry["latest_ts"] = ts
                entry["latest_date"] = dt
        for dom, entry in sources.items():
            entry["articles"].sort(key=lambda x: int(x.get("time") or 0), reverse=True)
            entry["label"] = entry["names"].most_common(1)[0][0] if entry["names"] else dom
            entry["primary_cat"] = entry["categories"].most_common(1)[0][0] if entry["categories"] else "funding"
        return sources

    def _top_sources(self, min_count: int = 2, limit: int = 120) -> list[tuple[str, dict[str, Any]]]:
        smap = self._build_source_index()
        ranked = [(k, v) for k, v in smap.items() if len(v["articles"]) >= min_count]
        ranked.sort(key=lambda kv: (len(kv[1]["articles"]), kv[1]["latest_ts"]), reverse=True)
        return ranked[:limit]

    def render_source_rss(self, raw_domain: str) -> tuple[int, str, str]:
        dom = self._norm_source_domain(raw_domain)
        smap = self._build_source_index()
        info = smap.get(dom)
        if not info:
            return 404, "text/plain; charset=utf-8", "Unknown source RSS feed"
        label = info["label"]
        items_xml = []
        for a in info["articles"][:50]:
            title = a.get("title") or "Untitled"
            link = a.get("url") or f"{SITE_URL}/"
            comments = f"{SITE_URL}/item?id={a['id']}" if a.get("id") else SITE_URL
            ts = int(a.get("time") or time.time())
            pub_date = email.utils.formatdate(ts, usegmt=True)
            cat = (a.get("category") or "venture").title()
            desc = f"{label} ({dom}) — {cat} coverage curated on {SITE_NAME}."
            items_xml.append("\n".join([
                "    <item>",
                f"      <title>{esc(title)}</title>",
                f"      <link>{esc(link)}</link>",
                f'      <guid isPermaLink="false">{esc(link)}</guid>',
                f"      <pubDate>{esc(pub_date)}</pubDate>",
                f"      <comments>{esc(comments)}</comments>",
                f"      <description>{esc(desc)}</description>",
                "    </item>",
            ]))
        xml = "\n".join([
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
            "  <channel>",
            f"    <title>{esc(label)} ({esc(dom)}) — Curated on {SITE_NAME}</title>",
            f"    <link>{SITE_URL}/source/{esc(quote(dom))}</link>",
            f'    <atom:link href="{SITE_URL}/rss/source/{esc(quote(dom))}" rel="self" type="application/rss+xml" />',
            f"    <description>Curated startup funding &amp; VC stories from {esc(label)} ({esc(dom)}) tracked on {SITE_NAME}.</description>",
            *items_xml,
            "  </channel>",
            "</rss>",
        ])
        return 200, "application/rss+xml; charset=utf-8", xml

    def render_sources_page(self) -> str:
        ranked = self._top_sources(min_count=2, limit=150)
        total_stories = sum(len(info["articles"]) for _, info in ranked)
        cat_counts: Counter = Counter(info["primary_cat"] for _, info in ranked)
        lucide_rss = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 11a9 9 0 0 1 9 9"/><path d="M4 4a16 16 0 0 1 16 16"/><circle cx="5" cy="19" r="1"/></svg>'
        lucide_search = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>'
        cat_btns = [
            f'<button type="button" class="seo-chip is-src-filter is-active" data-cat="all" style="cursor:pointer;background:var(--seo-accent);color:#fff;border-color:var(--seo-accent)"><strong>All Sources</strong> ({len(ranked)})</button>'
        ]
        for cname, ccnt in cat_counts.most_common(8):
            cat_btns.append(
                f'<button type="button" class="seo-chip is-src-filter" data-cat="{esc(cname)}" style="cursor:pointer">'
                f'<strong>{esc(cname.title())}</strong> <span style="opacity:.7;font-size:12px">({ccnt})</span></button>'
            )
        rows = []
        for dom, info in ranked:
            fav = f"https://www.google.com/s2/favicons?domain={quote(dom)}&sz=32"
            lbl = info["label"]
            pcat = info["primary_cat"]
            sub_dom = f' <span style="color:var(--seo-muted);font-size:12px;font-weight:400">{esc(dom)}</span>' if lbl.lower() != dom else ""
            rows.append(
                f'<tr class="src-hub-row" data-cat="{esc(pcat)}" data-q="{esc((lbl + " " + dom + " " + pcat).lower())}">'
                f'<td><a href="/source/{esc(quote(dom))}" style="display:inline-flex;align-items:center;gap:8px;text-decoration:none;color:var(--seo-ink)">'
                f'<img src="{esc(fav)}" alt="" width="16" height="16" loading="lazy" style="border-radius:3px;flex-shrink:0">'
                f'<strong>{esc(lbl)}</strong>{sub_dom}</a></td>'
                f'<td><span class="seo-chip" style="padding:2px 8px;font-size:11.5px">{esc(pcat.title())}</span></td>'
                f'<td class="seo-num">{len(info["articles"])}</td>'
                f'<td>{esc(info["latest_date"] or "—")}</td>'
                f'<td><a href="/rss/source/{esc(quote(dom))}" style="display:inline-flex;align-items:center;gap:4px">{lucide_rss}<span>RSS</span></a></td>'
                f'</tr>'
            )
        faq_html, faq_ld = render_faq_card_and_ld([
            ("Which startup, VC, and tech publications does Venture News track?", f"Venture News curates {len(ranked)} recurring startup newsrooms, VC partner blogs, founder essays, and technical publications—including " + ", ".join(info["label"] for _, info in ranked[:6]) + "."),
            ("Can I follow a specific VC blog or startup publication via RSS?", f"Yes. Every publication page at {SITE_URL}/source/<domain> includes a dedicated RSS 2.0 feed at {SITE_URL}/rss/source/<domain>, or you can import all 4 news.fyi sites in one click via {SITE_URL}/network.opml."),
        ])
        col_ld = {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": f"Curated Startup & VC Sources Directory | {SITE_NAME}",
            "url": f"{SITE_URL}/sources",
            "description": f"Directory of {len(ranked)} startup newsrooms, VC blogs, founder newsletters, and technical publications curated on {SITE_NAME}.",
        }
        filter_js = """<script>(function(){
var activeCat='all',q='';
var inp=document.getElementById('src-search-input');
var btns=document.querySelectorAll('.is-src-filter');
var rows=document.querySelectorAll('.src-hub-row');
function apply(){
  var shown=0;
  rows.forEach(function(r){
    var ok=(activeCat==='all'||r.getAttribute('data-cat')===activeCat)&&(!q||(r.getAttribute('data-q')||'').indexOf(q)!==-1);
    r.style.display=ok?'':'none';
    if(ok)shown++;
  });
  var cnt=document.getElementById('src-shown-count');
  if(cnt)cnt.textContent=shown+' publications';
}
btns.forEach(function(b){b.addEventListener('click',function(){
  activeCat=b.getAttribute('data-cat')||'all';
  btns.forEach(function(x){var on=x===b;x.style.background=on?'var(--seo-accent)':'';x.style.color=on?'#fff':'';x.style.borderColor=on?'var(--seo-accent)':'';});
  apply();
});});
if(inp)inp.addEventListener('input',function(){q=(inp.value||'').trim().toLowerCase();apply();});
})();</script>"""
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><span>Sources</span></nav>
<section class="seo-hero">
  <h1 class="seo-h1">Curated Startup, VC &amp; Founder Sources</h1>
  <p class="seo-sub">Every startup newsroom, venture capital blog, founder newsletter, and engineering publication tracked on Venture News—with full curated archives and per-source RSS feeds.</p>
  <div class="seo-stats">
    <div class="seo-stat"><div class="seo-stat-k">Publications</div><div class="seo-stat-v">{len(ranked)}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Curated Stories</div><div class="seo-stat-v">{total_stories:,}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Per-Source RSS</div><div class="seo-stat-v">100%</div></div>
  </div>
</section>
<div class="seo-card" style="margin-bottom:18px">
  <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:12px">
    <div class="seo-chip-list" style="margin:0">{"".join(cat_btns)}</div>
    <label style="display:inline-flex;align-items:center;gap:6px;border:1px solid var(--seo-border);border-radius:8px;padding:6px 10px;background:var(--seo-surface)">
      {lucide_search}
      <input id="src-search-input" type="search" placeholder="Filter publications..." style="border:0;outline:0;background:transparent;color:var(--seo-ink);font-size:13px;width:180px">
    </label>
  </div>
  <div style="font-size:12.5px;color:var(--seo-muted);margin-bottom:10px" id="src-shown-count">{len(ranked)} publications</div>
  <div class="seo-table-wrap"><table class="seo-table"><thead><tr><th>Publication</th><th>Primary Mix</th><th class="seo-num">Stories</th><th>Latest</th><th>Feed</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>
</div>
{self._follow_strip_html()}
{faq_html}
{filter_js}"""
        return render_layout(
            title=f"Best Startup & VC News Sources ({len(ranked)} Publications) | {SITE_NAME}",
            description=f"Browse {len(ranked)} curated venture capital blogs, startup funding outlets, founder newsletters, and engineering sites tracked on Venture News with dedicated RSS feeds.",
            canonical_path="/sources",
            body_html=body,
            json_ld=[col_ld] + ([faq_ld] if faq_ld else []),
            active_nav="sources",
        )

    def render_source_page(self, raw_domain: str) -> tuple[int, str, str]:
        dom = self._norm_source_domain(raw_domain)
        smap = self._build_source_index()
        info = smap.get(dom)
        if not info:
            return 404, "text/html; charset=utf-8", render_layout(
                title=f"Source Not Found | {SITE_NAME}",
                description="Publication source not found on Venture News.",
                canonical_path=f"/source/{raw_domain}",
                body_html='<section class="seo-hero"><h1 class="seo-h1">Publication not found</h1><p class="seo-sub">Browse all curated startup &amp; VC publications in the <a href="/sources">Sources Directory</a>.</p></section>',
                noindex=True,
            )
        label = info["label"]
        arts = info["articles"]
        pcat = info["primary_cat"]
        fav = f"https://www.google.com/s2/favicons?domain={quote(dom)}&sz=64"
        lucide_rss = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 11a9 9 0 0 1 9 9"/><path d="M4 4a16 16 0 0 1 16 16"/><circle cx="5" cy="19" r="1"/></svg>'
        lucide_copy = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></svg>'
        lucide_ext = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 17 17 7"/><path d="M7 7h10v10"/></svg>'
        top_topics = info["topics"].most_common(10)
        topic_chips = "".join(
            f'<a class="seo-chip" href="/topic/{esc(quote(t))}">#{esc(t)} <span class="seo-chip-sub">({c})</span></a>'
            for t, c in top_topics
        )
        rel_sources = [
            (od, oi) for od, oi in smap.items()
            if od != dom and oi["primary_cat"] == pcat and len(oi["articles"]) >= 2
        ]
        rel_sources.sort(key=lambda kv: (len(kv[1]["articles"]), kv[1]["latest_ts"]), reverse=True)
        rel_chips = "".join(
            f'<a class="seo-chip" href="/source/{esc(quote(od))}">{esc(oi["label"])} <span class="seo-chip-sub">({len(oi["articles"])})</span></a>'
            for od, oi in rel_sources[:12]
        )
        rss_url = f"{SITE_URL}/rss/source/{quote(dom)}"
        md_brief = "\n".join(
            [f"## {label} ({dom}) — Curated on {SITE_NAME}", ""]
            + [f"- [{a.get('title', '')}]({a.get('url', '')})" for a in arts[:8]]
            + [f"\nArchive: {SITE_URL}/source/{dom} | RSS: {rss_url}"]
        )
        faq_html, faq_ld = render_faq_card_and_ld([
            (f"What stories from {label} ({dom}) does Venture News cover?", f"Venture News has curated {len(arts)} {pcat} stories from {label} ({dom}), including: " + "; ".join(str(a.get("title") or "") for a in arts[:3]) + "."),
            (f"How do I subscribe to {label} via RSS on Venture News?", f"Add {rss_url} to Feedly, Inoreader, or NetNewsWire for curated startup coverage from {label}, or browse all sources at {SITE_URL}/sources."),
        ])
        col_ld = {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": f"{label} ({dom}) — Curated Startup Archive on {SITE_NAME}",
            "url": f"{SITE_URL}/source/{dom}",
            "dateModified": info["latest_date"] or datetime.date.today().isoformat(),
            "mainEntity": {
                "@type": "ItemList",
                "numberOfItems": len(arts),
                "itemListElement": [
                    {"@type": "ListItem", "position": i, "name": a.get("title") or "", "url": a.get("url") or f"{SITE_URL}/source/{dom}"}
                    for i, a in enumerate(arts[:15], 1)
                ],
            },
        }
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><a href="/sources">Sources</a><span>/</span><span>{esc(dom)}</span></nav>
<section class="seo-hero">
  <div style="display:flex;align-items:center;gap:12px;margin-bottom:8px">
    <img src="{esc(fav)}" alt="" width="32" height="32" style="border-radius:7px;border:1px solid var(--seo-border)">
    <div>
      <h1 class="seo-h1" style="margin:0">{esc(label)}</h1>
      <div style="font-size:13px;color:var(--seo-muted)">{esc(dom)} · Primary mix: {esc(pcat.title())}</div>
    </div>
  </div>
  <p class="seo-sub">Every curated startup funding story, founder essay, and technical post from {esc(label)} ({esc(dom)}) archived on Venture News.</p>
  <div class="seo-stats">
    <div class="seo-stat"><div class="seo-stat-k">Curated Stories</div><div class="seo-stat-v">{len(arts)}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Latest Curated</div><div class="seo-stat-v" style="font-size:15px">{esc(info["latest_date"] or "—")}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Primary Mix</div><div class="seo-stat-v" style="font-size:15px">{esc(pcat.title())}</div></div>
  </div>
  <div class="seo-share-bar">
    <button type="button" class="seo-cta-btn" data-copy-text="{esc(rss_url)}">{lucide_copy}<span>Copy Source RSS</span></button>
    <a class="seo-share-btn" href="/rss/source/{esc(quote(dom))}">{lucide_rss}<span>RSS XML</span></a>
    <a class="seo-share-btn" href="{esc(with_ref('https://' + dom))}" target="_blank" rel="nofollow ugc noopener"><span>Visit {esc(dom)}</span>{lucide_ext}</a>
    <button type="button" class="seo-share-btn" data-copy-text="{esc(md_brief)}">{lucide_copy}<span>Copy Markdown</span></button>
  </div>
</section>
{f'<div class="seo-card" style="margin-bottom:18px"><h2>Topics Covered by {esc(label)}</h2><div class="seo-chip-list">{topic_chips}</div></div>' if topic_chips else ''}
<div class="seo-card" style="margin-bottom:18px">
  <h2>Curated Archive ({len(arts)} Stories)</h2>
  <div class="seo-list">{"".join(self._vn_article_row(a) for a in arts[:80])}</div>
</div>
{f'<div class="seo-card" style="margin-bottom:18px"><h2>Related {esc(pcat.title())} Publications</h2><div class="seo-chip-list">{rel_chips}</div></div>' if rel_chips else ''}
{self._follow_strip_html()}
{faq_html}"""
        return 200, "text/html; charset=utf-8", render_layout(
            title=f"{label} ({dom}) — {len(arts)} Curated Startup & VC Stories | {SITE_NAME}",
            description=f"Browse {len(arts)} curated {pcat} stories and founder reads from {label} ({dom}) on Venture News, with a dedicated RSS feed.",
            canonical_path=f"/source/{dom}",
            body_html=body,
            json_ld=[col_ld] + ([faq_ld] if faq_ld else []),
            active_nav="sources",
            noindex=(len(arts) < 2),
        )

    def render_topic_rss(self, slug: str) -> tuple[int, str, str]:
        tmap = self._build_topic_index()
        info = tmap.get(slug)
        if not info:
            return 404, "text/plain; charset=utf-8", "Unknown topic RSS feed"
        items_xml = []
        for a in info["articles"][:50]:
            title = a.get("title") or "Untitled"
            link = a.get("url") or f"{SITE_URL}/"
            comments = f"{SITE_URL}/item?id={a['id']}" if a.get("id") else SITE_URL
            ts = int(a.get("time") or time.time())
            pub_date = email.utils.formatdate(ts, usegmt=True)
            src = a.get("source") or domain_of(link)
            desc = f"{src} — {info['label']} coverage on Venture News." if src else f"{info['label']} coverage on Venture News."
            items_xml.append("\n".join([
                "    <item>",
                f"      <title>{esc(title)}</title>",
                f"      <link>{esc(link)}</link>",
                f'      <guid isPermaLink="false">{esc(link)}</guid>',
                f"      <pubDate>{esc(pub_date)}</pubDate>",
                f"      <comments>{esc(comments)}</comments>",
                f"      <description>{esc(desc)}</description>",
                "    </item>",
            ]))
        xml = "\n".join([
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
            "  <channel>",
            f"    <title>{esc(info['label'])} Startup &amp; VC News | {SITE_NAME}</title>",
            f"    <link>{SITE_URL}/topic/{esc(quote(slug))}</link>",
            f'    <atom:link href="{SITE_URL}/rss/topic/{esc(quote(slug))}" rel="self" type="application/rss+xml" />',
            f"    <description>Curated {esc(info['label'])} funding rounds, founder essays, and podcasts on {SITE_NAME}.</description>",
            *items_xml,
            "  </channel>",
            "</rss>",
        ])
        return 200, "application/rss+xml; charset=utf-8", xml

    def _collect_podcasts(self) -> list[dict[str, Any]]:
        articles = fetch_arc_articles()
        out: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        for a in articles:
            cat = str(a.get("category") or "").strip().lower()
            tags = [str(t).strip().lower() for t in (a.get("tags") or [])]
            url = str(a.get("url") or "").strip()
            ul = url.lower()
            is_pod = (
                cat == "podcast"
                or "podcast" in tags
                or "podcasts.apple.com" in ul
                or "open.spotify.com/episode/" in ul
                or "open.spotify.com/show/" in ul
            )
            if not is_pod:
                continue
            key = url or str(a.get("id") or a.get("title") or "")
            if key in seen_urls:
                continue
            seen_urls.add(key)
            title = str(a.get("title") or "Untitled Episode").strip()
            src = str(a.get("source") or "").strip()
            # Clean show name extraction
            show = ""
            if title.upper().startswith("AI:AM"):
                show = "AI:AM"
            elif ":" in title:
                prefix = title.split(":", 1)[0].strip()
                if 3 <= len(prefix) <= 32 and len(prefix.split()) <= 5 and not prefix.lower().startswith(("a ", "the ", "how ", "why ", "what ", "ep ")):
                    show = prefix
            if not show and src:
                cleaned_src = re.sub(r"\s*\((?:Apple Podcasts|Spotify|YouTube|Podcast)\)\s*$", "", src, flags=re.I).strip()
                if cleaned_src and cleaned_src.lower() not in ("youtube", "youtube.com", "apple podcasts", "spotify"):
                    show = cleaned_src
            if not show:
                show = domain_of(url) or "Podcast"
            ts = int(a.get("time") or 0)
            date_str = datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).strftime("%b %d, %Y").replace(" 0", " ") if ts else ""
            out.append({
                "id": a.get("id"),
                "title": title,
                "url": url,
                "show": show,
                "show_slug": slugify(show) if "slugify" in globals() else re.sub(r"[^a-z0-9]+", "-", show.lower()).strip("-"),
                "source": src or domain_of(url),
                "tags": [t for t in tags if t not in ("podcast", "macro", "opinion", "technical", "company", "funding") and not t.startswith("geo:")][:3],
                "time": ts,
                "date_str": date_str,
                "spotify_url": url if "open.spotify.com/episode/" in ul else "",
                "spotify_match": "episode" if "open.spotify.com/episode/" in ul else "none",
                "apple_url": url if "podcasts.apple.com/" in ul else "",
            })
        out.sort(key=lambda x: x["time"], reverse=True)
        try:
            import podcast_resolver as _pr
            with self.connect() as conn:
                resolved = _pr.resolve_batch_cached(
                    conn,
                    [{"url": p["url"], "title": p["title"], "source": p["show"]} for p in out[:80]],
                    max_live_resolves=4,
                )
            for p in out[:80]:
                r = resolved.get(p["url"])
                if r:
                    if r.get("spotifyUrl"):
                        p["spotify_url"] = r["spotifyUrl"]
                        p["spotify_match"] = r.get("spotifyMatch") or "episode"
                    if r.get("appleUrl"):
                        p["apple_url"] = r["appleUrl"]
        except Exception:
            pass
        return out

    def render_podcasts_page(self) -> str:
        pods = self._collect_podcasts()
        show_counts: Counter = Counter(p["show"] for p in pods)
        top_shows = show_counts.most_common(24)
        now_ts = time.time()
        fresh_7d = sum(1 for p in pods if p["time"] >= now_ts - 7 * 86400)
        is_vn = "venture" in SITE_URL.lower()
        site_noun = "Venture Capital, Startup & Founder" if is_vn else "Trading, Macro & Markets"
        utm_src = "venturenews.fyi" if is_vn else "tradernews.fyi"
        sub_copy = (
            f"Daily curated founder interviews, VC deep dives, and startup operator podcasts — every episode paired with one-tap Spotify and Apple Podcasts links plus a dedicated RSS feed."
            if is_vn else
            f"Daily curated macroeconomics, markets, quant finance, and investing podcasts — every episode paired with one-tap Spotify and Apple Podcasts links plus a dedicated RSS feed."
        )
        show_chips = [
            f'<button type="button" class="seo-chip is-pod-filter is-active" data-show="all" style="cursor:pointer;background:var(--seo-accent);color:#fff;border-color:var(--seo-accent)"><strong>All Shows</strong> ({len(pods)})</button>'
        ]
        for sname, scnt in top_shows:
            sslug = re.sub(r"[^a-z0-9]+", "-", sname.lower()).strip("-")
            show_chips.append(
                f'<button type="button" class="seo-chip is-pod-filter" data-show="{esc(sslug)}" style="cursor:pointer">'
                f'<strong>{esc(sname)}</strong> <span style="opacity:.7;font-size:12px">({scnt})</span></button>'
            )
        ep_cards = []
        md_lines = [f"# {SITE_NAME} — Curated {site_noun} Podcasts", f"Live hub: {SITE_URL}/podcasts | RSS: {SITE_URL}/rss/podcasts", ""]
        for p in pods[:80]:
            out_url = p["url"]
            if out_url and out_url.startswith("http") and "utm_source=" not in out_url:
                sep = "&" if "?" in out_url else "?"
                out_url = f"{out_url}{sep}utm_source={utm_src}&utm_medium=podcasts"
            tag_html = "".join(
                f'<a class="seo-chip" style="padding:2px 7px;font-size:11.5px" href="/topic/{esc(quote(t))}">#{esc(t)}</a>'
                for t in p["tags"]
            )
            disc_html = f'<a class="seo-share-btn" style="padding:4px 9px;font-size:12px" href="/item?id={esc(str(p["id"]))}">Discuss</a>' if p.get("id") else ""
            ext_ico = '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="margin-left:3px;vertical-align:-1px"><path d="M7 7h10v10"/><path d="M7 17 17 7"/></svg>'
            sp_btn = (
                f'<a class="seo-share-btn" style="padding:4px 10px;font-size:12px;background:#edfbf2;border-color:#c6f0d6;color:#15803d;display:inline-flex;align-items:center" href="{esc(p["spotify_url"])}" target="_blank" rel="noopener">Spotify{ext_ico}</a>'
                if p.get("spotify_url") else ""
            )
            ap_btn = (
                f'<a class="seo-share-btn" style="padding:4px 10px;font-size:12px;background:#f5f0ff;border-color:#e2d4ff;color:#6d28d9;display:inline-flex;align-items:center" href="{esc(p["apple_url"])}" target="_blank" rel="noopener">Apple Podcasts{ext_ico}</a>'
                if p.get("apple_url") else ""
            )
            ep_cards.append(
                f'<article class="seo-card pod-hub-item" data-show="{esc(p["show_slug"])}" data-q="{esc((p["show"] + " " + p["title"] + " " + " ".join(p["tags"])).lower())}" style="margin-bottom:12px;padding:14px 16px">'
                f'<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:6px">'
                f'<span style="display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:700;color:var(--seo-accent)">{esc(p["show"])}</span>'
                f'<span style="font-size:12px;color:var(--seo-muted)">{esc(p["date_str"] or "Recent")}</span>'
                f'</div>'
                f'<h3 style="margin:0 0 10px;font-size:16px;line-height:1.35"><a href="{esc(out_url or (SITE_URL + "/"))}" target="_blank" rel="noopener" style="color:var(--seo-ink);text-decoration:none">{esc(p["title"])}</a></h3>'
                f'<div style="display:flex;align-items:center;flex-wrap:wrap;gap:6px">'
                f'{sp_btn}{ap_btn}'
                f'{disc_html}{tag_html}'
                f'</div></article>'
            )
            if len(md_lines) < 13:
                bits = [x for x in ([f"[Spotify]({p['spotify_url']})" if p.get("spotify_url") else "", f"[Apple]({p['apple_url']})" if p.get("apple_url") else ""]) if x]
                suffix = (" — " + " · ".join(bits)) if bits else ""
                md_lines.append(f"- **{p['show']}**: [{p['title']}]({p['url']}){suffix}")
        md_blob = "\n".join(md_lines)
        tweet_text = f"Curated {site_noun} Podcasts ({len(pods)} episodes across {len(show_counts)} shows) with 1-tap Spotify & Apple links on {SITE_NAME}"
        x_href = f"https://x.com/intent/tweet?text={quote(tweet_text)}&url={quote(SITE_URL + '/podcasts')}"
        item_list_ld = {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": f"Best {site_noun} Podcasts | {SITE_NAME}",
            "url": f"{SITE_URL}/podcasts",
            "description": sub_copy,
            "mainEntity": {
                "@type": "ItemList",
                "numberOfItems": len(pods[:30]),
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": idx + 1,
                        "item": {
                            "@type": "PodcastEpisode",
                            "name": p["title"],
                            "url": p["url"] or f"{SITE_URL}/podcasts",
                            "partOfSeries": {"@type": "PodcastSeries", "name": p["show"]},
                        },
                    }
                    for idx, p in enumerate(pods[:30])
                ],
            },
        }
        faq_ld = {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": f"What are the best {site_noun.lower()} podcasts tracked on {SITE_NAME}?",
                    "acceptedAnswer": {
                        "@type": "Answer",
                        "text": f"{SITE_NAME} currently tracks {len(pods)} curated episodes across {len(show_counts)} shows including " + (", ".join(s for s, _ in top_shows[:6]) or "leading industry podcasts") + ".",
                    },
                },
                {
                    "@type": "Question",
                    "name": "Can I open episodes directly on Spotify or Apple Podcasts?",
                    "acceptedAnswer": {
                        "@type": "Answer",
                        "text": "Yes. Every podcast card on the live feed and on /podcasts includes one-tap Spotify and Apple Podcasts links alongside the original episode URL and discussion thread.",
                    },
                },
                {
                    "@type": "Question",
                    "name": f"Is there an RSS feed just for {SITE_NAME} podcasts?",
                    "acceptedAnswer": {
                        "@type": "Answer",
                        "text": f"Yes — subscribe directly to {SITE_URL}/rss/podcasts in Feedly, Inoreader, NetNewsWire, or any RSS client.",
                    },
                },
            ],
        }
        filter_script = """<script>
(function(){
  var chips=document.querySelectorAll(".is-pod-filter");
  var items=document.querySelectorAll(".pod-hub-item");
  var inp=document.getElementById("pod-hub-search");
  var curShow="all";
  function apply(){
    var q=(inp&&inp.value||"").trim().toLowerCase();
    items.forEach(function(el){
      var okShow=(curShow==="all")||(el.getAttribute("data-show")===curShow);
      var okQ=(!q)||(el.getAttribute("data-q")||"").indexOf(q)!==-1;
      el.style.display=(okShow&&okQ)?"":"none";
    });
  }
  chips.forEach(function(c){
    c.addEventListener("click",function(){
      curShow=c.getAttribute("data-show")||"all";
      chips.forEach(function(x){
        var on=(x===c);
        x.classList.toggle("is-active",on);
        x.style.background=on?"var(--seo-accent)":"";
        x.style.color=on?"#fff":"";
        x.style.borderColor=on?"var(--seo-accent)":"";
      });
      apply();
    });
  });
  if(inp) inp.addEventListener("input",apply);
  var copyBtn=document.getElementById("pod-copy-md");
  if(copyBtn){
    copyBtn.addEventListener("click",function(){
      var txt=copyBtn.getAttribute("data-md")||"";
      if(navigator.clipboard&&txt){navigator.clipboard.writeText(txt).then(function(){copyBtn.textContent="Copied Markdown ✓";setTimeout(function(){copyBtn.textContent="Copy Roundup (Markdown)";},1800);});}
    });
  }
})();
</script>"""
        body = f"""
<nav class="seo-crumb"><a href="/">{esc(SITE_NAME)}</a><span>/</span><span>Podcasts</span></nav>
<section class="seo-hero">
  <h1 class="seo-h1">Curated {esc(site_noun)} Podcasts</h1>
  <p class="seo-sub">{esc(sub_copy)}</p>
  <div class="seo-stats">
    <div class="seo-stat"><div class="seo-stat-k">Curated Episodes</div><div class="seo-stat-v">{len(pods)}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Tracked Shows</div><div class="seo-stat-v">{len(show_counts)}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Added (7D)</div><div class="seo-stat-v">{fresh_7d}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Podcasts RSS</div><div class="seo-stat-v"><a href="/rss/podcasts" style="color:inherit;text-decoration:none">/rss/podcasts</a></div></div>
  </div>
  <div class="seo-share-bar">
    <a class="seo-share-btn" href="/?tab=podcast">Live Podcasts Tab →</a>
    <a class="seo-share-btn" href="/rss/podcasts">Podcasts RSS Feed</a>
    <a class="seo-share-btn" href="{esc(x_href)}" target="_blank" rel="noopener">Share on X ↗</a>
    <button type="button" id="pod-copy-md" class="seo-share-btn" data-md="{esc(md_blob)}">Copy Roundup (Markdown)</button>
  </div>
</section>
<div class="seo-card" style="margin-bottom:18px">
  <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:10px">
    <h2 style="margin:0">Filter by Show ({len(top_shows)})</h2>
    <input id="pod-hub-search" type="search" placeholder="Filter episodes, guests, or shows…" aria-label="Filter podcast episodes" style="padding:7px 11px;border:1px solid var(--seo-border);border-radius:8px;font:inherit;font-size:13px;min-width:0;width:100%;max-width:260px;background:var(--seo-bg);color:var(--seo-ink)">
  </div>
  <div class="seo-chip-list">{"".join(show_chips)}</div>
</div>
<section aria-label="Curated podcast episodes">
  {"".join(ep_cards) or '<div class="seo-card"><p>Fresh podcast episodes are curated daily — check back shortly.</p></div>'}
</section>
{filter_script}"""
        return render_layout(
            title=f"Best {site_noun} Podcasts ({len(pods)} Curated Episodes) | {SITE_NAME}",
            description=sub_copy,
            canonical_path="/podcasts",
            body_html=body,
            json_ld=[item_list_ld, faq_ld],
            active_nav="podcasts",
            og_image=f"{SITE_URL}/og/podcasts.png",
        )


    def render_topics_page(self) -> str:
        ranked = self._top_topics(min_count=2, limit=120)
        chips = "".join(
            f'<a class="seo-chip" href="/topic/{esc(quote(slug))}"><strong>{esc(info["label"])}</strong> '
            f'<span class="seo-chip-sub">({len(info["articles"])})</span></a>'
            for slug, info in ranked
        )
        rows = "".join(
            f'<tr><td><a href="/topic/{esc(quote(slug))}"><strong>{esc(info["label"])}</strong></a></td>'
            f'<td class="seo-num">{len(info["articles"])}</td>'
            f'<td>{esc(info["latest_date"] or "—")}</td>'
            f'<td><a href="/rss/topic/{esc(quote(slug))}">RSS ↗</a></td></tr>'
            for slug, info in ranked[:40]
        )
        ld = {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": f"Startup & VC Topics Directory | {SITE_NAME}",
            "url": f"{SITE_URL}/topics",
            "description": f"Browse {len(ranked)} curated startup funding, VC, and tech topics with dedicated RSS feeds on {SITE_NAME}.",
        }
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><span>Topics</span></nav>
<section class="seo-hero">
  <h1 class="seo-h1">Startup &amp; Venture Topics Directory</h1>
  <p class="seo-sub">Explore {len(ranked)} curated themes across newly funded startups, founder essays, technical deep dives, and VC podcasts—each with its own archive and RSS feed.</p>
  <div class="seo-stats">
    <div class="seo-stat"><div class="seo-stat-k">Active Topics</div><div class="seo-stat-v">{len(ranked)}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Top Theme</div><div class="seo-stat-v" style="font-size:15px">{esc(ranked[0][1]["label"]) if ranked else "—"}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Per-Topic RSS</div><div class="seo-stat-v">100%</div></div>
  </div>
</section>
<div class="seo-card" style="margin-bottom:18px">
  <h2>All Topics ({len(ranked)})</h2>
  <div class="seo-chip-list">{chips}</div>
</div>
<div class="seo-card">
  <h2>Most Active Startup Beats</h2>
  <div class="seo-table-wrap"><table class="seo-table"><thead><tr><th>Topic</th><th class="seo-num">Stories</th><th>Latest</th><th>Feed</th></tr></thead><tbody>{rows}</tbody></table></div>
</div>"""
        return render_layout(
            title=f"Startup & VC Topics Directory ({len(ranked)} Themes) | {SITE_NAME}",
            description=f"Explore {len(ranked)} startup and venture capital topics on Venture News including AI agents, fintech, bio-health, robotics, defense-space, and enterprise SaaS.",
            canonical_path="/topics",
            body_html=body,
            json_ld=[ld],
            active_nav="topics",
        )

    def render_topic_page(self, slug: str) -> tuple[int, str, str]:
        tmap = self._build_topic_index()
        info = tmap.get(slug)
        if not info:
            return 404, "text/html; charset=utf-8", render_layout(
                title=f"Topic Not Found | {SITE_NAME}",
                description="Topic not found on Venture News.",
                canonical_path=f"/topic/{slug}",
                body_html=f'<section class="seo-hero"><h1 class="seo-h1">Topic not found</h1><p class="seo-sub">Browse all active startup themes in the <a href="/topics">Topics Directory</a>.</p></section>',
            )
        label = info["label"]
        arts = info["articles"]
        cats = Counter((a.get("category") or "venture").lower() for a in arts)
        rel = [(rs, c) for rs, c in info["related"].most_common(12) if rs in tmap and len(tmap[rs]["articles"]) >= 2]
        rel_chips = "".join(
            f'<a class="seo-chip" href="/topic/{esc(quote(rs))}">{esc(tmap[rs]["label"])} <span class="seo-chip-sub">({len(tmap[rs]["articles"])})</span></a>'
            for rs, _ in rel
        )
        md_brief = "\n".join(
            [f"## {label} — Venture News", ""]
            + [f"- [{a.get('title', '')}]({a.get('url', '')}) ({a.get('source') or domain_of(a.get('url') or '')})" for a in arts[:8]]
            + [f"\nFull archive: {SITE_URL}/topic/{slug}"]
        )
        faq_html, faq_ld = render_faq_card_and_ld([
            (f"What are the latest {label} startup deals and reads?", f"Venture News tracks {len(arts)} curated {label} funding rounds and essays, including: " + "; ".join(str(a.get("title") or "") for a in arts[:3]) + "."),
            (f"How can I subscribe to {label} startup updates?", f"Follow the dedicated {label} RSS feed at {SITE_URL}/rss/topic/{slug} or browse live at {SITE_URL}/?q={slug}."),
        ])
        col_ld = {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": f"{label} — Startup Funding & Venture News",
            "url": f"{SITE_URL}/topic/{slug}",
            "dateModified": info["latest_date"] or datetime.date.today().isoformat(),
            "mainEntity": {
                "@type": "ItemList",
                "numberOfItems": len(arts),
                "itemListElement": [
                    {"@type": "ListItem", "position": i, "name": a.get("title") or "", "url": a.get("url") or f"{SITE_URL}/topic/{slug}"}
                    for i, a in enumerate(arts[:15], 1)
                ],
            },
        }
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><a href="/topics">Topics</a><span>/</span><span>{esc(label)}</span></nav>
<section class="seo-hero">
  <h1 class="seo-h1">{esc(label)} — Startup Funding &amp; Essays</h1>
  <p class="seo-sub">Verified {esc(label)} startup funding rounds, founder essays, technical deep dives, and VC podcasts tracked on Venture News.</p>
  <div class="seo-stats">
    <div class="seo-stat"><div class="seo-stat-k">Curated Stories</div><div class="seo-stat-v">{len(arts)}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Latest Update</div><div class="seo-stat-v" style="font-size:15px">{esc(info["latest_date"] or "—")}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Primary Mix</div><div class="seo-stat-v" style="font-size:15px">{esc(cats.most_common(1)[0][0].title()) if cats else "Funding"}</div></div>
  </div>
  <div class="seo-share-bar">
    <a class="seo-share-btn" href="/rss/topic/{esc(quote(slug))}">Topic RSS Feed</a>
    <a class="seo-share-btn" href="/?q={esc(quote(slug))}">Filter on Live Feed →</a>
    <button type="button" class="seo-share-btn" data-copy-text="{esc(md_brief)}">Copy Markdown Brief</button>
  </div>
</section>
<div class="seo-grid">
  <div>
    <div class="seo-card"><h2>Curated {esc(label)} Coverage ({len(arts)})</h2><div class="seo-list">{"".join(self._vn_article_row(a) for a in arts[:60])}</div></div>
    {faq_html}
  </div>
  <aside>
    {f'<div class="seo-card"><h2>Related Topics</h2><div class="seo-chip-list">{rel_chips}</div></div>' if rel_chips else ''}
    <div class="seo-card"><h2>Explore More</h2><div class="seo-chip-list"><a class="seo-chip" href="/topics">All Topics</a><a class="seo-chip" href="/today">Today</a><a class="seo-chip" href="/sectors">Sectors</a><a class="seo-chip" href="/cities">Top Cities</a></div></div>
  </aside>
</div>"""
        return 200, "text/html; charset=utf-8", render_layout(
            title=f"{label} Startup Funding, News & Essays ({len(arts)} Stories) | {SITE_NAME}",
            description=f"Track {len(arts)} curated {label} startup funding rounds, founder essays, and VC podcasts on Venture News with a dedicated RSS feed.",
            canonical_path=f"/topic/{slug}",
            body_html=body,
            json_ld=[col_ld] + ([faq_ld] if faq_ld else []),
            active_nav="topics",
        )

    @staticmethod
    def _short_date_md(iso_d: str) -> str:
        s = str(iso_d or "")[:10]
        try:
            return datetime.date.fromisoformat(s).strftime("%b %d").replace(" 0", " ")
        except Exception:
            return s

    @staticmethod
    def _short_sector_label(sec: str) -> str:
        s = (sec or "AI & Software").strip()
        short_map = {
            "Robotics & Physical AI": "Robotics",
            "Bio & Health": "Bio",
            "Climate & Industry": "Climate",
            "Defense & Space": "Defense",
            "Developer & Infra": "DevTools",
            "Commerce & Logistics": "Commerce",
        }
        return short_map.get(s, s)

    @staticmethod
    def _stage_bucket_label(stage: str, stage_group: str = "") -> str:
        raw = f"{stage or ''} {stage_group or ''}".lower()
        if "pre-seed" in raw or "seed" in raw or "angel" in raw or "grant" in raw:
            return "Seed"
        if "series a" in raw:
            return "Series A"
        if "series b" in raw:
            return "Series B"
        return "Series C+"

    @staticmethod
    def _fmt_rel_age(ts: int) -> str:
        if not ts:
            return ""
        diff = max(0, int(time.time()) - int(ts))
        if diff < 3600:
            return f"{max(1, diff // 60)}m"
        if diff < 86400:
            return f"{diff // 3600}h"
        return f"{diff // 86400}d"

    def _native_radar_card_html(self, r: dict[str, Any]) -> str:
        name = str(r.get("name") or "").strip()
        slug = str(r.get("company_slug") or slugify(name))
        amt_usd = float(r.get("amount_usd") or 0)
        amt_disp = r.get("amount_display") or (fmt_usd_clean(amt_usd) if amt_usd > 0 else "Undisclosed")
        bucket = self._stage_bucket_label(r.get("stage") or "", r.get("stage_group") or "")
        scls = _vn_stage_cls(bucket)
        sec = str(r.get("sector") or "AI & Software").strip()
        sec_short = self._short_sector_label(sec)
        sbg, sfg, sbd = _vn_sector_style(sec)
        leads = [x for x in (r.get("lead_investors") or r.get("investors") or []) if x]
        lead_str = leads[0] if leads else ""
        desc = str(r.get("short_description") or "").strip()
        website = str(r.get("website") or "").strip()
        dom = self._norm_source_domain(website) or domain_of(website)
        city = str(r.get("city") or "").strip()
        country = str(r.get("country") or "").strip()
        loc = f"{city}, {country}" if (city and country and country.lower() not in city.lower()) else (city or country)
        short_dt = self._short_date_md(r.get("announced_date") or "")
        initial = esc(name[:1].upper() or "S")
        fav_html = (
            f'<img class="vn-radar-logo" src="https://www.google.com/s2/favicons?domain={esc(quote(dom))}&sz=64" alt="" loading="lazy" '
            f'onerror="this.outerHTML=\'<span class=&quot;vn-radar-mono&quot;>{initial}</span>\'">'
            if dom else f'<span class="vn-radar-mono">{initial}</span>'
        )
        ext_svg = '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 7h10v10"/><path d="M7 17 17 7"/></svg>'
        lead_html = (
            f'<a class="vn-radar-inv" href="/investor/{esc(slugify(lead_str))}" title="{esc(lead_str)}">{esc(lead_str)}</a>'
            if lead_str else ""
        )
        dom_html = (
            f'<a class="vn-domain-pill" href="{esc(with_ref(website))}" target="_blank" rel="nofollow ugc noopener"><span>{esc(dom)}</span>{ext_svg}</a>'
            if (website and dom) else ""
        )
        search_blob = f"{name} {sec} {bucket} {' '.join(leads)} {desc} {loc}".lower()
        date_html = f'<div class="vn-sub-date">{esc(short_dt)}</div>' if short_dt else ""
        desc_html = f'<p class="vn-radar-desc">{esc(desc)}</p>' if desc else ""
        city_html = f'<span class="vn-radar-city">{esc(loc)}</span>' if loc else ""
        return (
            f'<article class="vn-radar-card" data-stage="{esc(bucket)}" data-sector="{esc(sec)}" '
            f'data-amt="{amt_usd:.0f}" data-date="{esc(str(r.get("announced_date") or ""))}" data-q="{esc(search_blob)}">'
            f'<div class="vn-radar-top">'
            f'<div class="vn-radar-id">{fav_html}<div style="min-width:0;flex:1">'
            f'<a class="vn-radar-name" href="/startup/{esc(slug)}">{esc(name)}</a>'
            f'<div class="vn-radar-meta">'
            f'<a class="vn-sec-pill" href="/sector/{esc(slugify(sec))}" style="background:{sbg};color:{sfg};border:1px solid {sbd}">{esc(sec_short)}</a>'
            f'{lead_html}'
            f'</div></div></div>'
            f'<div class="vn-radar-right">'
            f'<div class="vn-amt {scls}">{esc(amt_disp)}</div>'
            f'{date_html}'
            f'</div></div>'
            f'{desc_html}'
            f'<div class="vn-radar-foot">{dom_html}{city_html}</div>'
            f'</article>'
        )

    def _native_feed_row_html(self, a: dict[str, Any]) -> str:
        url = str(a.get("url") or "/")
        title = str(a.get("title") or "").strip()
        cat_raw = (a.get("category") or "opinion").strip().lower()
        cat_cls = cat_raw if cat_raw in ("technical", "opinion", "podcast", "funding") else "opinion"
        cat_lbl = cat_cls.upper()
        dom = self._norm_source_domain(url) or domain_of(url)
        age = self._fmt_rel_age(int(a.get("time") or 0))
        cmt_svg = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/></svg>'
        fav_img = f'<img src="https://www.google.com/s2/favicons?domain={esc(quote(dom))}&sz=32" alt="" loading="lazy" onerror="this.style.display=\'none\'">' if dom else ""
        dom_html = (
            f'<a class="vn-feed-dom" href="/source/{esc(quote(dom))}">{fav_img}<span>{esc(dom)}</span></a>'
            if dom else ""
        )
        cmt_cnt = int(a.get("comments") or a.get("descendants") or 0)
        disc_html = (
            f'<a class="vn-feed-cmt" href="/item?id={a["id"]}" aria-label="Comments">{cmt_svg}'
            + (f'<span>{cmt_cnt}</span>' if cmt_cnt > 0 else '')
            + '</a>'
            if a.get("id") else ""
        )
        age_html = f'<span class="vn-feed-age">{esc(age)}</span>' if age else ""
        return (
            f'<div class="vn-feed-row">'
            f'<div class="vn-feed-main">'
            f'<a class="vn-feed-title" href="{esc(with_ref(url))}" target="_blank" rel="nofollow ugc noopener">{esc(title)}</a>'
            f'<div class="vn-feed-meta">{dom_html}{disc_html}</div>'
            f'</div>'
            f'<div class="vn-feed-right">'
            f'<span class="vn-cat-badge is-{cat_cls}">{esc(cat_lbl)}</span>'
            f'{age_html}'
            f'</div>'
            f'</div>'
        )

    def _render_native_daily_briefing(
        self,
        *,
        heading: str,
        crumb_html: str,
        rounds: list[dict[str, Any]],
        editorial: list[dict[str, Any]],
        win_lbl: str,
        prev_href: Optional[str],
        prev_label: Optional[str],
        next_href: Optional[str],
        next_label: Optional[str],
        is_today: bool,
        page_title: str,
        page_desc: str,
        canonical_path: str,
        json_ld: list[dict[str, Any]],
    ) -> str:
        ranked = sorted(rounds, key=lambda r: float(r.get("amount_usd") or 0), reverse=True)
        total_usd = sum(float(r.get("amount_usd") or 0) for r in ranked)

        sec_counts: Counter[str] = Counter()
        inv_counts: Counter[str] = Counter()
        by_stage: dict[str, list[dict[str, Any]]] = {"Seed": [], "Series A": [], "Series B": [], "Series C+": []}
        by_sector: dict[str, list[dict[str, Any]]] = {}
        for r in ranked[:80]:
            sec = str(r.get("sector") or "AI & Software").strip()
            sec_counts[sec] += 1
            for inv in (r.get("lead_investors") or r.get("investors") or []):
                if inv:
                    inv_counts[inv] += 1
            bkt = self._stage_bucket_label(r.get("stage") or "", r.get("stage_group") or "")
            by_stage[bkt].append(r)
            by_sector.setdefault(sec, []).append(r)

        top_sec = sec_counts.most_common(1)[0][0] if sec_counts else ""
        stage_cols_html = []
        for bkt in ("Seed", "Series A", "Series B", "Series C+"):
            items = by_stage[bkt]
            if not items:
                continue
            scls = _vn_stage_cls(bkt)
            col_usd = sum(float(x.get("amount_usd") or 0) for x in items)
            cards_html = "".join(self._native_radar_card_html(x) for x in items)
            stage_cols_html.append(
                f'<section class="vn-col" data-col-group="stage">'
                f'<div class="vn-col-head">'
                f'<span class="vn-col-title">{_vn_stage_svg(scls)}<span>{esc(bkt)}</span><span class="vn-col-cnt">{len(items)}</span></span>'
                f'<span class="vn-amt {scls}">{esc(fmt_usd_clean(col_usd) if col_usd > 0 else "—")}</span>'
                f'</div>'
                f'{cards_html}'
                f'</section>'
            )

        sector_cols_html = []
        for sec, items in sorted(by_sector.items(), key=lambda kv: (-len(kv[1]), -sum(float(x.get("amount_usd") or 0) for x in kv[1]))):
            sbg, sfg, sbd = _vn_sector_style(sec)
            col_usd = sum(float(x.get("amount_usd") or 0) for x in items)
            cards_html = "".join(self._native_radar_card_html(x) for x in items)
            sector_cols_html.append(
                f'<section class="vn-col" data-col-group="sector">'
                f'<div class="vn-col-head">'
                f'<span class="vn-col-title"><span class="vn-sec-pill" style="background:{sbg};color:{sfg};border:1px solid {sbd}">{esc(self._short_sector_label(sec))}</span><span class="vn-col-cnt">{len(items)}</span></span>'
                f'<span class="vn-amt">{esc(fmt_usd_clean(col_usd) if col_usd > 0 else "—")}</span>'
                f'</div>'
                f'{cards_html}'
                f'</section>'
            )

        all_cards_html = "".join(self._native_radar_card_html(x) for x in ranked[:80])
        ed_rows_html = "".join(self._native_feed_row_html(a) for a in editorial[:14])
        sec_chips = "".join(
            f'<a class="vn-chip" href="/sector/{esc(slugify(s))}"><span>{esc(s)}</span><span class="vn-col-cnt">{c}</span></a>'
            for s, c in sec_counts.most_common(8)
        )
        inv_chips = "".join(
            f'<a class="vn-chip" href="/investor/{esc(slugify(nm))}"><span>{esc(nm)}</span><span class="vn-col-cnt">{c}</span></a>'
            for nm, c in inv_counts.most_common(12)
        )

        lucide_prev = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg>'
        lucide_next = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg>'
        lucide_search = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#8c90a4" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>'

        sub_parts = []
        if ranked:
            sub_parts.append(f"<strong>{esc(fmt_usd_clean(total_usd))}</strong> across <strong>{len(ranked)} verified rounds</strong>")
        if top_sec:
            sub_parts.append(f"{esc(top_sec)} leading")
        if editorial:
            sub_parts.append(f"{len(editorial)} curated stories")
        sub_line = " &middot; ".join(sub_parts) or "Daily startup funding radar and curated founder reads."

        nav_pills = (
            '<div class="vn-today-nav">'
            + (f'<a class="vn-pill-link" href="{esc(prev_href)}">{lucide_prev}<span>{esc(prev_label or "Prev")}</span></a>' if prev_href else "")
            + (f'<a class="vn-pill-link" href="{esc(next_href)}"><span>{esc(next_label or "Next")}</span>{lucide_next}</a>' if next_href else "")
            + f'<a class="vn-pill-link{" is-active" if is_today else ""}" href="/today">Today</a>'
            + '<a class="vn-pill-link" href="/this-week">7-Day</a>'
            + '<a class="vn-pill-link" href="/archive">Archive</a>'
            + '</div>'
        )

        radar_panel = (
            '<section class="vn-panel" id="vn-today-radar">'
            '<div class="vn-toolbar">'
            '<div class="vn-toolbar-row">'
            '<div class="vn-seg" role="tablist" aria-label="Group funding rounds">'
            '<button type="button" class="vn-seg-btn is-active" data-today-view="stages">Stages</button>'
            '<button type="button" class="vn-seg-btn" data-today-view="sectors">Sectors</button>'
            '<button type="button" class="vn-seg-btn" data-today-view="all">All</button>'
            '</div>'
            '<div class="vn-sort-group" aria-label="Sort funding rounds">'
            '<button type="button" class="vn-sort-btn is-active" data-today-sort="largest">Largest</button>'
            '<button type="button" class="vn-sort-btn" data-today-sort="newest">Newest</button>'
            '</div>'
            '</div>'
            '<div class="vn-toolbar-row" style="flex-wrap:nowrap">'
            f'<label class="vn-search" style="max-width:none;flex:1">{lucide_search}<input id="vn-today-search" type="search" placeholder="Filter startups, sectors, or investors..." autocomplete="off"></label>'
            f'<span class="vn-col-cnt" id="vn-today-count" style="white-space:nowrap;flex-shrink:0">{len(ranked)} rounds</span>'
            '</div>'
            '</div>'
            f'<div class="vn-today-deck" id="vn-view-stages">{"".join(stage_cols_html)}</div>'
            f'<div class="vn-today-deck" id="vn-view-sectors" style="display:none">{"".join(sector_cols_html)}</div>'
            f'<div class="vn-today-all" id="vn-view-all" style="display:none">{all_cards_html}</div>'
            '</section>'
        ) if ranked else '<section class="vn-panel" style="padding:20px;color:#65687a;font-size:13.5px">No verified funding rounds logged for this date.</section>'

        right_col_parts = []
        if ed_rows_html:
            right_col_parts.append(
                f'<section class="vn-feed-panel">'
                f'<div class="vn-feed-panel-head"><h2>Founder Essays, Deep Dives &amp; Podcasts</h2><span>{len(editorial)}</span></div>'
                f'{ed_rows_html}'
                f'</section>'
            )
        if sec_chips:
            right_col_parts.append(f'<section class="vn-side-card"><h3>Top Sectors ({esc(win_lbl)})</h3><div class="vn-chip-wrap">{sec_chips}</div></section>')
        if inv_chips:
            right_col_parts.append(f'<section class="vn-side-card"><h3>Active Investors ({esc(win_lbl)})</h3><div class="vn-chip-wrap">{inv_chips}</div></section>')

        right_html = f'<aside>{"".join(right_col_parts)}</aside>' if right_col_parts else ""
        split_cls = "vn-today-split" if right_html else "vn-today-split is-single"

        today_js = """
<script>(function(){
  var root = document.getElementById('vn-today-radar');
  if (!root) return;
  var view = 'stages', sort = 'largest', q = '';
  var views = {
    stages: document.getElementById('vn-view-stages'),
    sectors: document.getElementById('vn-view-sectors'),
    all: document.getElementById('vn-view-all')
  };
  var cntEl = document.getElementById('vn-today-count');
  function apply() {
    Object.keys(views).forEach(function(k){ if (views[k]) views[k].style.display = (k === view ? '' : 'none'); });
    var activeBox = views[view];
    if (!activeBox) return;
    var cards = Array.prototype.slice.call(activeBox.querySelectorAll('.vn-radar-card'));
    var vis = 0;
    cards.forEach(function(c){
      var ok = !q || (c.getAttribute('data-q') || '').indexOf(q) !== -1;
      c.style.display = ok ? '' : 'none';
      if (ok) vis++;
    });
    if (view === 'stages' || view === 'sectors') {
      activeBox.querySelectorAll('.vn-col').forEach(function(col){
        var colCards = Array.prototype.slice.call(col.querySelectorAll('.vn-radar-card'));
        colCards.sort(function(a, b){
          if (sort === 'newest') {
            var d = (b.getAttribute('data-date') || '').localeCompare(a.getAttribute('data-date') || '');
            if (d !== 0) return d;
          }
          return Number(b.getAttribute('data-amt') || 0) - Number(a.getAttribute('data-amt') || 0);
        });
        colCards.forEach(function(c){ col.appendChild(c); });
        var anyVis = colCards.some(function(c){ return c.style.display !== 'none'; });
        col.style.display = anyVis ? '' : 'none';
      });
    } else {
      cards.sort(function(a, b){
        if (sort === 'newest') {
          var d = (b.getAttribute('data-date') || '').localeCompare(a.getAttribute('data-date') || '');
          if (d !== 0) return d;
        }
        return Number(b.getAttribute('data-amt') || 0) - Number(a.getAttribute('data-amt') || 0);
      });
      cards.forEach(function(c){ activeBox.appendChild(c); });
    }
    if (cntEl) cntEl.textContent = vis + (vis === 1 ? ' round' : ' rounds');
  }
  root.querySelectorAll('[data-today-view]').forEach(function(btn){
    btn.addEventListener('click', function(){
      view = btn.getAttribute('data-today-view') || 'stages';
      root.querySelectorAll('[data-today-view]').forEach(function(b){ b.classList.toggle('is-active', b === btn); });
      apply();
    });
  });
  root.querySelectorAll('[data-today-sort]').forEach(function(btn){
    btn.addEventListener('click', function(){
      sort = btn.getAttribute('data-today-sort') || 'largest';
      root.querySelectorAll('[data-today-sort]').forEach(function(b){ b.classList.toggle('is-active', b === btn); });
      apply();
    });
  });
  var inp = document.getElementById('vn-today-search');
  if (inp) inp.addEventListener('input', function(){ q = (inp.value || '').trim().toLowerCase(); apply(); });
})();</script>"""

        body = f"""
<nav class="vn-crumb">{crumb_html}</nav>
<div class="vn-today-head">
  <div>
    <h1 class="vn-today-title">{esc(heading)}</h1>
    <p class="vn-today-sub">{sub_line}</p>
  </div>
  {nav_pills}
</div>
<div class="{split_cls}">
  {radar_panel}
  {right_html}
</div>
{today_js}"""
        return render_vn_native_layout(
            title=page_title,
            description=page_desc,
            canonical_path=canonical_path,
            body_html=body,
            json_ld=json_ld,
            og_image="/og/today.png",
            active_nav="",
            wide=True,
        )

    def render_today_page(self) -> str:
        today_dt = datetime.date.today()
        today_iso = today_dt.isoformat()
        today_label = today_dt.strftime("%b %d, %Y").replace(" 0", " ")
        todays, win_lbl = self._today_rounds()
        total_usd = sum(float(r.get("amount_usd") or 0) for r in todays)
        ranked = sorted(todays, key=lambda r: float(r.get("amount_usd") or 0), reverse=True)
        top5_txt = ", ".join(f"{r['name']} ({r.get('amount_display') or fmt_usd_clean(r.get('amount_usd'))})" for r in ranked[:5])

        arts = fetch_arc_articles()
        cutoff_36h = time.time() - 36 * 3600
        editorial = [
            a for a in arts
            if int(a.get("time") or 0) >= cutoff_36h and (a.get("category") or "").lower() in ("opinion", "technical", "podcast")
        ][:10]

        ed_dates = self._daily_edition_dates()
        prev_ed = next((d for d in ed_dates if d < today_iso), None)
        prev_lbl = self._short_date_md(prev_ed) if prev_ed else None

        news_ld = {
            "@context": "https://schema.org",
            "@type": "NewsArticle",
            "headline": f"Startup Funding Today — {today_label}",
            "datePublished": f"{today_iso}T08:45:00Z",
            "dateModified": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mainEntityOfPage": f"{SITE_URL}/today",
            "image": [f"{SITE_URL}/og/today.png"],
            "publisher": {"@type": "Organization", "name": SITE_NAME, "url": SITE_URL},
        }
        return self._render_native_daily_briefing(
            heading=f"Startup Funding — {today_label}",
            crumb_html='<a href="/">Venture News</a><span>/</span><span>Today</span>',
            rounds=todays,
            editorial=editorial,
            win_lbl=win_lbl,
            prev_href=f"/daily/{prev_ed}" if prev_ed else None,
            prev_label=prev_lbl,
            next_href=None,
            next_label=None,
            is_today=True,
            page_title=f"Startup Funding Today ({today_label} · {fmt_usd_clean(total_usd)} across {len(todays)} Rounds) | {SITE_NAME}",
            page_desc=f"Daily global startup funding briefing for {today_label}: {fmt_usd_clean(total_usd)} across {len(todays)} verified rounds including {top5_txt}.",
            canonical_path="/today",
            json_ld=[news_ld],
        )

    def _daily_index(self, rounds: Optional[list[dict[str, Any]]] = None) -> dict[str, dict[str, Any]]:
        today_iso = datetime.date.today().isoformat()
        all_r = rounds if rounds is not None else self._load_all_rounds()
        by_day: dict[str, dict[str, Any]] = {}
        for r in all_r:
            d = str(r.get("announced_date") or "")[:10]
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", d) or d > today_iso:
                continue
            slot = by_day.setdefault(d, {"rounds": [], "articles": []})
            slot["rounds"].append(r)
        for a in fetch_arc_articles():
            ts = int(a.get("time") or 0)
            if ts <= 0:
                continue
            d = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).date().isoformat()
            if d > today_iso:
                continue
            slot = by_day.setdefault(d, {"rounds": [], "articles": []})
            slot["articles"].append(a)
        for slot in by_day.values():
            slot["rounds"].sort(key=lambda r: float(r.get("amount_usd") or 0), reverse=True)
            slot["articles"].sort(key=lambda a: int(a.get("time") or 0), reverse=True)
        return by_day

    def _daily_edition_dates(self, rounds: Optional[list[dict[str, Any]]] = None) -> list[str]:
        idx = self._daily_index(rounds)
        # Keep dates from 2026-11-01 onward or with >=2 rounds/articles so daily archive stays dense
        return sorted(
            [d for d, s in idx.items() if d >= "2026-11-01" and (len(s["rounds"]) > 0 or len(s["articles"]) > 0)],
            reverse=True,
        )

    def render_archive_page(self) -> str:
        all_r = self._load_all_rounds()
        idx = self._daily_index(all_r)
        dates = self._daily_edition_dates(all_r)
        lucide_cal = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 2v4"/><path d="M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/></svg>'
        lucide_arrow = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>'
        months: dict[str, list[str]] = {}
        for d in dates:
            months.setdefault(d[:7], []).append(d)

        sections = []
        for ym, dlist in months.items():
            ym_lbl = fmt_month(ym)
            cards = []
            for d in dlist:
                slot = idx[d]
                rds = slot["rounds"]
                arts = slot["articles"]
                tot = sum(float(r.get("amount_usd") or 0) for r in rds)
                try:
                    d_lbl = datetime.date.fromisoformat(d).strftime("%a, %b %d, %Y").replace(" 0", " ")
                except Exception:
                    d_lbl = d
                top_names = ", ".join(r["name"] for r in rds[:4])
                preview = top_names or (str(arts[0].get("title") or "") if arts else "")
                badges = []
                if rds:
                    badges.append(f'<span class="seo-pill is-accent">{len(rds)} rounds · {esc(fmt_usd_clean(tot))}</span>')
                if arts:
                    badges.append(f'<span class="seo-pill">{len(arts)} stories</span>')
                cards.append(
                    f'<a class="seo-row-card" href="/daily/{esc(d)}" style="display:flex;justify-content:space-between;align-items:center;gap:12px;text-decoration:none">'
                    f'<div style="min-width:0">'
                    f'<div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;font-weight:700;color:var(--seo-ink)">{lucide_cal}<span>{esc(d_lbl)}</span>{"".join(badges)}</div>'
                    f'<div class="seo-row-desc" style="margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{esc(preview)}</div>'
                    f'</div>'
                    f'<span style="color:var(--seo-accent);flex-shrink:0">{lucide_arrow}</span>'
                    f'</a>'
                )
            sections.append(f'<div class="seo-card" style="margin-bottom:16px"><h2>{esc(ym_lbl)} ({len(dlist)} editions)</h2><div class="seo-list">{"".join(cards)}</div></div>')

        col_ld = {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": f"Daily Startup Funding Archive — {SITE_NAME}",
            "url": f"{SITE_URL}/archive",
            "mainEntity": {
                "@type": "ItemList",
                "numberOfItems": len(dates),
                "itemListElement": [
                    {"@type": "ListItem", "position": i, "name": f"Startup Funding Briefing — {d}", "url": f"{SITE_URL}/daily/{d}"}
                    for i, d in enumerate(dates[:30], 1)
                ],
            },
        }
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><span>Archive</span></nav>
<section class="seo-hero">
  <h1 class="seo-h1">Daily Startup Funding Archive</h1>
  <p class="seo-sub">Browse permanent date-stamped Venture News editions — every verified global funding round, capital total, active investor, and curated essay from each day.</p>
  <div class="seo-stats">
    <div class="seo-stat"><div class="seo-stat-k">Daily Editions</div><div class="seo-stat-v">{len(dates)}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Verified Rounds</div><div class="seo-stat-v">{sum(len(idx[d]["rounds"]) for d in dates)}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Latest Edition</div><div class="seo-stat-v" style="font-size:16px">{esc(dates[0] if dates else '—')}</div></div>
  </div>
  <div class="seo-share-bar">
    <a class="seo-share-btn" href="/today">Open Live Today Briefing</a>
    <a class="seo-share-btn" href="/this-week">7-Day Report</a>
    <a class="seo-share-btn" href="/portfolios">VC Portfolios</a>
  </div>
</section>
{"".join(sections) or '<div class="seo-card"><p>No archived editions yet.</p></div>'}"""
        return render_layout(
            title=f"Daily Startup Funding Archive ({len(dates)} Editions) | {SITE_NAME}",
            description=f"Browse {len(dates)} permanent daily startup funding editions on Venture News with verified deals, capital totals, and curated founder reads.",
            canonical_path="/archive",
            body_html=body,
            json_ld=[col_ld],
            active_nav="today",
            og_image="/og/today.png",
        )

    def render_daily_edition_page(self, iso_date: str) -> tuple[int, str, str]:
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", iso_date or ""):
            return 404, "text/html; charset=utf-8", render_layout("Edition Not Found | Venture News", "Daily edition not found.", "/archive", '<div class="seo-card"><h1>Edition Not Found</h1><p><a href="/archive">Browse all daily editions</a></p></div>', noindex=True)
        try:
            dt_obj = datetime.date.fromisoformat(iso_date)
        except ValueError:
            return 404, "text/html; charset=utf-8", render_layout("Edition Not Found | Venture News", "Daily edition not found.", "/archive", '<div class="seo-card"><h1>Edition Not Found</h1><p><a href="/archive">Browse all daily editions</a></p></div>', noindex=True)

        all_r = self._load_all_rounds()
        idx = self._daily_index(all_r)
        slot = idx.get(iso_date)
        if not slot or (not slot["rounds"] and not slot["articles"]):
            return 404, "text/html; charset=utf-8", render_layout("Edition Not Found | Venture News", "No rounds or stories logged on this date.", "/archive", '<div class="seo-card"><h1>No Edition for This Date</h1><p><a href="/archive">Browse all daily editions</a></p></div>', noindex=True)

        dates = self._daily_edition_dates(all_r)
        prev_d = next((d for d in dates if d < iso_date), None)
        next_d = next((d for d in reversed(dates) if d > iso_date), None)
        rds = slot["rounds"]
        arts = slot["articles"]
        total_usd = sum(float(r.get("amount_usd") or 0) for r in rds)
        date_label = dt_obj.strftime("%b %d, %Y").replace(" 0", " ")
        news_ld = {
            "@context": "https://schema.org",
            "@type": "NewsArticle",
            "headline": f"Startup Funding Daily Briefing — {date_label}",
            "datePublished": f"{iso_date}T08:45:00Z",
            "mainEntityOfPage": f"{SITE_URL}/daily/{iso_date}",
            "image": [f"{SITE_URL}/og/today.png"],
            "publisher": {"@type": "Organization", "name": SITE_NAME, "url": SITE_URL},
        }
        html_out = self._render_native_daily_briefing(
            heading=f"Startup Funding — {date_label}",
            crumb_html=f'<a href="/">Venture News</a><span>/</span><a href="/archive">Archive</a><span>/</span><span>{esc(date_label)}</span>',
            rounds=rds,
            editorial=arts,
            win_lbl=date_label,
            prev_href=f"/daily/{prev_d}" if prev_d else None,
            prev_label=self._short_date_md(prev_d) if prev_d else None,
            next_href=f"/daily/{next_d}" if next_d else None,
            next_label=self._short_date_md(next_d) if next_d else None,
            is_today=False,
            page_title=f"Startup Funding — {date_label} ({fmt_usd_clean(total_usd)} across {len(rds)} Rounds) | {SITE_NAME}",
            page_desc=f"Permanent daily startup funding edition for {date_label}: {fmt_usd_clean(total_usd)} across {len(rds)} verified rounds and {len(arts)} curated stories on Venture News.",
            canonical_path=f"/daily/{iso_date}",
            json_ld=[news_ld],
        )
        return 200, "text/html; charset=utf-8", html_out

    def _follow_strip_html(self) -> str:
        lucide_rss = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 11a9 9 0 0 1 9 9"/><path d="M4 4a16 16 0 0 1 16 16"/><circle cx="5" cy="19" r="1"/></svg>'
        lucide_layers = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/><path d="m22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65"/><path d="m22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65"/></svg>'
        lucide_code = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>'
        return (
            '<div class="seo-card" style="margin-top:18px;display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap">'
            '<div><h2 style="margin:0 0 4px;display:flex;align-items:center;gap:7px">' + lucide_rss + '<span>Follow Venture News Daily</span></h2>'
            '<p style="margin:0;font-size:13.5px;color:var(--seo-muted)">Get every verified startup funding round, VC portfolio update &amp; founder podcast in Feedly, Inoreader, or JSON Feed.</p></div>'
            '<div class="seo-share-bar" style="margin:0">'
            f'<a class="seo-cta-btn" href="/subscribe">{lucide_rss}<span>Follow &amp; Feeds</span></a>'
            f'<a class="seo-share-btn" href="/network.opml">{lucide_layers}<span>4-Site OPML</span></a>'
            f'<a class="seo-share-btn" href="/feed.json">{lucide_code}<span>JSON Feed</span></a>'
            '</div></div>'
        )

    def render_json_feed(self) -> str:
        arts = fetch_arc_articles()[:40]
        items = []
        for a in arts:
            u = str(a.get("url") or "").strip()
            aid = str(a.get("id") or u)
            ts = int(a.get("time") or 0)
            pub = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if ts else None
            entry: dict[str, Any] = {
                "id": f"{SITE_URL}/item?id={aid}" if a.get("id") else u,
                "url": f"{SITE_URL}/item?id={a['id']}" if a.get("id") else u,
                "external_url": with_ref(u) if u else None,
                "title": str(a.get("title") or "").strip(),
                "summary": f"{str(a.get('category') or 'Funding').title()} · {str(a.get('source') or domain_of(u))}",
                "tags": [str(t) for t in (a.get("tags") or []) if t],
            }
            if pub:
                entry["date_published"] = pub
            if not entry["external_url"]:
                entry.pop("external_url", None)
            items.append(entry)
        payload = {
            "version": "https://jsonfeed.org/version/1.1",
            "title": f"{SITE_NAME} — Global Startup Funding & Venture Research",
            "home_page_url": f"{SITE_URL}/",
            "feed_url": f"{SITE_URL}/feed.json",
            "description": "Verified global startup funding rounds, VC portfolio dossiers, founder essays, and VC podcasts.",
            "icon": f"{SITE_URL}/og/default.png",
            "language": "en",
            "items": items,
        }
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

    def render_network_opml(self) -> str:
        now_rfc = email.utils.formatdate(usegmt=True)
        return f"""<?xml version="1.0" encoding="UTF-8"?>
<opml version="2.0">
  <head>
    <title>news.fyi Network — Venture News, Trader News, ML News &amp; F1 News</title>
    <dateCreated>{esc(now_rfc)}</dateCreated>
  </head>
  <body>
    <outline text="news.fyi Network" title="news.fyi Network">
      <outline type="rss" text="Venture News — All Stories" title="Venture News — All Stories" xmlUrl="https://venturenews.fyi/rss" htmlUrl="https://venturenews.fyi/"/>
      <outline type="rss" text="Venture News — Funding Rounds" title="Venture News — Funding Rounds" xmlUrl="https://venturenews.fyi/rss/funding" htmlUrl="https://venturenews.fyi/today"/>
      <outline type="rss" text="Venture News — Podcasts" title="Venture News — Podcasts" xmlUrl="https://venturenews.fyi/rss/podcasts" htmlUrl="https://venturenews.fyi/podcasts"/>
      <outline type="rss" text="Trader News — All Stories" title="Trader News — All Stories" xmlUrl="https://tradernews.fyi/rss" htmlUrl="https://tradernews.fyi/"/>
      <outline type="rss" text="Trader News — Macro" title="Trader News — Macro" xmlUrl="https://tradernews.fyi/rss/macro" htmlUrl="https://tradernews.fyi/?tab=macro"/>
      <outline type="rss" text="Trader News — Podcasts" title="Trader News — Podcasts" xmlUrl="https://tradernews.fyi/rss/podcasts" htmlUrl="https://tradernews.fyi/podcasts"/>
      <outline type="rss" text="ML News — All Stories &amp; Paper Explainers" title="ML News — All Stories &amp; Paper Explainers" xmlUrl="https://mlnews.fyi/rss" htmlUrl="https://mlnews.fyi/"/>
      <outline type="rss" text="ML News — Research Papers" title="ML News — Research Papers" xmlUrl="https://mlnews.fyi/rss/paper" htmlUrl="https://mlnews.fyi/?tab=paper"/>
      <outline type="rss" text="ML News — Podcasts" title="ML News — Podcasts" xmlUrl="https://mlnews.fyi/rss/podcasts" htmlUrl="https://mlnews.fyi/podcasts"/>
      <outline type="rss" text="F1 News — All Stories &amp; Pit Wall" title="F1 News — All Stories &amp; Pit Wall" xmlUrl="https://f1news.fyi/rss" htmlUrl="https://f1news.fyi/"/>
    </outline>
  </body>
</opml>
"""

    def render_subscribe_page(self) -> str:
        rss_all = f"{SITE_URL}/rss"
        lucide_rss = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 11a9 9 0 0 1 9 9"/><path d="M4 4a16 16 0 0 1 16 16"/><circle cx="5" cy="19" r="1"/></svg>'
        lucide_copy = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></svg>'
        lucide_layers = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/><path d="m22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65"/><path d="m22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65"/></svg>'
        lucide_code = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>'
        feeds = [
            ("All Curated Stories", "/rss", "Verified funding rounds, founder essays, technical deep dives & VC podcasts."),
            ("Funding Rounds Only", "/rss/funding", "Newly announced Pre-Seed through Series C+ startup rounds globally."),
            ("Founder & VC Opinions", "/rss/opinions", "High-signal partner essays, benchmarks & operating playbooks."),
            ("Technical & Engineering", "/rss/technical", "Startup architecture writeups, AI systems & infrastructure blogs."),
            ("Startup & VC Podcasts", "/rss/podcasts", "Curated episodes with verified Spotify & Apple Podcasts deep links."),
        ]
        feed_rows = "".join(
            f'<div class="seo-row-card" style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">'
            f'<div><div class="seo-row-title">{esc(lbl)}</div><div class="seo-row-desc">{esc(desc)}</div></div>'
            f'<div class="seo-share-bar" style="margin:0">'
            f'<button type="button" class="seo-share-btn" data-copy-text="{esc(SITE_URL + path)}">{lucide_copy}<span>Copy URL</span></button>'
            f'<a class="seo-share-btn" href="{esc(path)}">{lucide_rss}<span>XML</span></a>'
            f'</div></div>'
            for lbl, path, desc in feeds
        )
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><span>Subscribe &amp; Feeds</span></nav>
<section class="seo-hero">
  <h1 class="seo-h1">Follow Venture News — RSS, JSON Feed &amp; Network OPML</h1>
  <p class="seo-sub">Zero spam, zero tracking pixels. Follow verified daily startup funding briefings in Feedly, Inoreader, NetNewsWire, Slack/Discord bots, or import our full 4-site OPML bundle in one click.</p>
  <div class="seo-share-bar">
    <button type="button" class="seo-cta-btn" data-copy-text="{esc(rss_all)}">{lucide_copy}<span>Copy Main RSS URL</span></button>
    <a class="seo-share-btn" href="https://feedly.com/i/subscription/feed/{quote(rss_all, safe='')}" target="_blank" rel="noopener" data-no-ref="1">Open in Feedly</a>
    <a class="seo-share-btn" href="https://www.inoreader.com/?add_feed={quote(rss_all, safe='')}" target="_blank" rel="noopener" data-no-ref="1">Open in Inoreader</a>
    <a class="seo-share-btn" href="/feed.json">{lucide_code}<span>JSON Feed 1.1</span></a>
    <a class="seo-share-btn" href="/network.opml" download="news-fyi-network.opml">{lucide_layers}<span>Download 4-Site OPML</span></a>
  </div>
</section>
<div class="seo-card" style="margin-bottom:18px">
  <h2>Dedicated Desk Feeds</h2>
  <div class="seo-list">{feed_rows}</div>
</div>
<div class="seo-card" style="margin-bottom:18px">
  <h2>Machine-Readable &amp; AI Agent Endpoints</h2>
  <div class="seo-list">
    <div class="seo-row-card" style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
      <div><div class="seo-row-title">JSON Feed 1.1 (<code>/feed.json</code>)</div><div class="seo-row-desc">Structured JSON feed of the latest 40 curated funding &amp; editorial stories.</div></div>
      <a class="seo-share-btn" href="/feed.json">{lucide_code}<span>Open /feed.json</span></a>
    </div>
    <div class="seo-row-card" style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
      <div><div class="seo-row-title">LLMs &amp; AI Context Index (<code>/llms.txt</code> &amp; <code>/llms-full.txt</code>)</div><div class="seo-row-desc">Markdown funding radar snapshot with active VC investors, sectors &amp; recent deals.</div></div>
      <a class="seo-share-btn" href="/llms.txt">Open /llms.txt</a>
    </div>
    <div class="seo-row-card" style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
      <div><div class="seo-row-title">4-Site Network OPML Bundle (<code>/network.opml</code>)</div><div class="seo-row-desc">Import Venture News, Trader News, ML News, and F1 News together into any RSS client in one click.</div></div>
      <a class="seo-share-btn" href="/network.opml" download="news-fyi-network.opml">{lucide_layers}<span>Download OPML</span></a>
    </div>
  </div>
</div>
<div class="seo-card">
  <h2>Explore More</h2>
  <div class="seo-chip-list">
    <a class="seo-chip" href="/today">Today's Funding</a>
    <a class="seo-chip" href="/archive">Daily Archive</a>
    <a class="seo-chip" href="/portfolios">VC Portfolios</a>
    <a class="seo-chip" href="/sources">All Sources</a>
    <a class="seo-chip" href="/topics">Per-Topic Feeds</a>
    <a class="seo-chip" href="https://tradernews.fyi/subscribe">Trader News Feeds</a>
    <a class="seo-chip" href="https://mlnews.fyi/subscribe">ML News Feeds</a>
    <a class="seo-chip" href="https://f1news.fyi/rss">F1 News RSS</a>
  </div>
</div>"""
        return render_layout(
            title=f"Subscribe & Feeds (RSS, JSON Feed & OPML) | {SITE_NAME}",
            description="Follow Venture News daily startup funding briefings via RSS 2.0, JSON Feed 1.1, per-topic feeds, or the 4-site news.fyi OPML bundle.",
            canonical_path="/subscribe",
            body_html=body,
            active_nav="rss",
            og_image="/og/default.png",
        )

    def render_year_review_2026(self) -> str:
        all_rounds = self._load_all_rounds()
        r26 = [r for r in all_rounds if (r.get("announced_date") or "").startswith("2026-")]
        total_usd = sum(float(r.get("amount_usd") or 0) for r in r26)
        amts = sorted(float(r.get("amount_usd") or 0) for r in r26 if (r.get("amount_usd") or 0) > 0)
        median_usd = amts[len(amts) // 2] if amts else 0.0
        ranked = sorted(r26, key=lambda r: float(r.get("amount_usd") or 0), reverse=True)
        biggest = ranked[0] if ranked else None

        stage_totals: Counter[str] = Counter()
        stage_counts: Counter[str] = Counter()
        sector_totals: Counter[str] = Counter()
        sector_counts: Counter[str] = Counter()
        inv_counts: Counter[str] = Counter()
        inv_leads: Counter[str] = Counter()
        for r in r26:
            sg = STAGE_GROUP_TO_LABEL.get((r.get("stage_group") or "seed").lower(), r.get("stage") or "Seed")
            sec = r.get("sector") or "AI & Software"
            amt = float(r.get("amount_usd") or 0)
            stage_totals[sg] += amt
            stage_counts[sg] += 1
            sector_totals[sec] += amt
            sector_counts[sec] += 1
            leads = set(r.get("lead_investors") or [])
            seen_inv: set[str] = set()
            for inv in (r.get("lead_investors") or []) + (r.get("investors") or []):
                inv_s = str(inv or "").strip()
                if inv_s and inv_s not in seen_inv:
                    seen_inv.add(inv_s)
                    inv_counts[inv_s] += 1
                    if inv_s in leads:
                        inv_leads[inv_s] += 1

        max_sec = max(sector_counts.values()) if sector_counts else 1
        sec_bars = "".join(
            f'<div class="seo-bar-row">'
            f'<div class="seo-bar-head"><a href="/sector/{esc(slugify(sec))}" style="font-weight:600;color:var(--seo-ink)">{esc(sec)}</a>'
            f'<span style="color:var(--seo-muted);font-size:12px">{cnt} deals · {esc(fmt_usd_clean(sector_totals[sec]))}</span></div>'
            f'<div class="seo-bar-track"><div class="seo-bar-fill" style="width:{max(6, int(cnt / max_sec * 100))}%"></div></div>'
            f'</div>'
            for sec, cnt in sector_counts.most_common(10)
        )
        max_stg = max(stage_counts.values()) if stage_counts else 1
        stg_bars = "".join(
            f'<div class="seo-bar-row">'
            f'<div class="seo-bar-head"><span style="font-weight:600;color:var(--seo-ink)">{esc(stg)}</span>'
            f'<span style="color:var(--seo-muted);font-size:12px">{cnt} deals · {esc(fmt_usd_clean(stage_totals[stg]))}</span></div>'
            f'<div class="seo-bar-track"><div class="seo-bar-fill" style="width:{max(6, int(cnt / max_stg * 100))}%"></div></div>'
            f'</div>'
            for stg, cnt in stage_counts.most_common()
        )
        city_map = self._build_city_index(r26)
        top_cities = "".join(
            f'<a class="seo-chip" href="/city/{esc(c["slug"])}">{esc(c["name"])} <span class="seo-chip-sub">{len(c["rounds"])} · {esc(fmt_usd_clean(c["total_usd"]))}</span></a>'
            for c in sorted(city_map.values(), key=lambda x: len(x["rounds"]), reverse=True)[:14]
        )
        _, alias_map = self._load_vc_profiles()
        top_invs = "".join(
            f'<a class="seo-chip" href="/investor/{esc(alias_map.get(slugify(inv), slugify(inv)))}">{esc(inv)} <span class="seo-chip-sub">{cnt} ({inv_leads[inv]} led)</span></a>'
            for inv, cnt in inv_counts.most_common(20)
        )

        rows = []
        for idx, r in enumerate(ranked[:25], 1):
            leads = r.get("lead_investors") or r.get("investors") or []
            lead_html = f'<a href="/investor/{esc(alias_map.get(slugify(leads[0]), slugify(leads[0])))}">{esc(leads[0])}</a>' if leads else "—"
            sec = r.get("sector") or "AI & Software"
            rows.append(
                f'<tr>'
                f'<td style="color:var(--seo-muted);font-weight:600">{idx}</td>'
                f'<td><a href="/startup/{esc(r["company_slug"])}"><strong>{esc(r["name"])}</strong></a>'
                f'<div class="seo-row-desc">{esc(r.get("short_description") or "")}</div></td>'
                f'<td><strong style="color:var(--seo-accent)">{esc(r.get("amount_display") or fmt_usd_clean(r.get("amount_usd")))}</strong></td>'
                f'<td>{esc(r.get("stage") or r.get("stage_group"))}</td>'
                f'<td><a href="/sector/{esc(slugify(sec))}">{esc(sec)}</a></td>'
                f'<td>{lead_html}</td>'
                f'<td style="white-space:nowrap">{esc(fmt_date(r.get("announced_date", "")))}</td>'
                f'</tr>'
            )

        arts = [a for a in fetch_arc_articles() if (a.get("category") or "").lower() in ("opinion", "technical", "podcast")]
        arts.sort(key=lambda x: (int(x.get("score") or 0), int(x.get("time") or 0)), reverse=True)
        ed_rows = "".join(
            f'<div class="seo-row-card"><div>'
            f'<div class="seo-row-title"><a href="{esc(with_ref(a.get("url") or "/"))}" target="_blank" rel="nofollow ugc noopener">{esc(a.get("title") or "")}</a></div>'
            f'<div class="seo-row-meta"><span class="seo-pill">{esc((a.get("category") or "read").title())}</span><span>{esc(domain_of(a.get("url") or ""))}</span>'
            + (f'<a href="/item?id={a["id"]}">Discuss</a>' if a.get("id") else "")
            + f'</div></div></div>'
            for a in arts[:10]
        )

        top5_txt = ", ".join(f"{r['name']} ({r.get('amount_display') or fmt_usd_clean(r.get('amount_usd'))})" for r in ranked[:5])
        top_sec = sector_counts.most_common(1)[0] if sector_counts else ("AI & Software", 0)
        top_vc = inv_counts.most_common(1)[0] if inv_counts else ("Index Ventures", 0)
        md_lines = [
            f"# 2026 Startup Funding Year in Review — {SITE_NAME}",
            f"- {fmt_usd_clean(total_usd)} across {len(r26):,} verified global rounds (median {fmt_usd_clean(median_usd)})",
            f"- #1 Sector: {top_sec[0]} ({top_sec[1]} deals, {fmt_usd_clean(sector_totals[top_sec[0]])})",
            f"- Most Active Investor: {top_vc[0]} ({top_vc[1]} rounds)",
            "",
            "## Top 5 Rounds of 2026",
        ] + [
            f"- {r['name']} ({r.get('amount_display') or fmt_usd_clean(r.get('amount_usd'))}, {r.get('stage') or 'Funding'}) — {r.get('short_description') or r.get('sector') or ''}"
            for r in ranked[:5]
        ] + [f"\nFull live 2026 report: {SITE_URL}/2026"]
        tweet_txt = f"2026 Startup Funding Year in Review: {fmt_usd_clean(total_usd)} across {len(r26):,} verified global rounds. #1 sector: {top_sec[0]}. Top deals: " + ", ".join(
            f"{r['name']} ({r.get('amount_display') or fmt_usd_clean(r.get('amount_usd'))})" for r in ranked[:3]
        )

        faq_html, faq_ld = render_faq_card_and_ld([
            (
                "How much startup funding did Venture News track in 2026?",
                f"Venture News verified {len(r26):,} global startup funding rounds in 2026 totaling {fmt_usd_clean(total_usd)}, with a median round size of {fmt_usd_clean(median_usd)}.",
            ),
            (
                "What were the biggest startup funding rounds of 2026?",
                f"The largest verified startup funding rounds of 2026 include {top5_txt}.",
            ),
            (
                "Which startup sectors and VC firms were most active in 2026?",
                f"{top_sec[0]} led deal volume with {top_sec[1]} verified rounds ({fmt_usd_clean(sector_totals[top_sec[0]])}). Among investors, {top_vc[0]} led activity with {top_vc[1]} tracked 2026 deals.",
            ),
        ])
        news_ld = {
            "@context": "https://schema.org",
            "@type": "Article",
            "headline": f"2026 Startup Funding Year in Review: {fmt_usd_clean(total_usd)} Across {len(r26):,} Verified Global Rounds",
            "datePublished": "2026-12-25T10:00:00Z",
            "dateModified": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mainEntityOfPage": f"{SITE_URL}/2026",
            "image": [f"{SITE_URL}/og/2026.png"],
            "publisher": {"@type": "Organization", "name": SITE_NAME, "url": SITE_URL},
        }
        item_list_ld = {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "name": "Biggest Startup Funding Rounds of 2026",
            "numberOfItems": min(25, len(ranked)),
            "itemListElement": [
                {"@type": "ListItem", "position": i + 1, "name": r["name"], "url": f"{SITE_URL}/startup/{r['company_slug']}"}
                for i, r in enumerate(ranked[:25])
            ],
        }
        big_label = f"{biggest['name']} ({biggest.get('amount_display') or fmt_usd_clean(biggest.get('amount_usd'))})" if biggest else "—"
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><span>2026 Year in Review</span></nav>
<section class="seo-hero">
  <div class="seo-pills" style="margin:0 0 10px"><span class="seo-pill is-accent">2026 Year in Review</span><span class="seo-pill">Live Verified Dataset</span></div>
  <h1 class="seo-h1">2026 Global Startup Funding — Year in Review</h1>
  <p class="seo-sub">Complete data-driven breakdown of 2026 venture capital: verified deal volume from Seed through Series C+, top sectors, startup capitals, most active VCs, and the 25 biggest rounds of the year.</p>
  <div class="seo-stats">
    <div class="seo-stat"><div class="seo-stat-k">2026 Capital Tracked</div><div class="seo-stat-v">{esc(fmt_usd_clean(total_usd))}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Verified 2026 Rounds</div><div class="seo-stat-v">{len(r26):,}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Median Round</div><div class="seo-stat-v">{esc(fmt_usd_clean(median_usd))}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Largest 2026 Round</div><div class="seo-stat-v" style="font-size:15px">{esc(big_label)}</div></div>
  </div>
  {render_share_bar(f"{SITE_URL}/2026", tweet_txt, "\n".join(md_lines))}
</section>
<div class="seo-grid">
  <div>
    <div class="seo-card">
      <h2>Top 25 Biggest Startup Funding Rounds of 2026</h2>
      <div style="overflow-x:auto">
        <table class="seo-table">
          <thead><tr><th>#</th><th>Startup</th><th>Amount</th><th>Stage</th><th>Sector</th><th>Lead</th><th>Date</th></tr></thead>
          <tbody>{"".join(rows)}</tbody>
        </table>
      </div>
    </div>
    <div class="seo-card">
      <h2>Top Curated Venture Essays &amp; Podcasts of 2026</h2>
      <div class="seo-list">{ed_rows or '<span class="seo-row-desc">Browse all curated reads on the <a href="/">homepage</a>.</span>'}</div>
    </div>
    {faq_html}
  </div>
  <aside>
    <div class="seo-card"><h2>2026 Funding by Stage</h2>{stg_bars}</div>
    <div class="seo-card"><h2>Top Sectors of 2026</h2>{sec_bars}</div>
    <div class="seo-card">
      <h2>Most Active Investors in 2026</h2>
      <div class="seo-chip-list">{top_invs}</div>
      <div style="margin-top:12px"><a class="seo-cta-btn" href="/portfolios" style="width:100%;justify-content:center">Explore VC Portfolios →</a></div>
    </div>
    <div class="seo-card"><h2>Top Startup Cities of 2026</h2><div class="seo-chip-list">{top_cities}</div></div>
  </aside>
</div>"""
        return render_layout(
            title=f"2026 Startup Funding Year in Review ({fmt_usd_clean(total_usd)} · {len(r26):,} Rounds) | {SITE_NAME}",
            description=f"2026 global startup funding year in review: {fmt_usd_clean(total_usd)} across {len(r26):,} verified rounds, stage & sector charts, active VCs, and top 25 deals including {top5_txt}.",
            canonical_path="/2026",
            body_html=body,
            json_ld=[news_ld, item_list_ld] + ([faq_ld] if faq_ld else []),
            active_nav="2026",
            og_image="/og/2026.png",
        )

    def render_this_week_page(self) -> str:
        weekly = self._weekly_rounds(7)
        total_usd = sum(float(r.get("amount_usd") or 0) for r in weekly)
        amts = sorted(float(r.get("amount_usd") or 0) for r in weekly if (r.get("amount_usd") or 0) > 0)
        median_usd = amts[len(amts) // 2] if amts else 0
        biggest = max(weekly, key=lambda r: float(r.get("amount_usd") or 0)) if weekly else None

        stage_totals: Counter[str] = Counter()
        stage_counts: Counter[str] = Counter()
        sector_totals: Counter[str] = Counter()
        sector_counts: Counter[str] = Counter()
        inv_counts: Counter[str] = Counter()
        for r in weekly:
            sg = STAGE_GROUP_TO_LABEL.get((r.get("stage_group") or "seed").lower(), r.get("stage") or "Seed")
            sec = r.get("sector") or "AI & Software"
            amt = float(r.get("amount_usd") or 0)
            stage_totals[sg] += amt
            stage_counts[sg] += 1
            sector_totals[sec] += amt
            sector_counts[sec] += 1
            for inv in (r.get("lead_investors") or r.get("investors") or []):
                if inv:
                    inv_counts[inv] += 1

        max_sec_cnt = max(sector_counts.values()) if sector_counts else 1
        sec_bars = "".join(
            f'<div class="seo-bar-row">'
            f'<div class="seo-bar-head"><a href="/sector/{esc(slugify(sec))}" style="font-weight:600;color:var(--seo-ink)">{esc(sec)}</a>'
            f'<span style="color:var(--seo-muted);font-size:12px">{cnt} · {esc(fmt_usd_clean(sector_totals[sec]))}</span></div>'
            f'<div class="seo-bar-track"><div class="seo-bar-fill" style="width:{max(6, int(cnt / max_sec_cnt * 100))}%"></div></div>'
            f'</div>'
            for sec, cnt in sector_counts.most_common(8)
        )

        max_stg_cnt = max(stage_counts.values()) if stage_counts else 1
        stg_bars = "".join(
            f'<div class="seo-bar-row">'
            f'<div class="seo-bar-head"><span style="font-weight:600;color:var(--seo-ink)">{esc(stg)}</span>'
            f'<span style="color:var(--seo-muted);font-size:12px">{cnt} · {esc(fmt_usd_clean(stage_totals[stg]))}</span></div>'
            f'<div class="seo-bar-track"><div class="seo-bar-fill" style="width:{max(6, int(cnt / max_stg_cnt * 100))}%"></div></div>'
            f'</div>'
            for stg, cnt in stage_counts.most_common()
        )

        top_invs = "".join(
            f'<a class="seo-chip" href="/investor/{esc(slugify(inv))}">{esc(inv)} <span class="seo-chip-sub">{cnt}</span></a>'
            for inv, cnt in inv_counts.most_common(14)
        )

        rows = []
        for r in weekly[:120]:
            leads = r.get("lead_investors") or r.get("investors") or []
            lead_html = f'<a href="/investor/{esc(slugify(leads[0]))}">{esc(leads[0])}</a>' if leads else "—"
            sec = r.get("sector") or "AI & Software"
            rows.append(
                f'<tr>'
                f'<td><a href="/startup/{esc(r["company_slug"])}"><strong>{esc(r["name"])}</strong></a>'
                f'<div class="seo-row-desc">{esc(r.get("short_description") or "")}</div></td>'
                f'<td><strong style="color:var(--seo-accent)">{esc(r.get("amount_display") or fmt_usd_clean(r.get("amount_usd")))}</strong></td>'
                f'<td>{esc(r.get("stage") or r.get("stage_group"))}</td>'
                f'<td><a href="/sector/{esc(slugify(sec))}">{esc(sec)}</a></td>'
                f'<td>{esc(r.get("hq") or "—")}</td>'
                f'<td>{lead_html}</td>'
                f'<td style="white-space:nowrap">{esc(fmt_date(r.get("announced_date", "")))}</td>'
                f'</tr>'
            )

        ranked_week = sorted(weekly, key=lambda r: float(r.get("amount_usd") or 0), reverse=True)
        top5_lines = [
            f"- {r['name']} ({r.get('amount_display') or fmt_usd_clean(r.get('amount_usd'))}, {r.get('stage') or 'Funding'}) — {r.get('short_description') or r.get('sector') or ''}"
            for r in ranked_week[:5]
        ]
        md_brief = (
            f"Startup Funding This Week ({datetime.date.today().isoformat()}): "
            f"{fmt_usd_clean(total_usd)} across {len(weekly)} verified rounds.\n"
            + "\n".join(top5_lines)
            + f"\nFull live report: {SITE_URL}/this-week"
        )
        tweet_txt = f"Startup Funding This Week: {fmt_usd_clean(total_usd)} across {len(weekly)} verified global rounds. Top deals: " + ", ".join(
            f"{r['name']} ({r.get('amount_display') or fmt_usd_clean(r.get('amount_usd'))})" for r in ranked_week[:3]
        )

        top5_txt = ", ".join(f"{r['name']} ({r.get('amount_display') or fmt_usd_clean(r.get('amount_usd'))})" for r in ranked_week[:5])
        faq_html, faq_ld = render_faq_card_and_ld([
            (
                "How much startup funding was announced this week?",
                f"Over the last 7 days, Venture News tracked {len(weekly)} verified global startup funding rounds totaling {fmt_usd_clean(total_usd)} (median round {fmt_usd_clean(median_usd)}).",
            ),
            (
                "Which startups raised the largest rounds this week?",
                f"The biggest startup funding rounds announced in the past 7 days include {top5_txt}.",
            ),
        ])
        item_list_ld = {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "name": "Startup Funding Rounds This Week",
            "numberOfItems": len(weekly),
            "itemListElement": [
                {"@type": "ListItem", "position": idx + 1, "name": r["name"], "url": f"{SITE_URL}/startup/{r['company_slug']}"}
                for idx, r in enumerate(ranked_week[:20])
            ],
        }
        big_label = f"{biggest['name']} ({biggest.get('amount_display') or fmt_usd_clean(biggest.get('amount_usd'))})" if biggest else "—"
        body = f"""
<nav class="seo-crumb"><a href="/">Venture News</a><span>/</span><span>This Week in Startup Funding</span></nav>
<section class="seo-hero">
  <h1 class="seo-h1">Startup Funding This Week — Live 7-Day Report</h1>
  <p class="seo-sub">Every verified global startup funding round announced in the past 7 days, updated daily across Seed through Series C+ and Growth.</p>
  <div class="seo-stats">
    <div class="seo-stat"><div class="seo-stat-k">7-Day Total Raised</div><div class="seo-stat-v">{esc(fmt_usd_clean(total_usd))}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Verified Rounds</div><div class="seo-stat-v">{len(weekly)}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Median Round</div><div class="seo-stat-v">{esc(fmt_usd_clean(median_usd))}</div></div>
    <div class="seo-stat"><div class="seo-stat-k">Largest Deal</div><div class="seo-stat-v" style="font-size:15px">{esc(big_label)}</div></div>
  </div>
  {render_share_bar(f"{SITE_URL}/this-week", tweet_txt, md_brief)}
</section>
<div class="seo-grid">
  <div>
    <div class="seo-card">
      <h2>All Verified Rounds This Week ({len(weekly)})</h2>
      <div style="overflow-x:auto">
        <table class="seo-table">
          <thead><tr><th>Startup</th><th>Amount</th><th>Stage</th><th>Sector</th><th>HQ</th><th>Lead</th><th>Date</th></tr></thead>
          <tbody>{"".join(rows)}</tbody>
        </table>
      </div>
    </div>
    {faq_html}
  </div>
  <aside>
    <div class="seo-card"><h2>By Sector (7D)</h2>{sec_bars}</div>
    <div class="seo-card"><h2>By Stage (7D)</h2>{stg_bars}</div>
    <div class="seo-card"><h2>Active Investors This Week</h2><div class="seo-chip-list">{top_invs or '<span class="seo-row-desc">—</span>'}</div></div>
  </aside>
</div>"""
        return render_layout(
            title=f"Startup Funding This Week ({fmt_usd_clean(total_usd)} · {len(weekly)} Rounds) | {SITE_NAME}",
            description=f"Live 7-day startup funding report: {fmt_usd_clean(total_usd)} across {len(weekly)} verified rounds, including {top5_txt}.",
            canonical_path="/this-week",
            body_html=body,
            json_ld=[item_list_ld] + ([faq_ld] if faq_ld else []),
            active_nav="this-week",
            og_image="/og/this-week.png",
        )

    def render_og_image(self, subpath: str) -> tuple[int, str, Any]:
        if not og_cards or not og_cards.HAS_PIL:
            return 404, "text/plain; charset=utf-8", "OG image renderer unavailable"
        today = datetime.date.today().isoformat()
        if subpath == "default":
            rounds = self._load_all_rounds()
            weekly = self._weekly_rounds(7)
            w_usd = sum(float(r.get("amount_usd") or 0) for r in weekly)
            top_w = max(weekly, key=lambda r: float(r.get("amount_usd") or 0)) if weekly else None
            png = og_cards.render_generic_card(
                f"vn:default:{today}",
                badge="Live Global Funding Radar",
                title="Venture News",
                highlight=f"{fmt_usd_clean(w_usd)} raised this week",
                subtitle="Daily verified global startup funding rounds, company dossiers, active VC trackers, founder essays & podcasts.",
                stats=[
                    ("Tracked Rounds", f"{len(rounds):,}"),
                    ("Last 7 Days", f"{len(weekly)} deals"),
                    ("Top Deal (7D)", f"{top_w['name']} {top_w.get('amount_display') or ''}" if top_w else "—"),
                ],
            )
            return (200, "image/png", png) if png else (404, "text/plain; charset=utf-8", "Unavailable")

        if subpath == "2026":
            rounds_2026 = [r for r in self._load_all_rounds() if (r.get("announced_date") or "").startswith("2026-")]
            t_usd = sum(float(r.get("amount_usd") or 0) for r in rounds_2026)
            ranked = sorted(rounds_2026, key=lambda r: float(r.get("amount_usd") or 0), reverse=True)
            sec_counts = Counter(r.get("sector") or "AI & Software" for r in rounds_2026)
            top3 = " · ".join(f"{r['name']} ({r.get('amount_display') or fmt_usd_clean(r.get('amount_usd'))})" for r in ranked[:3])
            png = og_cards.render_generic_card(
                f"vn:2026:{today}:{len(rounds_2026)}",
                badge="2026 Year in Review",
                title="2026 Startup Funding Report",
                highlight=f"{fmt_usd_clean(t_usd)} across {len(rounds_2026):,} rounds",
                subtitle=f"Biggest 2026 deals: {top3}" if top3 else "Full 2026 global startup funding breakdown by stage, sector, city & VC.",
                stats=[
                    ("2026 Capital", fmt_usd_clean(t_usd)),
                    ("Verified Rounds", f"{len(rounds_2026):,}"),
                    ("Top Sector", sec_counts.most_common(1)[0][0] if sec_counts else "AI & Software"),
                ],
            )
            return (200, "image/png", png) if png else (404, "text/plain; charset=utf-8", "Unavailable")

        if subpath == "podcasts":
            pods = self._collect_podcasts()
            sc = Counter(p["show"] for p in pods)
            top_s = sc.most_common(1)[0] if sc else ("Top Shows", 0)
            png = og_cards.render_generic_card(
                f"vn:podcasts:{today}:{len(pods)}",
                badge="Curated Podcasts Directory",
                title="Startup & VC Podcasts",
                highlight=f"{len(pods)} curated episodes across {len(sc)} shows",
                subtitle="Daily founder interviews, investor deep dives, 1-tap Spotify & Apple Podcasts launchers & dedicated /rss/podcasts.",
                stats=[
                    ("Curated Episodes", f"{len(pods)}"),
                    ("Tracked Shows", f"{len(sc)}"),
                    ("Most Featured", f"{top_s[0]} ({top_s[1]})"),
                ],
            )
            return (200, "image/png", png) if png else (404, "text/plain; charset=utf-8", "Unavailable")

        if subpath == "today":
            todays, win_lbl = self._today_rounds()
            t_usd = sum(float(r.get("amount_usd") or 0) for r in todays)
            ranked = sorted(todays, key=lambda r: float(r.get("amount_usd") or 0), reverse=True)
            top3 = " · ".join(f"{r['name']} ({r.get('amount_display') or fmt_usd_clean(r.get('amount_usd'))})" for r in ranked[:3])
            sec_counts = Counter(r.get("sector") or "AI & Software" for r in todays)
            today_lbl = datetime.date.today().strftime("%b %d, %Y").replace(" 0", " ")
            png = og_cards.render_generic_card(
                f"vn:today:{today}:{len(todays)}",
                badge=f"Daily Funding Briefing · {today_lbl}",
                title="Startup Funding Today",
                highlight=f"{fmt_usd_clean(t_usd)} across {len(todays)} rounds",
                subtitle=f"Top deals: {top3}" if top3 else "Verified global startup funding announcements.",
                stats=[
                    (win_lbl, fmt_usd_clean(t_usd)),
                    ("Verified Rounds", str(len(todays))),
                    ("Top Sector", sec_counts.most_common(1)[0][0] if sec_counts else "AI & Software"),
                ],
            )
            return (200, "image/png", png) if png else (404, "text/plain; charset=utf-8", "Unavailable")

        if subpath == "this-week":
            weekly = self._weekly_rounds(7)
            w_usd = sum(float(r.get("amount_usd") or 0) for r in weekly)
            ranked = sorted(weekly, key=lambda r: float(r.get("amount_usd") or 0), reverse=True)
            top3 = " · ".join(f"{r['name']} ({r.get('amount_display') or fmt_usd_clean(r.get('amount_usd'))})" for r in ranked[:3])
            sec_counts = Counter(r.get("sector") or "AI & Software" for r in weekly)
            png = og_cards.render_generic_card(
                f"vn:this-week:{today}:{len(weekly)}",
                badge="Weekly Funding Report",
                title="Startup Funding This Week",
                highlight=f"{fmt_usd_clean(w_usd)} across {len(weekly)} rounds",
                subtitle=f"Top deals: {top3}" if top3 else "Verified global startup funding announcements.",
                stats=[
                    ("7-Day Capital", fmt_usd_clean(w_usd)),
                    ("Verified Rounds", str(len(weekly))),
                    ("Top Sector", sec_counts.most_common(1)[0][0] if sec_counts else "AI & Software"),
                ],
            )
            return (200, "image/png", png) if png else (404, "text/plain; charset=utf-8", "Unavailable")

        if subpath == "biggest-rounds":
            rounds = [r for r in self._load_all_rounds() if (r.get("amount_usd") or 0) > 0]
            ranked = sorted(rounds, key=lambda r: float(r.get("amount_usd") or 0), reverse=True)[:100]
            total_top = sum(float(r.get("amount_usd") or 0) for r in ranked)
            top3 = " · ".join(f"{r['name']} ({r.get('amount_display') or fmt_usd_clean(r.get('amount_usd'))})" for r in ranked[:3])
            png = og_cards.render_generic_card(
                f"vn:biggest:{today}",
                badge="Live Leaderboard",
                title="Biggest Startup Funding Rounds",
                highlight=f"{fmt_usd_clean(total_top)} across Top {len(ranked)}",
                subtitle=top3,
                stats=[
                    ("#1 Largest", f"{ranked[0]['name']} {ranked[0].get('amount_display') or ''}" if ranked else "—"),
                    ("Top 100 Total", fmt_usd_clean(total_top)),
                    ("Updated", "Daily"),
                ],
            )
            return (200, "image/png", png) if png else (404, "text/plain; charset=utf-8", "Unavailable")

        if subpath.startswith("startup/"):
            slug = subpath.split("/", 1)[1].lower()
            with self.connect() as conn:
                comp = conn.execute("SELECT * FROM companies WHERE slug = ?", (slug,)).fetchone()
                rrow = conn.execute(
                    "SELECT * FROM funding_rounds WHERE company_slug = ? ORDER BY announced_date DESC LIMIT 1",
                    (slug,),
                ).fetchone()
            if not comp:
                return 404, "text/plain; charset=utf-8", "Not found"
            cd = dict(comp)
            rd = dict(rrow) if rrow else {}
            amt = rd.get("amount_display") or fmt_usd_clean(rd.get("amount_usd"))
            stg = rd.get("stage") or rd.get("stage_group") or "Funding"
            leads = parse_json_list(rd.get("lead_investors_json") or "") or parse_json_list(rd.get("investors_json") or "")
            lead_txt = leads[0] if leads else "Undisclosed"
            sub = cd.get("short_description") or cd.get("description") or ""
            png = og_cards.render_generic_card(
                f"vn:startup:{slug}:{rd.get('announced_date', '')}",
                badge=f"{stg} · {cd.get('sector') or 'Startup'}",
                title=cd["name"],
                highlight=f"{amt} {stg}",
                subtitle=sub,
                stats=[
                    ("Lead Investor", lead_txt),
                    ("HQ", cd.get("hq") or "Global"),
                    ("Announced", fmt_date(rd.get("announced_date") or "") or "Recent"),
                ],
            )
            return (200, "image/png", png) if png else (404, "text/plain; charset=utf-8", "Unavailable")

        if subpath == "portfolios":
            rounds = self._load_all_rounds()
            inv_map = self._build_investor_index(rounds)
            enriched = [x for x in inv_map.values() if x.get("profile")]
            top_names = " · ".join(x["name"] for x in sorted(enriched, key=lambda v: len(v["companies"]), reverse=True)[:4])
            png = og_cards.render_generic_card(
                f"vn:portfolios:{today}:{len(enriched)}:{len(rounds)}",
                badge="VC Portfolios Explorer",
                title="VC Portfolios Directory",
                highlight=f"{len(enriched)} deep dossiers · {len(inv_map):,} investors",
                subtitle=f"First-check entry stages, multi-round histories & co-investors: {top_names}" if top_names else "Verified multi-round VC portfolios across US, UK & Europe.",
                stats=[
                    ("Deep Portfolios", str(len(enriched))),
                    ("Active Investors", f"{len(inv_map):,}"),
                    ("Tracked Rounds", f"{len(rounds):,}"),
                ],
            )
            return (200, "image/png", png) if png else (404, "text/plain; charset=utf-8", "Unavailable")

        if subpath.startswith("investor/"):
            islug = subpath.split("/", 1)[1].lower()
            rounds = self._load_all_rounds()
            _, alias_map = self._load_vc_profiles()
            cslug = alias_map.get(islug, islug)
            inv = self._build_investor_index(rounds).get(cslug)
            if not inv:
                return 404, "text/plain; charset=utf-8", "Not found"
            prof = inv.get("profile") or {}
            n_cos = len(inv["companies"])
            lead_pct = round(100 * inv["lead_count"] / max(1, len(inv["rounds"])))
            top_entry = inv["entry_stages"].most_common(1)[0][0] if inv["entry_stages"] else "Multi-Stage"
            top_co = inv["co_investors"].most_common(1)[0][0] if inv["co_investors"] else "Global VCs"
            png = og_cards.render_generic_card(
                f"vn:investor:{cslug}:{today}:{n_cos}:{len(inv['rounds'])}",
                badge=f"{prof.get('tier') or 'VC Dossier'} · {prof.get('hq') or prof.get('region') or 'Venture Capital'}",
                title=inv["name"],
                highlight=f"{n_cos} portfolio startups · First check: {top_entry}",
                subtitle=prof.get("thesis") or f"{len(inv['rounds'])} tracked rounds ({lead_pct}% led) & co-investor network on Venture News.",
                stats=[
                    ("Portfolio Cos", str(n_cos)),
                    ("Lead Rate", f"{lead_pct}% ({inv['lead_count']} led)"),
                    ("Top Co-Investor", top_co[:22]),
                ],
            )
            return (200, "image/png", png) if png else (404, "text/plain; charset=utf-8", "Unavailable")

        if subpath.startswith("region/"):
            slug = subpath.split("/", 1)[1].lower()
            if slug not in REGION_SLUG_MAP:
                return 404, "text/plain; charset=utf-8", "Not found"
            label, desc = REGION_SLUG_MAP[slug]
            matched = [r for r in self._load_all_rounds() if classify_region(r.get("hq") or "") == slug]
            tot = sum(float(r.get("amount_usd") or 0) for r in matched)
            sec_counts = Counter(r.get("sector") or "AI & Software" for r in matched)
            png = og_cards.render_generic_card(
                f"vn:region:{slug}:{today}:{len(matched)}",
                badge="Regional Funding Hub",
                title=f"{label} Startup Funding",
                highlight=f"{fmt_usd_clean(tot)} across {len(matched)} rounds",
                subtitle=desc,
                stats=[
                    ("Tracked Rounds", str(len(matched))),
                    ("Total Capital", fmt_usd_clean(tot)),
                    ("Top Sector", sec_counts.most_common(1)[0][0] if sec_counts else "AI & Software"),
                ],
            )
            return (200, "image/png", png) if png else (404, "text/plain; charset=utf-8", "Unavailable")

        return 404, "text/plain; charset=utf-8", "Not found"
