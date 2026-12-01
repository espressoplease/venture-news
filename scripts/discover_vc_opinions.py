#!/usr/bin/env python3
"""Daily Search #1: Discover VC opinion pieces, partner memos & founder essays.

Fetches RSS/Atom feeds from premier VC blogs (AVC / Fred Wilson, a16z, Sequoia,
Tomasz Tunguz, Benedict Evans, Not Boring, Clouded Judgement, First Round, NFX,
Both Sides of the Table, Hunter Walk, Elad Gil, Newcomer, etc.) with optional
cheap-LLM filtering & tagging (`GEMINI_API_KEY` -> gemini-2.5-flash-lite or
`OPENAI_API_KEY` -> gpt-4o-mini). Zero third-party Python dependencies.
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

VC_FEEDS = [
    ("Fred Wilson · AVC", "https://api.paragraph.xyz/blogs/rss/@avc"),
    ("Tomasz Tunguz", "https://tomtunguz.com/index.xml"),
    ("Sequoia Capital", "https://www.sequoiacap.com/feed/"),
    ("Benedict Evans", "https://www.ben-evans.com/benedictevans?format=rss"),
    ("Not Boring", "https://www.notboring.co/feed"),
    ("Clouded Judgement", "https://cloudedjudgement.substack.com/feed"),
    ("Hunter Walk", "https://hunterwalk.com/feed/"),
    ("Newcomer", "https://www.newcomer.co/feed"),
    ("Elad Gil", "https://blog.eladgil.com/feed"),
    ("Stratechery", "https://stratechery.com/feed/"),
    ("Lenny's Newsletter", "https://www.lennysnewsletter.com/feed"),
    ("USV Blog", "https://www.usv.com/writing/feed/"),
]

TOPIC_KEYWORDS = {
    "ai": ["ai", "llm", "agent", "model", "inference", "gpu", "openai", "anthropic", "foundation"],
    "saas": ["saas", "arr", "nrr", "software", "enterprise", "b2b", "cloud", "seat"],
    "fundraising": ["seed", "series a", "series b", "fundrais", "valuation", "term sheet", "lp", "vc", "venture"],
    "markets": ["ipo", "public market", "multiple", "liquidity", "m&a", "exit", "macro", "rate"],
    "gtm": ["gtm", "distribution", "growth", "pricing", "sales", "product-market"],
    "crypto": ["crypto", "web3", "bitcoin", "stablecoin", "defi", "onchain"],
    "infra": ["infra", "compute", "energy", "data center", "chip", "hardware", "robotics"],
}


def fetch_url(url: str, timeout: int = 10) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "VentureNewsBot/1.0 (+https://venturenews.fyi)",
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def clean_text(raw: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))
    return re.sub(r"\s+", " ", text).strip()


def parse_date(raw: str) -> datetime.datetime | None:
    if not raw:
        return None
    raw = raw.strip()
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except Exception:
        pass
    try:
        iso = raw.replace("Z", "+00:00")
        dt = datetime.datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except Exception:
        return None


def parse_feed(source_name: str, data: bytes, max_age_days: int) -> list[dict]:
    cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=max_age_days)
    root = ET.fromstring(data)
    items = []

    # RSS 2.0
    for item in root.findall(".//item"):
        title = clean_text(item.findtext("title") or "")
        link = (item.findtext("link") or "").strip()
        pub = parse_date(item.findtext("pubDate") or item.findtext("{http://purl.org/dc/elements/1.1/}date") or "")
        desc = clean_text(item.findtext("description") or "")[:320]
        if title and link.startswith(("http://", "https://")) and (pub is None or pub >= cutoff):
            items.append({
                "title": title,
                "url": link,
                "source": source_name,
                "published": pub.date().isoformat() if pub else datetime.date.today().isoformat(),
                "excerpt": desc,
            })

    # Atom
    if not items:
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for entry in root.findall(".//a:entry", ns) or root.findall(".//entry"):
            title = clean_text(entry.findtext("a:title", "", ns) or entry.findtext("title") or "")
            link = ""
            for ln in entry.findall("a:link", ns) or entry.findall("link"):
                href = (ln.attrib.get("href") or "").strip()
                rel = ln.attrib.get("rel", "alternate")
                if href and rel in ("alternate", ""):
                    link = href
                    break
            pub = parse_date(
                entry.findtext("a:published", "", ns)
                or entry.findtext("a:updated", "", ns)
                or entry.findtext("published")
                or entry.findtext("updated")
                or ""
            )
            desc = clean_text(entry.findtext("a:summary", "", ns) or entry.findtext("summary") or "")[:320]
            if title and link.startswith(("http://", "https://")) and (pub is None or pub >= cutoff):
                items.append({
                    "title": title,
                    "url": link,
                    "source": source_name,
                    "published": pub.date().isoformat() if pub else datetime.date.today().isoformat(),
                    "excerpt": desc,
                })

    return items[:4]


def infer_tags(title: str, excerpt: str) -> list[str]:
    hay = f"{title} {excerpt}".lower()
    tags = ["opinion"]
    for tag, words in TOPIC_KEYWORDS.items():
        if any(w in hay for w in words):
            tags.append(tag)
        if len(tags) >= 4:
            break
    return tags


def llm_curate(candidates: list[dict]) -> list[dict]:
    """Optional cheap-LLM curation via Gemini Flash-Lite or GPT-4o-mini."""
    gemini_key = os.environ.get("GEMINI_API_KEY")
    openai_key = os.environ.get("OPENAI_API_KEY")
    if not (gemini_key or openai_key) or not candidates:
        return candidates

    compact = [
        {"i": idx, "source": c["source"], "title": c["title"], "excerpt": c["excerpt"][:180]}
        for idx, c in enumerate(candidates[:40])
    ]
    prompt = (
        "You curate Venture News (venturenews.fyi). Select thoughtful VC essays, partner opinions, "
        "market/financial commentary, and founder reflections. Drop job postings, event promos, "
        "podcast-only announcements without substance, or PR fluff. Return ONLY JSON: "
        '{"keep":[{"i":0,"tags":["ai","saas"]}]}\n\n'
        + json.dumps(compact)
    )
    try:
        if gemini_key:
            model = os.environ.get("VENTURE_LLM_MODEL", "gemini-2.5-flash-lite")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
            body = json.dumps({
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
            }).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=25) as r:
                raw = json.loads(r.read())["candidates"][0]["content"]["parts"][0]["text"]
        else:
            model = os.environ.get("VENTURE_LLM_MODEL", "gpt-4o-mini")
            body = json.dumps({
                "model": model,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.1,
            }).encode("utf-8")
            req = urllib.request.Request(
                "https://api.openai.com/v1/chat/completions",
                data=body,
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {openai_key}"},
            )
            with urllib.request.urlopen(req, timeout=25) as r:
                raw = json.loads(r.read())["choices"][0]["message"]["content"]

        parsed = json.loads(raw)
        kept = []
        for entry in parsed.get("keep", []):
            idx = entry.get("i")
            if isinstance(idx, int) and 0 <= idx < len(candidates):
                item = dict(candidates[idx])
                extra = [str(t).strip().lower() for t in (entry.get("tags") or []) if str(t).strip()]
                item["tags"] = list(dict.fromkeys(["opinion"] + extra))[:4]
                kept.append(item)
        return kept or candidates
    except Exception as exc:
        print(f"[vc-opinions] LLM curation fallback: {exc}", file=sys.stderr)
        return candidates


def main():
    parser = argparse.ArgumentParser(description="Discover daily VC opinion essays")
    parser.add_argument("--days", type=int, default=14, help="Lookback window in days")
    parser.add_argument("--limit", type=int, default=25, help="Max articles to emit")
    parser.add_argument("--llm", action="store_true", help="Enable cheap LLM curation if API key is set")
    parser.add_argument("--out", help="Write JSON output to file instead of stdout")
    args = parser.parse_args()

    found = []
    seen = set()
    for name, feed_url in VC_FEEDS:
        try:
            data = fetch_url(feed_url, timeout=8)
            for item in parse_feed(name, data, args.days):
                key = item["url"].lower()
                if key not in seen:
                    seen.add(key)
                    item["tags"] = infer_tags(item["title"], item["excerpt"])
                    found.append(item)
        except Exception as exc:
            print(f"[vc-opinions] skipped {name}: {exc}", file=sys.stderr)

    found.sort(key=lambda x: x["published"], reverse=True)
    if args.llm:
        found = llm_curate(found)

    output = [
        {
            "title": c["title"],
            "url": c["url"],
            "source": c["source"],
            "symbols": [],
            "tags": c["tags"],
            "published": c["published"],
        }
        for c in found[: args.limit]
    ]

    text = json.dumps(output, indent=2, ensure_ascii=False)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(f"Wrote {len(output)} VC opinions to {args.out}", file=sys.stderr)
    else:
        print(text)


if __name__ == "__main__":
    main()
