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

FUNDING_VERB_RE = re.compile(
    r"\b(?:raises|secures|lands|bags|nabs|closes|nets|announces|snags|scores|locks in|hauls in|pulls in|picks up)\s+"
    r"(?:a\s+|an\s+|up\s+to\s+|over\s+|nearly\s+|around\s+|about\s+)?"
    r"(?P<amount>(?:\$|€|£|US\$|A\$|C\$|S\$)\s*\d+(?:\.\d+)?\s*(?:[BMK]\b|million\b|billion\b|mn\b|bn\b))",
    re.I,
)
FUNDING_TITLE_RE = FUNDING_VERB_RE
STAGE_RE = re.compile(r"\b(Pre-Seed|Preseed|Seed|Series\s+[A-G]\+?|Series\s+[A-G]|Growth)\b", re.I)

NON_STARTUP_ENTITY_RE = re.compile(
    r"\b(sequoia|andreessen horowitz|a16z|lightspeed|benchmark|accel|index ventures|"
    r"general catalyst|founders fund|khosla|thrive capital|insight partners|coatue|"
    r"tiger global|softbank|cyberstarts|plural|balderton|atomico|point nine|northzone|"
    r"vodafone|telekom|at&t|verizon|comcast|telefonica|orange s\.a|t-mobile|"
    r"microsoft|google|alphabet|apple|amazon|meta|nvidia|oracle|ibm|intel|samsung|"
    r"shell|bp\b|exxon|chevron|jpmorgan|goldman sachs|morgan stanley|blackrock|blackstone|kkr|apollo|carlyle)\b",
    re.I,
)

NON_STARTUP_DEAL_RE = re.compile(
    r"\b(across\s+(?:two|three|four|\d+)\s+funds?|new\s+(?:venture\s+|flagship\s+|seed\s+|growth\s+)?fund|"
    r"closes?\s+(?:its\s+|a\s+|new\s+)?(?:flagship\s+|venture\s+|debut\s+|oversubscribed\s+)?fund|"
    r"fund\s+[ivx\d]+\b|venture\s+fund|flagship\s+fund|credit\s+fund|opportunity\s+fund|debt\s+fund|"
    r"debt\s+facility|credit\s+facility|revolving\s+credit|bond\s+offering|notes\s+offering|convertible\s+notes|"
    r"securitization|refinancing|syndicated\s+loan|ipo\b|spac\b|acquires\b|acquisition\b|buyout\b|"
    r"merger\b|private\s+equity\s+fund|sovereign\s+wealth|government\s+grant|state\s+grant)\b",
    re.I,
)

GENERIC_NON_COMPANY_WORDS = {
    "ai", "startup", "startups", "company", "companies", "firm", "firms", "fund", "funds",
    "unicorn", "giant", "maker", "builder", "creator", "platform", "app", "tech", "fintech",
    "biotech", "healthtech", "deeptech", "cleantech", "cybersecurity", "security", "robotics",
    "robot", "software", "hardware", "cloud", "enterprise", "saas", "crypto", "web3",
    "former", "ex", "legend", "scientist", "chief", "ceo", "founder", "founders", "investor",
    "investors", "backer", "backers", "billionaire", "exec", "executive", "veteran", "alumni",
    "rival", "competitor", "challenger", "leader", "pioneer", "developer", "researcher",
    "american", "us", "uk", "british", "european", "french", "german", "dutch", "swedish",
    "israeli", "indian", "chinese", "japanese", "korean", "canadian", "australian", "african",
    "london", "paris", "berlin", "nyc", "silicon", "valley", "bay", "area", "this", "that",
    "the", "new", "stealth", "backed", "based", "led", "s", "report", "exclusive", "breaking",
}

DESCRIPTOR_PREFIX_RE = re.compile(
    r"^(?:"
    r"(?:exclusive|breaking|report|scoop|update)[:\s—–\-]+|"
    r"(?:(?:ex|former)[\s\-]+[A-Za-z0-9&.\-]+\s+){1,4}|"
    r"(?:[A-Z][a-z]+[\-\s]+(?:based|backed|founded|born|led)\s+)|"
    r"(?:(?:ai|tech|fintech|biotech|healthtech|deeptech|climate|crypto|cybersecurity|security|robotics|robot|defense|space|energy|cloud|enterprise|saas|developer|consumer|french|german|british|uk|us|israeli|indian|european|dutch|swedish|nordic|african|singaporean|japanese|korean|canadian|stealth|y\s+combinator|yc)\s+)+"
    r"(?:startup|company|unicorn|maker|builder|firm|platform|developer|lab|labs|giant|challenger|rival|pioneer|backer)\s+"
    r")+",
    re.I,
)

PUBLISHER_TAIL_RE = re.compile(
    r"\s*(?:\||—|–|-)\s*(?:TechCrunch|Crunchbase News|FinSMEs|SiliconANGLE|Pulse 2\.0|TechFundingNews|"
    r"AlleyWatch|GeekWire|EU-Startups|Tech\.eu|Sifted|UKTN|Silicon Canals|ArcticStartup|CTech|"
    r"TechCabal|Wamda|Inc42|Entrackr|YourStory|Tech in Asia|StartupDaily|BetaKit|LatamList|"
    r"Fierce Biotech|The Robot Report|Bloomberg|Reuters|CNBC|Financial Times|Forbes|Fortune|"
    r"Business Wire|PR Newswire|GlobeNewswire|Yahoo Finance|MSN|Axios|The Information)\s*$",
    re.I,
)

SECTOR_TAG_MAP = {
    "AI Infrastructure": "ai-infra",
    "Robotics & Physical AI": "robotics",
    "Defense & Space": "defense",
    "Bio & Health": "biotech",
    "Fintech": "fintech",
    "Cybersecurity": "cybersecurity",
    "Climate & Industry": "climate",
    "Developer Tools": "dev-tools",
    "Commerce & Logistics": "commerce",
    "Enterprise SaaS": "saas",
    "AI & Software": "ai-agents",
}

DEDUP_STOPWORDS = {
    "raises", "raise", "secures", "secure", "lands", "bags", "closes", "announces", "funding",
    "round", "seed", "series", "growth", "million", "billion", "startup", "company", "capital",
    "ventures", "venture", "investors", "investor", "led", "with", "from", "for", "and", "the",
    "new", "its", "their", "into", "over", "more", "than", "after", "build", "scale", "expand",
    "develop", "platform", "tech", "software", "global", "first", "next", "backed", "based",
}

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


def strip_publisher_tail(text: str) -> str:
    s = (text or "").strip()
    prev = None
    while prev != s:
        prev = s
        s = PUBLISHER_TAIL_RE.sub("", s).strip()
    return s


def is_valid_company_name(name: str) -> bool:
    s = (name or "").strip(" :-–—\"'“”’.,;")
    if not s or len(s) < 2 or len(s) > 42:
        return False
    # Reject possessive remnants or preposition/adverb lead-ins ("s AI startup", "with Cincinnati ties", "Just months old")
    if re.match(r"^(?:['’]?s\b|and\b|the\b|a\b|an\b|to\b|for\b|in\b|of\b|how\b|why\b|after\b|amid\b|with\b|from\b|just\b|over\b|under\b|near\b|by\b|on\b|at\b|this\b|that\b)", s, re.I):
        return False
    if NON_STARTUP_ENTITY_RE.search(s):
        return False
    raw_words = s.split()
    words = [re.sub(r"[^a-z0-9]", "", w.lower()) for w in raw_words]
    words = [w for w in words if w]
    if not words or len(words) > 4:
        return False
    # Reject phrases with lowercase descriptive nouns ("Just months old", "with Cincinnati ties")
    if any(w[0].islower() and w.lower() not in ("of", "and", "de", "la", "le", "van", "von", "for", "in", "by", "on", "to", "ai", "io") and len(w) >= 3 for w in raw_words[1:]):
        return False
    # Reject if ALL words are generic descriptors ("AI company", "AI startup", "Former Chief Scientist")
    if all(w in GENERIC_NON_COMPANY_WORDS for w in words):
        return False
    bad_role_words = {
        "legend", "scientist", "chief", "former", "backer", "unicorn", "maker", "chipmaker",
        "planner", "provider", "billionaire", "exec", "veteran", "rival", "startup", "company",
        "months", "years", "days", "ties", "holdings",
    }
    if any(w in bad_role_words for w in words):
        return False
    return True


NATIONALITY_PREFIX_RE = re.compile(
    r"^(?:(?:slovenian|belgian|danish|finnish|swiss|irish|spanish|italian|polish|estonian|czech|"
    r"austrian|australian|singaporean|taiwanese|brazilian|mexican|nigerian|kenyan|egyptian|emirati|"
    r"saudi|israeli|french|german|british|dutch|swedish|norwegian|nordic|european|indian|japanese|"
    r"korean|canadian|american|uk|us|online|stealth)\s+)+",
    re.I,
)


def extract_company_name(title: str, excerpt: str = "") -> str:
    """Cleanly extract the canonical startup name from a funding headline/excerpt."""
    clean_t = strip_publisher_tail(title)
    m = FUNDING_VERB_RE.search(clean_t)
    if not m:
        return ""
    left = clean_t[:m.start()].strip(" :-–—\"'“”’|,")
    if ":" in left:
        left = left.rsplit(":", 1)[-1].strip()
    # Handle comma clauses: "Just months old, Israeli AI startup Ora" -> take AFTER comma,
    # whereas "Genesis, a French robot maker" -> take BEFORE comma.
    if "," in left:
        before_c, after_c = left.rsplit(",", 1)
        after_c = after_c.strip()
        if after_c and not re.match(r"^(?:a\b|an\b|the\b|which\b|whose\b|backed\b|based\b|led\b|founded\b)", after_c, re.I):
            left = after_c
        else:
            left = before_c.strip()
    # Handle possessive lead-ins ("Jeff Dean's Discovery Loop", "Google's AI startup Discovery Loop")
    poss = re.search(r"['’]s\s+(.+)$", left)
    if poss:
        after_poss = poss.group(1).strip()
        after_poss = DESCRIPTOR_PREFIX_RE.sub("", after_poss).strip(" :-–—\"'“”’.,")
        after_poss = NATIONALITY_PREFIX_RE.sub("", after_poss).strip()
        if is_valid_company_name(after_poss):
            return after_poss
        ex_m = re.match(r"^(?:[A-Z][A-Za-z0-9&.\-]+(?:\s+[A-Z][A-Za-z0-9&.\-]+){0,2})(?=,?\s+(?:Inc\.?|a\s+startup|an?\s+AI|raises|secures|has\s+raised))", strip_publisher_tail(excerpt))
        if ex_m:
            cand = re.sub(r",?\s+Inc\.?$", "", ex_m.group(0)).strip()
            if is_valid_company_name(cand):
                return cand
        return ""
    cand = DESCRIPTOR_PREFIX_RE.sub("", left).strip(" :-–—\"'“”’.,")
    cand = NATIONALITY_PREFIX_RE.sub("", cand).strip(" :-–—\"'“”’.,")
    # If lowercase descriptor words precede a trailing Title-Case brand ("Israeli chipmaker Altair", "Online estate planner Safewill"), extract the trailing proper name
    tail_proper = re.search(r"(?:^|\s)[a-z]{3,}\s+([A-Z][A-Za-z0-9&.\-]+(?:\s+[A-Z][A-Za-z0-9&.\-]+)?)$", cand)
    if tail_proper and is_valid_company_name(tail_proper.group(1)):
        cand = tail_proper.group(1).strip()
    cand = re.sub(r",?\s+(?:Inc\.?|Corp\.?|Ltd\.?|LLC)$", "", cand, flags=re.I).strip()
    if is_valid_company_name(cand):
        return cand
    tail_m = re.search(r"(?:startup|company|unicorn|maker|chipmaker|planner|platform|firm)\s+([A-Z][A-Za-z0-9.\-]+(?:\s+[A-Z][A-Za-z0-9.\-]+)?)$", left)
    if tail_m and is_valid_company_name(tail_m.group(1)):
        return tail_m.group(1).strip()
    return ""


def is_non_startup_deal(title: str, excerpt: str = "") -> bool:
    combo = f"{title} {excerpt}"
    if NON_STARTUP_DEAL_RE.search(combo):
        return True
    if FUND_EXCLUSION_RE.search(title):
        return True
    return False


def infer_round_stage(title: str, excerpt: str, amount_usd: float | None) -> str:
    """Detect stage strictly for THIS round; never default $500M+ deals to Seed."""
    t_match = STAGE_RE.search(title or "")
    if t_match:
        raw_st = t_match.group(1)
        st = "Pre-Seed" if "pre" in raw_st.lower() else ("Series " + raw_st.split()[-1].upper() if raw_st.lower().startswith("series") else raw_st.title())
        return st
    # Only read stage from excerpt if adjacent to the current raise phrase (not "since its seed round")
    ex = excerpt or ""
    near_m = re.search(
        r"(?:raises|secures|lands|closes|announces|in\s+(?:a|an))\s+[^.;]{0,55}?\b(Pre-Seed|Preseed|Seed|Series\s+[A-G]\+?|Series\s+[A-G]|Growth)\b",
        ex,
        re.I,
    )
    if near_m:
        raw_st = near_m.group(1)
        st = "Pre-Seed" if "pre" in raw_st.lower() else ("Series " + raw_st.split()[-1].upper() if raw_st.lower().startswith("series") else raw_st.title())
        # Guard against mismatched huge deals getting labelled Seed from noisy excerpts
        if not (st.lower() in ("seed", "pre-seed") and amount_usd and amount_usd >= 150_000_000):
            return st
    if amount_usd is not None:
        if amount_usd < 10_000_000:
            return "Seed"
        if amount_usd < 30_000_000:
            return "Series A"
        if amount_usd < 80_000_000:
            return "Series B"
        if amount_usd < 200_000_000:
            return "Series C"
        return "Growth"
    return "Seed"


def probe_company_website(company: str) -> tuple[str, str, str]:
    """Best-effort fast probe of official website & meta description when LLM key is absent."""
    slug = vs.slugify(company)
    compact = re.sub(r"[^a-z0-9]", "", company.lower())
    if not compact or len(compact) < 3 or len(compact) > 24:
        return "", "", ""
    tokens = [w for w in re.split(r"[^a-z0-9]+", company.lower()) if len(w) >= 3]
    candidates = []
    for base in dict.fromkeys([compact, slug]):
        if base:
            for tld in (".com", ".ai", ".io"):
                candidates.append(f"{base}{tld}")
    for dom in candidates[:4]:
        url = f"https://{dom}"
        try:
            body = fetch_bytes(url, timeout=3)[:40000].decode("utf-8", errors="ignore")
            tm = re.search(r"<title[^>]*>(.*?)</title>", body, re.I | re.S)
            page_title = clean_html(tm.group(1)) if tm else ""
            low_pt = page_title.lower()
            if not page_title or not any(tok in low_pt for tok in tokens):
                continue
            desc = ""
            for pat in [
                r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']{20,260})["\']',
                r'<meta[^>]+content=["\']([^"\']{20,260})["\'][^>]+name=["\']description["\']',
                r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']{20,260})["\']',
            ]:
                dm = re.search(pat, body, re.I)
                if dm:
                    desc = clean_html(dm.group(1))
                    break
            return dom, url, desc
        except Exception:
            continue
    return "", "", ""


def enrich_missing_websites(rounds: list[dict], max_probes: int = 25) -> None:
    targets = [r for r in rounds if not r.get("domain") and not r.get("website")][:max_probes]
    if not targets:
        return
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futs = {pool.submit(probe_company_website, r["company"]): r for r in targets}
        for fut in concurrent.futures.as_completed(futs):
            r = futs[fut]
            try:
                dom, web, desc = fut.result()
                if dom:
                    r["domain"] = dom
                    r["website"] = web
                    if desc and len(desc) >= 24:
                        r["description"] = desc[:220]
            except Exception:
                pass


def clean_round_description(company: str, title: str, excerpt: str, sector: str, hq: str) -> str:
    """Never show raw publisher-suffixed headlines as a company description."""
    ex = strip_publisher_tail(excerpt or "")
    t_clean = strip_publisher_tail(title or "")
    # If excerpt is just a repeat of the Google News headline, craft a clean crisp summary instead
    if not ex or ex.lower().startswith(t_clean[:35].lower()) or len(ex) < 28:
        loc = f" based in {hq}" if hq else ""
        return f"{company} is a {sector} startup{loc}."
    return ex[:200]


def heuristic_extract_rounds(raw_items: list[dict]) -> list[dict]:
    out = []
    for item in raw_items:
        if item.get("edgar_structured"):
            es = item["edgar_structured"]
            if not is_valid_company_name(es["company"]):
                continue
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
        clean_title = strip_publisher_tail(item["title"])
        if is_non_startup_deal(clean_title, item.get("excerpt") or ""):
            continue
        m = FUNDING_VERB_RE.search(clean_title)
        if not m:
            continue
        company = extract_company_name(clean_title, item.get("excerpt") or "")
        if not company or not is_valid_company_name(company):
            continue
        amt_usd = vs.parse_amount_usd(m.group("amount"))
        if not amt_usd or amt_usd < 250_000 or amt_usd > 5_000_000_000:
            continue
        combo = clean_title + " " + (item.get("excerpt") or "")
        stage = infer_round_stage(clean_title, item.get("excerpt") or "", amt_usd)
        lead_m = re.search(r"led by ([A-Z][A-Za-z0-9&.\- ]{2,40}?)(?:,| with| and|\.| to |$)", item.get("excerpt") or "")
        leads = [lead_m.group(1).strip()] if lead_m else []
        hq = infer_hq_from_text(combo, item.get("region_hint") or "")
        sector = infer_sector_from_text(combo)
        desc = clean_round_description(company, clean_title, item.get("excerpt") or "", sector, hq)
        out.append({
            "company": company,
            "domain": "",
            "website": "",
            "description": desc,
            "sector": sector,
            "hq": hq,
            "announced_date": item["date"],
            "amount_usd": amt_usd,
            "stage": stage,
            "lead_investors": leads,
            "investors": leads,
            "founders": [],
            "summary": clean_title,
            "news_links": [{"title": clean_title, "url": item["url"], "source": item["source"], "date": item["date"]}],
            "source": item["source"],
        })
    return out


def _round_entity_tokens(r: dict) -> set[str]:
    blob = " ".join([
        r.get("company") or "",
        r.get("summary") or "",
        r.get("description") or "",
        " ".join(nl.get("title") or "" for nl in (r.get("news_links") or [])),
    ]).lower()
    toks = {t for t in re.findall(r"[a-z0-9]{4,}", blob) if t not in DEDUP_STOPWORDS}
    return toks


def _brand_stem(slug: str) -> str:
    parts = [p for p in (slug or "").split("-") if p and p not in ("ai", "io", "hq", "inc", "labs", "tech", "technologies", "security", "bio", "health", "robotics", "systems")]
    return parts[0] if parts else (slug or "")


def _days_between(d1: str, d2: str) -> int:
    try:
        return abs((datetime.date.fromisoformat((d1 or "")[:10]) - datetime.date.fromisoformat((d2 or "")[:10])).days)
    except Exception:
        return 999


def _rounds_same_event(a: dict, b: dict) -> bool:
    sa, sb = vs.slugify(a.get("company") or ""), vs.slugify(b.get("company") or "")
    if not sa or not sb:
        return False
    # 1. Exact slug match within 45 days (one round per company in a 45-day window)
    if sa == sb and _days_between(a.get("announced_date"), b.get("announced_date")) <= 45:
        return True
    # 2. Brand-stem match ("genesis" <-> "genesis-ai", "aikido" <-> "aikido-security") within 30 days
    stem_a, stem_b = _brand_stem(sa), _brand_stem(sb)
    if len(stem_a) >= 4 and (stem_a == stem_b or sa.startswith(sb + "-") or sb.startswith(sa + "-")) and _days_between(a.get("announced_date"), b.get("announced_date")) <= 30:
        return True
    # 3. Same amount (+-12%) within +-10 days ONLY when one company's actual name appears
    #    in the other's headline/excerpt (prevents merging two unrelated startups in the same city/amount)
    amt_a, amt_b = a.get("amount_usd"), b.get("amount_usd")
    if amt_a and amt_b and _days_between(a.get("announced_date"), b.get("announced_date")) <= 10:
        hi = max(float(amt_a), float(amt_b))
        if hi > 0 and abs(float(amt_a) - float(amt_b)) / hi <= 0.12:
            name_a = (a.get("company") or "").strip().lower()
            name_b = (b.get("company") or "").strip().lower()
            blob_a = " ".join([a.get("summary") or "", a.get("description") or ""]).lower()
            blob_b = " ".join([b.get("summary") or "", b.get("description") or ""]).lower()
            if (len(name_a) >= 4 and re.search(rf"\b{re.escape(name_a)}\b", blob_b)) or (
                len(name_b) >= 4 and re.search(rf"\b{re.escape(name_b)}\b", blob_a)
            ):
                return True
    return False


def _prefer_clean_name(cur_name: str, new_name: str) -> str:
    if not new_name or not is_valid_company_name(new_name):
        return cur_name
    if not cur_name or not is_valid_company_name(cur_name):
        return new_name
    # Prefer the cleaner, more concise canonical company name (e.g. "Discovery Loop" over longer phrasing)
    return new_name if len(new_name.split()) < len(cur_name.split()) or (len(new_name.split()) == len(cur_name.split()) and len(new_name) < len(cur_name)) else cur_name


def merge_duplicate_rounds(rounds: list[dict]) -> list[dict]:
    """Merge multi-outlet coverage of the same startup funding round into one
    enriched round carrying all press links and richest metadata."""
    merged: list[dict] = []
    for r in rounds:
        if not is_valid_company_name(r.get("company") or ""):
            continue
        if is_non_startup_deal(r.get("summary") or "", r.get("description") or ""):
            continue
        target = None
        for cur in merged:
            if _rounds_same_event(cur, r):
                target = cur
                break
        if target is None:
            copy_r = dict(r)
            copy_r["news_links"] = list(r.get("news_links") or [])
            merged.append(copy_r)
            continue
        cur = target
        cur["company"] = _prefer_clean_name(cur.get("company") or "", r.get("company") or "")
        if (not cur.get("amount_usd")) and r.get("amount_usd"):
            cur["amount_usd"] = r["amount_usd"]
        if (not cur.get("hq")) and r.get("hq"):
            cur["hq"] = r["hq"]
        if (not cur.get("domain")) and r.get("domain"):
            cur["domain"] = r["domain"]
            cur["website"] = r.get("website") or cur.get("website") or ""
        if len(r.get("description") or "") > len(cur.get("description") or "") and "is a " not in (r.get("description") or ""):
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
        # Keep direct publisher links before Google News redirect wrappers
        cur["news_links"].sort(key=lambda nl: (1 if "news.google.com" in (nl.get("url") or "").lower() else 0, nl.get("date") or ""))
    return merged


def main():
    parser = argparse.ArgumentParser(description="Discover and enrich wide-coverage global startup funding rounds")
    parser.add_argument("--days", type=int, default=7, help="Lookback window in days")
    parser.add_argument("--llm", action="store_true", help="Use batched LLM enrichment when API key is present")
    parser.add_argument("--edgar", action="store_true", help="Include SEC EDGAR Form D primary US equity filings")
    parser.add_argument("--save-db", action="store_true", help="Upsert extracted rounds into venture.sqlite3")
    parser.add_argument("--site-url", default=os.environ.get("SITE_URL", "http://127.0.0.1:8081"), help="Live site URL for already-submitted URL dedup")
    parser.add_argument("--stories-out", help="Write Sharc backlog JSON for funding stories")
    parser.add_argument("--max-stories", type=int, default=18, help="Max funding stories to emit to homepage per run (0 = unlimited; SQLite still saves all rounds)")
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
    enrich_missing_websites(rounds)
    print(f"[funding-discovery] merged into {len(rounds)} unique startup funding rounds", file=sys.stderr)

    if args.save_db and rounds:
        res = vs.import_rounds_list(rounds)
        print(f"Upserted {res['imported']} funding rounds into SQLite", file=sys.stderr)

    if args.rounds_out:
        Path(args.rounds_out).write_text(json.dumps(rounds, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # Track companies already covered on the live homepage so we never post 2 articles for the same company's round
    existing_title_blob = " || ".join(existing_corpus.get("titles", [])).lower()
    seen_story_stems: set[str] = set()
    stories = []
    # Prioritize rounds with direct press links, enriched company websites, and notable size for the homepage feed
    ranked_for_feed = sorted(
        rounds,
        key=lambda r: (
            0 if any("news.google.com" not in (nl.get("url") or "").lower() for nl in (r.get("news_links") or [])) else 1,
            0 if r.get("website") else 1,
            -(float(r.get("amount_usd") or 0)),
        ),
    )
    for r in ranked_for_feed:
        if args.max_stories and args.max_stories > 0 and len(stories) >= args.max_stories:
            break
        links = r.get("news_links") or []
        if not links:
            continue
        company = (r.get("company") or "").strip()
        slug = vs.slugify(company)
        stem = _brand_stem(slug)
        if not slug or stem in seen_story_stems:
            continue
        # Check if this company's funding raise is already on the homepage
        if len(company) >= 4 and re.search(rf"\b{re.escape(company.lower())}\b[^|]{{0,45}}\b(?:raises|secures|lands|bags|closes|funding|seed|series)\b", existing_title_blob):
            continue
        amt = vs.fmt_usd_clean(r.get("amount_usd"))
        stage = r.get("stage") or "Seed"
        title = strip_publisher_tail(links[0].get("title") or f"{company} raises {amt} {stage}")
        url = links[0]["url"]
        candidate = {"title": title, "url": url}
        if is_duplicate_candidate(candidate, existing_corpus):
            continue
        remember_candidate(candidate, existing_corpus)
        seen_story_stems.add(stem)
        region = vs.normalize_region(r.get("hq") or "")
        geo_tag = f"geo:{vs.region_slug(region)}" if region else ""
        sector_tag = SECTOR_TAG_MAP.get(r.get("sector") or "", "")
        tags = list(dict.fromkeys(t for t in ["funding", vs.stage_group(stage), sector_tag, geo_tag] if t))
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
