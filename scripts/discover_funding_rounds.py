#!/usr/bin/env python3
"""Wide-Coverage Global Startup Funding Rounds Harvester for Venture News.

Maximizes coverage across geographies, stages, sectors, and primary filings:
  1. 28+ global, regional (US, UK, EU, Israel, India, APAC, Canada, LATAM,
     Africa/MENA), and sector-specialist (Biotech, Robotics, Fintech) RSS feeds
     fetched in parallel via ThreadPoolExecutor.
  2. 8-slice Google News RSS matrix segmented by stage (Pre-Seed/Seed, Series A,
     Series B/C/D), geography (EU/UK, India/APAC, Israel/MENA), deep-tech
     sectors, and primary press wires (PR Newswire, Business Wire, GlobeNewswire).
  3. Optional SEC EDGAR Form D primary-filing harvester (`--edgar`) catching
     stealth & unannounced US operating-company equity raises directly from
     SEC Form D XML filings (filtering out pooled funds / SPVs).
  4. Cross-source company+round merging so 3 outlets covering the same round
     combine into one richer round with multiple `news_links` instead of dupes.
  5. Batched LLM enrichment (`--llm`, chunks of 35 up to 180 items) with a
     geography- & sector-aware deterministic fallback when no LLM key is set.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import email.utils
import html
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import venture_service as vs

FUNDING_FEEDS: list[tuple[str, str, str]] = [
    # (source_name, default_region_hint, feed_url)
    # Global / US core
    ("TechCrunch", "", "https://techcrunch.com/category/venture/feed/"),
    ("Crunchbase News", "", "https://news.google.com/rss/search?q=site:news.crunchbase.com+(raises+OR+funding+OR+Series)&hl=en-US&gl=US&ceid=US:en"),
    ("FinSMEs", "", "https://news.google.com/rss/search?q=site:finsmes.com+(raises+OR+closes+OR+secures)&hl=en-US&gl=US&ceid=US:en"),
    ("SiliconANGLE", "", "https://siliconangle.com/feed/"),
    ("Pulse 2.0", "", "https://pulse2.com/feed/"),
    ("TechFundingNews", "", "https://techfundingnews.com/feed/"),
    ("AlleyWatch", "US — NYC", "https://www.alleywatch.com/feed/"),
    ("GeekWire", "US — Other", "https://www.geekwire.com/feed/"),
    # UK & Europe
    ("EU-Startups", "Europe", "https://www.eu-startups.com/feed/"),
    ("Tech.eu", "Europe", "https://tech.eu/feed/"),
    ("Sifted", "Europe", "https://sifted.eu/feed"),
    ("UKTN", "UK", "https://www.uktech.news/feed"),
    ("Silicon Canals", "Europe", "https://siliconcanals.com/feed/"),
    ("ArcticStartup", "Europe", "https://arcticstartup.com/feed/"),
    # Israel, MENA & Africa
    ("CTech", "Israel", "https://news.google.com/rss/search?q=site:calcalistech.com+(raises+OR+funding+OR+Seed+OR+Series)&hl=en-US&gl=US&ceid=US:en"),
    ("TechCabal", "Middle East & Africa", "https://techcabal.com/feed/"),
    ("Wamda", "Middle East & Africa", "https://www.wamda.com/feed"),
    # India & APAC
    ("Inc42", "India", "https://inc42.com/feed/"),
    ("Entrackr", "India", "https://entrackr.com/rss"),
    ("YourStory", "India", "https://yourstory.com/feed"),
    ("Tech in Asia", "Asia-Pacific", "https://news.google.com/rss/search?q=site:techinasia.com+(raises+OR+funding+OR+Series+OR+Seed)&hl=en-US&gl=US&ceid=US:en"),
    ("StartupDaily", "Asia-Pacific", "https://www.startupdaily.net/feed/"),
    # Canada & LATAM
    ("BetaKit", "Canada", "https://betakit.com/feed/"),
    ("LatamList", "LATAM", "https://latamlist.com/feed/"),
    # Sector specialists
    ("Fierce Biotech", "", "https://news.google.com/rss/search?q=site:fiercebiotech.com+(raises+OR+Series+OR+financing)&hl=en-US&gl=US&ceid=US:en"),
    ("The Robot Report", "", "https://www.therobotreport.com/feed/"),
    # 8-slice Google News RSS matrix (stage × geography × deep-tech × press wires)
    ("Google News Seed", "", "https://news.google.com/rss/search?q=%22raises%22+(%22Pre-Seed%22+OR+%22Seed%22)+startup+funding&hl=en-US&gl=US&ceid=US:en"),
    ("Google News Series A", "", "https://news.google.com/rss/search?q=%22raises%22+%22Series+A%22+startup&hl=en-US&gl=US&ceid=US:en"),
    ("Google News Growth", "", "https://news.google.com/rss/search?q=%22raises%22+(%22Series+B%22+OR+%22Series+C%22+OR+%22Series+D%22)+startup&hl=en-US&gl=US&ceid=US:en"),
    ("Google News EU/UK", "Europe", "https://news.google.com/rss/search?q=(%22raises%22+OR+%22secures%22)+(%22%E2%82%AC%22+OR+%22%C2%A3%22)+(%22Seed%22+OR+%22Series+A%22+OR+%22Series+B%22)+startup&hl=en-GB&gl=GB&ceid=GB:en"),
    ("Google News APAC/IN", "India", "https://news.google.com/rss/search?q=(%22raises%22+OR+%22secures%22)+(%22Seed%22+OR+%22Series+A%22+OR+%22Series+B%22)+startup+(India+OR+Singapore+OR+Tokyo+OR+Sydney)&hl=en-IN&gl=IN&ceid=IN:en"),
    ("Google News IL/MENA", "Israel", "https://news.google.com/rss/search?q=(%22raises%22+OR+%22secures%22)+(%22Seed%22+OR+%22Series+A%22+OR+%22Series+B%22)+startup+(Israel+OR+%22Tel+Aviv%22+OR+Dubai+OR+Riyadh)&hl=en-US&gl=US&ceid=US:en"),
    ("Google News DeepTech", "", "https://news.google.com/rss/search?q=%22raises%22+(%22AI%22+OR+%22robotics%22+OR+%22biotech%22+OR+%22defense%22)+(%22million%22+OR+%22billion%22)+startup&hl=en-US&gl=US&ceid=US:en"),
    ("Press Wires VC", "", "https://news.google.com/rss/search?q=(site:prnewswire.com+OR+site:businesswire.com+OR+site:globenewswire.com)+%22raises%22+(%22Seed%22+OR+%22Series+A%22+OR+%22Series+B%22)&hl=en-US&gl=US&ceid=US:en"),
]

FUNDING_TITLE_RE = re.compile(
    r"(?P<company>[A-Z][A-Za-z0-9&.\- ]{1,38}?)\s+(?:raises|secures|lands|bags|nabs|closes|nets|announces|snags|scores|locks in)\s+"
    r"(?:a\s+|an\s+|up\s+to\s+|over\s+|nearly\s+)?"
    r"(?P<amount>(?:\$|€|£|US\$|A\$|C\$|S\$)?\d+(?:\.\d+)?\s*(?:[BMK]|million|billion|mn|bn))",
    re.I,
)
STAGE_RE = re.compile(r"\b(Pre-Seed|Preseed|Seed|Series\s+[A-G]\+?|Series\s+[A-G]|Growth|Venture)\b", re.I)

GEO_TEXT_PATTERNS: list[tuple[str, str]] = [
    (r"\b(san francisco|palo alto|mountain view|menlo park|bay area|silicon valley|oakland|san jose|berkeley)\b", "San Francisco, CA"),
    (r"\b(new york|nyc|brooklyn|manhattan)\b", "New York, NY"),
    (r"\b(boston|cambridge, ma|austin|seattle|los angeles|chicago|miami|denver|atlanta|washington, d\.c\.)\b", "United States"),
    (r"\b(london|cambridge, uk|oxford|manchester|edinburgh|uk-based|british)\b", "London, UK"),
    (r"\b(paris|berlin|munich|zurich|stockholm|amsterdam|dublin|madrid|barcelona|milan|helsinki|copenhagen|warsaw|european|french|german|dutch|swedish)\b", "Europe"),
    (r"\b(tel aviv|jerusalem|israel|israeli)\b", "Tel Aviv, Israel"),
    (r"\b(bengaluru|bangalore|mumbai|delhi|gurugram|hyderabad|chennai|pune|india|indian)\b", "Bengaluru, India"),
    (r"\b(singapore|tokyo|seoul|sydney|melbourne|hong kong|japanese|korean|australian)\b", "Singapore"),
    (r"\b(toronto|vancouver|montreal|waterloo|canadian|canada)\b", "Toronto, Canada"),
    (r"\b(sao paulo|são paulo|mexico city|bogota|buenos aires|latam|brazilian|mexican)\b", "São Paulo, Brazil"),
    (r"\b(dubai|abu dhabi|riyadh|cairo|lagos|nairobi|cape town|mena|african)\b", "Dubai, UAE"),
]

SECTOR_KEYWORDS: list[tuple[str, list[str]]] = [
    ("Robotics & Physical AI", ["robot", "robotics", "humanoid", "autonomous", "drone", "physical ai"]),
    ("AI Infrastructure", ["inference", "gpu", "chip", "semiconductor", "compute", "data center", "foundation model", "llm"]),
    ("Defense & Space", ["defense", "defence", "satellite", "aerospace", "space ", "orbit", "military"]),
    ("Bio & Health", ["biotech", "therapeutics", "pharma", "drug discovery", "clinical", "health", "medical", "genomic", "diagnostics"]),
    ("Fintech", ["fintech", "payments", "banking", "stablecoin", "crypto", "insurtech", "lending", "wealth", "treasury"]),
    ("Cybersecurity", ["cybersecurity", "security", "zero trust", "threat", "identity", "fraud"]),
    ("Climate & Industry", ["climate", "energy", "battery", "nuclear", "fusion", "grid", "solar", "carbon", "industrial", "manufacturing"]),
    ("Developer Tools", ["developer", "devtools", "open source", "api ", "code ", "testing", "observability", "database"]),
    ("Commerce & Logistics", ["logistics", "supply chain", "freight", "commerce", "retail", "marketplace"]),
    ("Enterprise SaaS", ["enterprise", "saas", "workflow", "crm", "erp", "hr tech", "legal tech", "b2b"]),
]

FUND_EXCLUSION_RE = re.compile(
    r"\b(fund\s+[ivx\d]+|lp\b|l\.p\.|partners,?\s+l\.p|ventures\s+[ivx\d]+|capital\s+partners|"
    r"investment\s+trust|real\s+estate|reit\b|feeder|offshore|spv\b|series\s+of\s+.*llc|"
    r"holdings\s+llc|opportunity\s+fund|credit\s+fund|income\s+fund)\b",
    re.I,
)


def fetch_bytes(url: str, timeout: int = 9, sec_mode: bool = False) -> bytes:
    ua = (
        "VentureNewsResearch/1.0 (contact@venturenews.fyi)"
        if sec_mode else "VentureNewsBot/1.0 (+https://venturenews.fyi)"
    )
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": ua,
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/html, */*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def clean_html(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))).strip()


def parse_date(raw: str) -> str:
    if not raw:
        return datetime.date.today().isoformat()
    try:
        dt = email.utils.parsedate_to_datetime(raw.strip())
        return dt.date().isoformat()
    except Exception:
        pass
    m = re.search(r"(\d{4}-\d{2}-\d{2})", raw)
    return m.group(1) if m else datetime.date.today().isoformat()


def infer_hq_from_text(text: str, default_region: str = "") -> str:
    low = (text or "").lower()
    for pat, label in GEO_TEXT_PATTERNS:
        if re.search(pat, low, re.I):
            return label
    return default_region


def infer_sector_from_text(text: str) -> str:
    low = (text or "").lower()
    for sector, kws in SECTOR_KEYWORDS:
        if any(k in low for k in kws):
            return sector
    return "AI & Software"


def fetch_company_meta_description(website: str) -> str:
    if not website:
        return ""
    try:
        body = fetch_bytes(website, timeout=6)[:65536].decode("utf-8", errors="ignore")
        for pat in [
            r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']{20,300})["\']',
            r'<meta[^>]+content=["\']([^"\']{20,300})["\'][^>]+name=["\']description["\']',
            r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']{20,300})["\']',
        ]:
            m = re.search(pat, body, re.I)
            if m:
                return clean_html(m.group(1))
    except Exception:
        pass
    return ""


def _fetch_single_funding_feed(feed_tuple: tuple[str, str, str], cutoff: str) -> tuple[str, list[dict], str]:
    source_name, region_hint, url = feed_tuple
    found: list[dict] = []
    try:
        root = ET.fromstring(fetch_bytes(url, timeout=9))
        nodes = root.findall(".//item")
        is_atom = False
        if not nodes:
            nodes = root.findall(".//{http://www.w3.org/2005/Atom}entry")
            is_atom = True
        for node in nodes:
            if is_atom:
                title = clean_html(node.findtext("{http://www.w3.org/2005/Atom}title") or "")
                link_el = node.find("{http://www.w3.org/2005/Atom}link")
                link = (link_el.attrib.get("href") if link_el is not None else "") or ""
                desc = clean_html(
                    node.findtext("{http://www.w3.org/2005/Atom}summary")
                    or node.findtext("{http://www.w3.org/2005/Atom}content")
                    or ""
                )[:600]
                day = parse_date(
                    node.findtext("{http://www.w3.org/2005/Atom}published")
                    or node.findtext("{http://www.w3.org/2005/Atom}updated")
                    or ""
                )
            else:
                title = clean_html(node.findtext("title") or "")
                link = (node.findtext("link") or "").strip()
                desc = clean_html(node.findtext("description") or "")[:600]
                day = parse_date(node.findtext("pubDate") or "")
            if not title or not link.startswith(("http://", "https://")) or day < cutoff:
                continue
            low_t = title.lower()
            if not (
                FUNDING_TITLE_RE.search(title)
                or (
                    any(v in low_t for v in ("raises", "secures", "lands", "closes", "bags", "funding"))
                    and STAGE_RE.search(title + " " + desc)
                )
            ):
                continue
            found.append({
                "title": title,
                "url": link,
                "source": source_name,
                "date": day,
                "excerpt": desc,
                "region_hint": region_hint,
            })
        return source_name, found, ""
    except Exception as exc:
        return source_name, [], str(exc)[:100]


def discover_sec_form_d_rounds(days: int = 7, max_filings: int = 40) -> list[dict]:
    """Harvest US operating-company private equity raises directly from SEC EDGAR
    Form D filings (excluding pooled investment funds / hedge funds / SPVs)."""
    cutoff = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    sec_count = 40 if max_filings <= 40 else (80 if max_filings <= 80 else 100)
    atom_url = f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=D&count={sec_count}&output=atom"
    items: list[dict] = []
    try:
        raw = fetch_bytes(atom_url, timeout=10, sec_mode=True)
        root = ET.fromstring(raw)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        entries = root.findall("a:entry", ns)
        for ent in entries:
            title = (ent.findtext("a:title", "", ns) or "").strip()
            updated = parse_date(ent.findtext("a:updated", "", ns) or "")
            if updated < cutoff or not title.startswith("D - "):
                continue
            issuer = re.sub(r"^D\s*-\s*", "", title)
            issuer = re.sub(r"\s*\(\d+\)\s*\(Filer\)\s*$", "", issuer).strip()
            if not issuer or FUND_EXCLUSION_RE.search(issuer):
                continue
            # Prefer Inc / Corp / Labs / AI / Bio / Robotics operating entities
            if not re.search(r"\b(inc\.?|corp\.?|corporation|labs|ai|bio|therapeutics|robotics|technologies|systems|health|software)\b", issuer, re.I):
                continue
            link_el = ent.find("a:link", ns)
            index_url = link_el.attrib.get("href", "") if link_el is not None else ""
            if not index_url:
                continue
            # Derive primary_doc.xml from the filing index directory
            dir_url = index_url.rsplit("/", 1)[0]
            xml_url = dir_url + "/primary_doc.xml"
            try:
                doc_xml = fetch_bytes(xml_url, timeout=7, sec_mode=True)
                doc = ET.fromstring(doc_xml)
                ind_grp = (doc.findtext(".//industryGroupType") or "").strip()
                if "pooled investment" in ind_grp.lower() or "real estate" in ind_grp.lower() or "banking" in ind_grp.lower():
                    continue
                if doc.findtext(".//isEquityType", "").lower() != "true":
                    continue
                amt_sold = float(doc.findtext(".//totalAmountSold") or 0)
                amt_off = float(doc.findtext(".//totalOfferingAmount") or 0)
                amt = amt_sold if amt_sold >= 500_000 else amt_off
                if amt < 1_000_000 or amt > 5_000_000_000:
                    continue
                city = (doc.findtext(".//primaryIssuer/issuerAddress/city") or "").strip().title()
                state = (doc.findtext(".//primaryIssuer/issuerAddress/stateOrCountry") or "").strip().upper()
                hq = f"{city}, {state}" if city and state else (state or "United States")
                stage = "Seed" if amt < 10_000_000 else ("Series A" if amt < 35_000_000 else ("Series B" if amt < 100_000_000 else "Growth"))
                clean_name = re.sub(r",?\s+(Inc\.?|Corp\.?|Corporation)$", "", issuer, flags=re.I).strip()
                amt_str = vs.fmt_usd_clean(amt)
                items.append({
                    "title": f"{clean_name} files SEC Form D for {amt_str} equity raise",
                    "url": index_url,
                    "source": "SEC Form D",
                    "date": updated,
                    "excerpt": f"SEC EDGAR Form D equity filing by {issuer} ({ind_grp or 'Technology'}) in {hq}. Total sold: {amt_str}.",
                    "region_hint": hq,
                    "edgar_structured": {
                        "company": clean_name,
                        "hq": hq,
                        "amount_usd": amt,
                        "stage": stage,
                        "sector": infer_sector_from_text(issuer + " " + ind_grp),
                    },
                })
            except Exception:
                continue
    except Exception as exc:
        print(f"[funding-discovery] SEC Form D skipped: {exc}", file=sys.stderr)
    return items


def discover_raw_funding_items(days: int, include_edgar: bool = False) -> tuple[list[dict], dict]:
    cutoff = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    items: list[dict] = []
    seen_urls: set[str] = set()
    feed_stats = {"feeds_total": len(FUNDING_FEEDS), "feeds_ok": 0, "feeds_failed": 0, "by_source": {}}

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        futs = [pool.submit(_fetch_single_funding_feed, f, cutoff) for f in FUNDING_FEEDS]
        for fut in concurrent.futures.as_completed(futs):
            src_name, found, err = fut.result()
            if err:
                feed_stats["feeds_failed"] += 1
                print(f"[funding-discovery] skipped {src_name}: {err}", file=sys.stderr)
            else:
                feed_stats["feeds_ok"] += 1
                if found:
                    feed_stats["by_source"][src_name] = len(found)
                for row in found:
                    key = row["url"].lower()
                    if key in seen_urls:
                        continue
                    seen_urls.add(key)
                    items.append(row)

    if include_edgar:
        edgar_items = discover_sec_form_d_rounds(days=days)
        if edgar_items:
            feed_stats["by_source"]["SEC Form D"] = len(edgar_items)
            for row in edgar_items:
                if row["url"].lower() not in seen_urls:
                    seen_urls.add(row["url"].lower())
                    items.append(row)

    items.sort(key=lambda x: x["date"], reverse=True)
    return items, feed_stats


def _llm_extract_batch(batch: list[dict]) -> list[dict]:
    gemini_key = os.environ.get("GEMINI_API_KEY")
    openai_key = os.environ.get("OPENAI_API_KEY")
    if not (gemini_key or openai_key) or not batch:
        return []

    prompt = (
        "You are a venture capital research analyst for Venture News (venturenews.fyi). "
        "From these funding headlines and excerpts, extract EVERY verified startup funding round. "
        "Merge duplicates when multiple articles cover the same company's round. "
        "For each round, extract or infer: company name, official website domain (e.g. 'stripe.com'), "
        "concise 1-sentence company description, sector (e.g. 'AI Infrastructure', 'Fintech', 'Robotics & Physical AI', "
        "'Developer Tools', 'Defense & Space', 'Bio & Health', 'Climate & Industry', 'Cybersecurity', 'Enterprise SaaS'), "
        "hq (city and country/state, e.g. 'San Francisco, CA', 'London, UK', 'Bengaluru, India', 'Paris, France', 'Tel Aviv, Israel'), "
        "announced_date (YYYY-MM-DD), amount_usd (number in USD or null), stage "
        "('Pre-Seed'|'Seed'|'Series A'|'Series B'|'Series C'|'Series D+'|'Growth'), valuation_display (if mentioned), "
        "lead_investors (array of strings), investors (array of strings), founders (array of {name, role}), "
        "summary (1 concise sentence about the round), and news_url (from input). "
        'Return ONLY JSON: {"rounds":[...]}\n\n'
        + json.dumps(batch)
    )
    if gemini_key:
        model = os.environ.get("VENTURE_LLM_MODEL", "gemini-2.5-flash-lite")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
        payload = json.dumps({
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
        }).encode("utf-8")
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=35) as r:
            text = json.loads(r.read())["candidates"][0]["content"]["parts"][0]["text"]
    else:
        model = os.environ.get("VENTURE_LLM_MODEL", "gpt-4o-mini")
        payload = json.dumps({
            "model": model,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1,
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=payload,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {openai_key}"},
        )
        with urllib.request.urlopen(req, timeout=35) as r:
            text = json.loads(r.read())["choices"][0]["message"]["content"]

    parsed = json.loads(text)
    out = []
    by_url = {r["url"]: r for r in batch}
    for rd in parsed.get("rounds", []):
        news_url = rd.get("news_url") or ""
        src = by_url.get(news_url, {})
        domain = vs.normalize_domain(rd.get("domain") or rd.get("website") or "")
        website = rd.get("website") or (f"https://{domain}" if domain else "")
        desc = (rd.get("description") or "").strip()
        if not desc and website:
            desc = fetch_company_meta_description(website)
        rd["domain"] = domain
        rd["website"] = website
        rd["description"] = desc
        if not rd.get("hq") and src.get("region_hint"):
            rd["hq"] = src["region_hint"]
        rd["news_links"] = [
            {
                "title": src.get("title") or f"{rd.get('company')} raises {vs.fmt_usd_clean(rd.get('amount_usd'))}",
                "url": news_url,
                "source": src.get("source") or vs.normalize_domain(news_url),
                "date": rd.get("announced_date") or src.get("date") or datetime.date.today().isoformat(),
            }
        ] if news_url else []
        out.append(rd)
    return out


def llm_extract_rounds(raw_items: list[dict], max_items: int = 180) -> list[dict] | None:
    if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENAI_API_KEY")) or not raw_items:
        return None
    capped = raw_items[:max_items]
    batches = [capped[i:i + 35] for i in range(0, len(capped), 35)]
    out: list[dict] = []
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(batches))) as pool:
            for res in pool.map(_llm_extract_batch, batches):
                out.extend(res)
        return out or None
    except Exception as exc:
        print(f"[funding-discovery] LLM batch extraction fallback: {exc}", file=sys.stderr)
        return None


def heuristic_extract_rounds(raw_items: list[dict]) -> list[dict]:
    out = []
    for item in raw_items:
        if item.get("edgar_structured"):
            es = item["edgar_structured"]
            out.append({
                "company": es["company"],
                "domain": "",
                "website": "",
                "description": item["excerpt"][:200],
                "sector": es["sector"],
                "hq": es["hq"],
                "announced_date": item["date"],
                "amount_usd": es["amount_usd"],
                "stage": es["stage"],
                "lead_investors": [],
                "investors": [],
                "founders": [],
                "summary": item["title"],
                "news_links": [{"title": item["title"], "url": item["url"], "source": item["source"], "date": item["date"]}],
                "source": item["source"],
            })
            continue
        m = FUNDING_TITLE_RE.search(item["title"])
        if not m:
            continue
        company = m.group("company").strip(" :-–—\"'“”")
        company = re.sub(r"^(?:Exclusive|Breaking|Report|Startup|AI Startup|Biotech|Fintech)[:\s]+", "", company, flags=re.I).strip()
        if len(company.split()) > 4 or len(company) < 2:
            continue
        amt_usd = vs.parse_amount_usd(m.group("amount"))
        combo = item["title"] + " " + item["excerpt"]
        stage_m = STAGE_RE.search(combo)
        stage = stage_m.group(1).title().replace("Pre-Seed", "Pre-Seed") if stage_m else "Seed"
        lead_m = re.search(r"led by ([A-Z][A-Za-z0-9&.\- ]{2,40}?)(?:,| with| and|\.| to )", item["excerpt"])
        leads = [lead_m.group(1).strip()] if lead_m else []
        hq = infer_hq_from_text(combo, item.get("region_hint") or "")
        sector = infer_sector_from_text(combo)
        out.append({
            "company": company,
            "domain": "",
            "website": "",
            "description": item["excerpt"][:200],
            "sector": sector,
            "hq": hq,
            "announced_date": item["date"],
            "amount_usd": amt_usd,
            "stage": stage,
            "lead_investors": leads,
            "investors": leads,
            "founders": [],
            "summary": item["title"],
            "news_links": [{"title": item["title"], "url": item["url"], "source": item["source"], "date": item["date"]}],
            "source": item["source"],
        })
    return out


def merge_duplicate_rounds(rounds: list[dict]) -> list[dict]:
    """Merge multi-outlet coverage of the same startup funding round into one
    enriched round carrying all press links and richest metadata."""
    merged: dict[str, dict] = {}
    for r in rounds:
        slug = vs.slugify(r.get("company") or "")
        if not slug:
            continue
        stage_g = vs.stage_group(r.get("stage") or "Seed")
        key = f"{slug}:{stage_g}"
        if key not in merged:
            merged[key] = dict(r)
            merged[key]["news_links"] = list(r.get("news_links") or [])
            continue
        cur = merged[key]
        # Merge richer fields
        if (not cur.get("amount_usd")) and r.get("amount_usd"):
            cur["amount_usd"] = r["amount_usd"]
        if (not cur.get("hq")) and r.get("hq"):
            cur["hq"] = r["hq"]
        if (not cur.get("domain")) and r.get("domain"):
            cur["domain"] = r["domain"]
            cur["website"] = r.get("website") or cur.get("website") or ""
        if len(r.get("description") or "") > len(cur.get("description") or ""):
            cur["description"] = r["description"]
        if cur.get("sector") in ("", "AI & Software") and r.get("sector") not in ("", "AI & Software"):
            cur["sector"] = r["sector"]
        for inv in (r.get("lead_investors") or []):
            if inv not in cur.setdefault("lead_investors", []):
                cur["lead_investors"].append(inv)
        for inv in (r.get("investors") or []):
            if inv not in cur.setdefault("investors", []):
                cur["investors"].append(inv)
        existing_urls = {nl.get("url", "").lower() for nl in cur["news_links"]}
        for nl in (r.get("news_links") or []):
            if nl.get("url", "").lower() not in existing_urls:
                cur["news_links"].append(nl)
                existing_urls.add(nl.get("url", "").lower())
    return list(merged.values())


def main():
    parser = argparse.ArgumentParser(description="Discover and enrich wide-coverage global startup funding rounds")
    parser.add_argument("--days", type=int, default=7, help="Lookback window in days")
    parser.add_argument("--llm", action="store_true", help="Use batched LLM enrichment when API key is present")
    parser.add_argument("--edgar", action="store_true", help="Include SEC EDGAR Form D primary US equity filings")
    parser.add_argument("--save-db", action="store_true", help="Upsert extracted rounds into venture.sqlite3")
    parser.add_argument("--site-url", default=os.environ.get("SITE_URL", "http://127.0.0.1:8081"), help="Live site URL for already-submitted URL dedup")
    parser.add_argument("--stories-out", help="Write Sharc backlog JSON for funding stories")
    parser.add_argument("--rounds-out", help="Write structured rounds JSON")
    args = parser.parse_args()

    from deep_research_lib import is_duplicate_candidate, load_existing_corpus, remember_candidate

    repo_root = Path(__file__).resolve().parent.parent
    existing_corpus = load_existing_corpus(site_url=args.site_url, repo_root=repo_root)

    raw, feed_stats = discover_raw_funding_items(args.days, include_edgar=args.edgar)
    print(
        f"[funding-discovery] scanned {feed_stats['feeds_ok']}/{feed_stats['feeds_total']} feeds -> {len(raw)} raw items",
        file=sys.stderr,
    )
    extracted = (llm_extract_rounds(raw) if args.llm else None) or heuristic_extract_rounds(raw)
    rounds = merge_duplicate_rounds(extracted)
    print(f"[funding-discovery] merged into {len(rounds)} unique funding rounds", file=sys.stderr)

    if args.save_db and rounds:
        res = vs.import_rounds_list(rounds)
        print(f"Upserted {res['imported']} funding rounds into SQLite", file=sys.stderr)

    if args.rounds_out:
        Path(args.rounds_out).write_text(json.dumps(rounds, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    stories = []
    for r in rounds:
        links = r.get("news_links") or []
        if not links:
            continue
        slug = vs.slugify(r.get("company") or "")
        amt = vs.fmt_usd_clean(r.get("amount_usd"))
        stage = r.get("stage") or "Seed"
        title = links[0].get("title") or f"{r.get('company')} raises {amt} {stage}"
        url = links[0]["url"]
        candidate = {"title": title, "url": url}
        if is_duplicate_candidate(candidate, existing_corpus):
            continue
        remember_candidate(candidate, existing_corpus)
        region = vs.normalize_region(r.get("hq") or "")
        geo_tag = f"geo:{vs.region_slug(region)}" if region else ""
        tags = [t for t in ["funding", vs.stage_group(stage), geo_tag] if t]
        stories.append({
            "title": title,
            "url": url,
            "source": links[0].get("source") or r.get("source") or "Funding",
            "symbols": [slug.upper()],
            "tags": tags,
        })

    if args.stories_out:
        Path(args.stories_out).write_text(json.dumps(stories, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Wrote {len(stories)} new funding stories (wide coverage, deduped) to {args.stories_out}", file=sys.stderr)
    elif not args.rounds_out:
        print(json.dumps({"feed_stats": feed_stats, "rounds_count": len(rounds), "stories_count": len(stories), "rounds": rounds[:10]}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
