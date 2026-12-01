#!/usr/bin/env python3
"""Daily Search #2: Cheap-agent deep dive for startup funding rounds.

1. Discovers recent funding announcements from Venture/Startup RSS feeds
   (TechCrunch Venture, Crunchbase News, Finsmes, EU-Startups, Sifted,
   Tech.eu, SiliconANGLE, Google News VC rounds query).
2. Enriches each round via a cheap LLM (`GEMINI_API_KEY` -> gemini-2.5-flash-lite
   or `OPENAI_API_KEY` -> gpt-4o-mini) with a deterministic regex + homepage
   `<meta name="description">` fallback when no LLM key is configured.
3. Logs structured companies, rounds, founders, investors, websites, favicons,
   and news links into `venture.sqlite3`, and optionally emits Sharc story JSON
   for `scripts/venture-import.mjs`.
"""
import argparse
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
from urllib.parse import quote_plus

sys.path.insert(0, str(Path(__file__).resolve().parent))
import venture_service as vs

FUNDING_FEEDS = [
    ("TechCrunch", "https://techcrunch.com/category/venture/feed/"),
    ("Crunchbase News", "https://news.crunchbase.com/feed/"),
    ("FinSMEs", "https://www.finsmes.com/feed"),
    ("EU-Startups", "https://www.eu-startups.com/feed/"),
    ("SiliconANGLE", "https://siliconangle.com/category/venture/feed/"),
    ("Tech.eu", "https://tech.eu/feed/"),
    ("Google News VC", "https://news.google.com/rss/search?q=%22raises%22+(%22Series+A%22+OR+%22Series+B%22+OR+%22Seed%22)+startup+funding&hl=en-US&gl=US&ceid=US:en"),
]

FUNDING_TITLE_RE = re.compile(
    r"(?P<company>[A-Z][A-Za-z0-9&.\- ]{1,36}?)\s+(?:raises|secures|lands|bags|nabs|closes|nets|announces)\s+"
    r"(?P<amount>(?:\$|€|£)?\d+(?:\.\d+)?\s*(?:[BMK]|million|billion|mn|bn))",
    re.I,
)
STAGE_RE = re.compile(r"\b(Pre-Seed|Preseed|Seed|Series\s+[A-G]\+?|Series\s+[A-G]|Growth|Venture)\b", re.I)


def fetch_bytes(url: str, timeout: int = 9) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "VentureNewsBot/1.0 (+https://venturenews.fyi)",
            "Accept": "application/rss+xml, text/html, application/xml, */*",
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


def discover_raw_funding_items(days: int) -> list[dict]:
    cutoff = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    items = []
    seen = set()
    for source_name, url in FUNDING_FEEDS:
        try:
            root = ET.fromstring(fetch_bytes(url, timeout=8))
            for node in root.findall(".//item"):
                title = clean_html(node.findtext("title") or "")
                link = (node.findtext("link") or "").strip()
                desc = clean_html(node.findtext("description") or "")[:600]
                day = parse_date(node.findtext("pubDate") or "")
                if not title or not link.startswith(("http://", "https://")) or day < cutoff:
                    continue
                if not (FUNDING_TITLE_RE.search(title) or ("raises" in title.lower() and STAGE_RE.search(title + " " + desc))):
                    continue
                if link.lower() in seen:
                    continue
                seen.add(link.lower())
                items.append({"title": title, "url": link, "source": source_name, "date": day, "excerpt": desc})
        except Exception as exc:
            print(f"[funding-discovery] skipped {source_name}: {exc}", file=sys.stderr)
    items.sort(key=lambda x: x["date"], reverse=True)
    return items


def llm_extract_rounds(raw_items: list[dict]) -> list[dict] | None:
    gemini_key = os.environ.get("GEMINI_API_KEY")
    openai_key = os.environ.get("OPENAI_API_KEY")
    if not (gemini_key or openai_key) or not raw_items:
        return None

    prompt = (
        "You are a venture capital research analyst for Venture News (venturenews.fyi). "
        "From these funding headlines and excerpts, extract verified startup funding rounds. "
        "For each round, infer or extract: company name, official website domain (e.g. 'stripe.com'), "
        "concise 1-sentence company description, sector (e.g. 'AI Infrastructure', 'Fintech', 'Robotics', "
        "'Developer Tools', 'Defense Tech', 'Bio & Health', 'Climate & Energy', 'Cybersecurity', 'Enterprise SaaS'), "
        "HQ city if known, announced_date (YYYY-MM-DD), amount_usd (number in USD or null), stage "
        "('Pre-Seed'|'Seed'|'Series A'|'Series B'|'Series C'|'Series D+'|'Growth'), valuation_display (if mentioned), "
        "lead_investors (array of strings), investors (array of strings), founders (array of {name, role}), "
        "summary (1 concise sentence about the round), and news_url (from input). "
        'Return ONLY JSON: {"rounds":[...]}\n\n'
        + json.dumps(raw_items[:25])
    )
    try:
        if gemini_key:
            model = os.environ.get("VENTURE_LLM_MODEL", "gemini-2.5-flash-lite")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
            payload = json.dumps({
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
            }).encode("utf-8")
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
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
            with urllib.request.urlopen(req, timeout=30) as r:
                text = json.loads(r.read())["choices"][0]["message"]["content"]

        parsed = json.loads(text)
        out = []
        by_url = {r["url"]: r for r in raw_items}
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
    except Exception as exc:
        print(f"[funding-discovery] LLM extraction fallback: {exc}", file=sys.stderr)
        return None


def heuristic_extract_rounds(raw_items: list[dict]) -> list[dict]:
    out = []
    for item in raw_items:
        m = FUNDING_TITLE_RE.search(item["title"])
        if not m:
            continue
        company = m.group("company").strip(" :-–—")
        if len(company.split()) > 4 or len(company) < 2:
            continue
        amt_usd = vs.parse_amount_usd(m.group("amount"))
        stage_m = STAGE_RE.search(item["title"] + " " + item["excerpt"])
        stage = stage_m.group(1).title().replace("Pre-Seed", "Pre-Seed") if stage_m else "Seed"
        lead_m = re.search(r"led by ([A-Z][A-Za-z0-9&.\- ]{2,40}?)(?:,| with| and|\.| to )", item["excerpt"])
        leads = [lead_m.group(1).strip()] if lead_m else []
        out.append({
            "company": company,
            "domain": "",
            "website": "",
            "description": item["excerpt"][:200],
            "sector": "AI & Software",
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


def main():
    parser = argparse.ArgumentParser(description="Discover and enrich startup funding rounds")
    parser.add_argument("--days", type=int, default=7, help="Lookback window in days")
    parser.add_argument("--llm", action="store_true", help="Use cheap LLM deep dive when API key is present")
    parser.add_argument("--save-db", action="store_true", help="Upsert extracted rounds into venture.sqlite3")
    parser.add_argument("--stories-out", help="Write Sharc backlog JSON for funding stories")
    parser.add_argument("--rounds-out", help="Write structured rounds JSON")
    args = parser.parse_args()

    raw = discover_raw_funding_items(args.days)
    rounds = (llm_extract_rounds(raw) if args.llm else None) or heuristic_extract_rounds(raw)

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
        stories.append({
            "title": title,
            "url": links[0]["url"],
            "source": links[0].get("source") or r.get("source") or "Funding",
            "symbols": [slug.upper()],
            "tags": ["funding", vs.stage_group(stage)],
        })

    if args.stories_out:
        Path(args.stories_out).write_text(json.dumps(stories, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Wrote {len(stories)} funding stories to {args.stories_out}", file=sys.stderr)
    elif not args.rounds_out:
        print(json.dumps({"rounds": rounds, "stories": stories}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
