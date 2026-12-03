#!/usr/bin/env python3
"""5-Agent Parallel Morning QUALITY Discovery Pipeline for Venture News.

Runs 5 specialized editorial agents concurrently each morning, spending tokens
to read FULL article / show-note text and enforce an HN-caliber quality bar
(QUALITY, NOT VOLUME — targeting ~15-18 genuinely exceptional editorial pieces/day;
Funding Rounds run separately in wide-coverage mode):

  Agent 1 — Founder & Operator Essays Desk (Elad Gil, Stratechery, Lenny's, Construction Physics, Ben Evans, Not Boring, Hunter Walk)
  Agent 2 — VC & Venture Markets Desk (AVC, Tomasz Tunguz, Sequoia, USV, Clouded Judgement, Newcomer)
  Agent 3 — Technical Deep-Dives Desk (SemiAnalysis, Latent Space, Interconnects, Simon Willison, Lil'Log, Asimov Press)
  Agent 4 — Venture Podcasts Desk (Acquired, Invest Like the Best, No Priors, 20VC, Lenny's Podcast, a16z)
  Agent 5 — Under-the-Radar Gems Desk (HN /newest strictly excluding HN front page)

Every candidate is checked against already-submitted URLs & titles (live site +
local backlog + inbox) and passes an Editor-in-Chief final quality cut.
"""
import argparse
import json
import os
from pathlib import Path

from deep_research_lib import (
    discover_hn_newest_gems,
    run_parallel_quality_agents,
)
from source_registry import (
    get_active_feeds,
    record_discovery_run,
)

FOUNDER_ESSAY_FEEDS = [
    ("Benedict Evans", "opinion", "https://www.ben-evans.com/benedictevans?format=rss"),
    ("Not Boring", "opinion", "https://www.notboring.co/feed"),
    ("Elad Gil", "opinion", "https://blog.eladgil.com/feed"),
    ("Stratechery", "opinion", "https://stratechery.com/feed/"),
    ("Lenny's Newsletter", "opinion", "https://www.lennysnewsletter.com/feed"),
    ("Construction Physics", "opinion", "https://www.construction-physics.com/feed"),
    ("Hunter Walk", "opinion", "https://hunterwalk.com/feed/"),
]

VC_MARKET_FEEDS = [
    ("Fred Wilson · AVC", "opinion", "https://api.paragraph.xyz/blogs/rss/@avc"),
    ("Tomasz Tunguz", "opinion", "https://tomtunguz.com/index.xml"),
    ("Sequoia Capital", "opinion", "https://www.sequoiacap.com/feed/"),
    ("Clouded Judgement", "opinion", "https://cloudedjudgement.substack.com/feed"),
    ("USV Blog", "opinion", "https://www.usv.com/writing/feed/"),
    ("Newcomer", "opinion", "https://www.newcomer.co/feed"),
]

TECHNICAL_FEEDS = [
    ("SemiAnalysis", "technical", "https://www.semianalysis.com/feed"),
    ("Latent Space", "technical", "https://www.latent.space/feed"),
    ("Interconnects", "technical", "https://www.interconnects.ai/feed"),
    ("Simon Willison", "technical", "https://simonwillison.net/atom/everything/"),
    ("Lil'Log", "technical", "https://lilianweng.github.io/index.xml"),
    ("Asimov Press", "technical", "https://www.asimov.press/feed"),
]

PODCAST_FEEDS = [
    ("Acquired", "podcast", "https://feeds.transistor.fm/acquired"),
    ("Invest Like the Best", "podcast", "https://feeds.megaphone.fm/investlikethebest"),
    ("No Priors", "podcast", "https://feeds.megaphone.fm/nopriors"),
    ("20VC", "podcast", "https://thetwentyminutevc.libsyn.com/rss"),
    ("Lenny's Podcast", "podcast", "https://api.substack.com/feed/podcast/10845.rss"),
    ("a16z Podcast", "podcast", "https://feeds.simplecast.com/JGE3yC0V"),
]

VENTURE_TOPIC_KEYWORDS = {
    "ai-agents": ["agent", "agentic", "llm", "reasoning", "superintelligence", "open weights", "gemini", "claude", "openai"],
    "ai-infra": ["inference", "gpu", "chip", "semiconductor", "data center", "compute", "kernel", "compiler", "nvidia", "jensen"],
    "robotics": ["robot", "robotics", "physical world", "physical ai", "autonomous", "drone", "hardware", "foundry"],
    "saas": ["saas", "arr", "nrr", "software", "enterprise", "b2b", "cloud", "workflow"],
    "company-building": ["founder", "hiring", "culture", "gtm", "distribution", "pricing", "product-market", "company building", "building"],
    "venture-markets": ["ipo", "public market", "multiple", "liquidity", "m&a", "exit", "valuation", "seed", "vc ", "venture"],
    "fintech": ["fintech", "tokenization", "trading", "payments", "robinhood", "banking", "stablecoin"],
    "biotech": ["biotech", "biology", "protein", "drug", "clinical", "gene", "health", "healthcare", "isomorphic"],
    "dev-tools": ["datasette", "sqlite", "open-source", "open source", "developer", "engineering", "cybersecurity"],
}

HN_VENTURE_KEYWORDS = [
    "startup", "founder", "venture", "series a", "series b", "unit economics",
    "inference", "semiconductor", "gpu cluster", "robotics", "biotech",
    "pricing strategy", "go-to-market", "saas", "infrastructure", "data center",
    "building a company", "postmortem", "architecture", "market structure",
]


def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="5-agent parallel QUALITY discovery for Venture News.")
    ap.add_argument("--days", type=int, default=14, help="Max age in days for feed items")
    ap.add_argument("--per-feed", type=int, default=3, help="Max items per feed before deep scoring")
    ap.add_argument("--limit", type=int, default=18, help="Max total high-quality editorial picks (never padded)")
    ap.add_argument("--hn-newest", action="store_true", help="Enable Agent 5: HN /newest non-front-page hidden gems")
    ap.add_argument("--llm", action="store_true", help="Run full-text multi-agent deep LLM quality evaluation")
    ap.add_argument("--min-quality", "--min-depth", dest="min_quality", type=int, default=8, help="Minimum quality score (1-10) when --llm is enabled (default: 8)")
    ap.add_argument("--site-url", type=str, default=os.environ.get("SITE_URL", "http://127.0.0.1:8081"), help="Live site URL for already-submitted dedup check")
    ap.add_argument("--out", type=str, default="", help="Write JSON output to file instead of stdout")
    args = ap.parse_args()

    seed_desks = {
        "founder": FOUNDER_ESSAY_FEEDS,
        "vc": VC_MARKET_FEEDS,
        "technical": TECHNICAL_FEEDS,
        "podcast": PODCAST_FEEDS,
    }

    desks = [
        {
            "name": "Founder & Operator Essays Desk",
            "feeds": get_active_feeds(repo_root, "venture", seed_desks, "founder"),
            "max_picks": 5,
            "rubric": (
                "Ask ruthlessly: Is this opinion/strategy essay ACTUALLY GOOD? Keep ONLY earned operator lessons, "
                "sharp structural analysis, or memorable original essays. Reject generic LinkedIn-style founder platitudes and link digests."
            ),
        },
        {
            "name": "VC & Venture Markets Desk",
            "feeds": get_active_feeds(repo_root, "venture", seed_desks, "vc"),
            "max_picks": 4,
            "rubric": (
                "Keep ONLY data-backed venture market benchmarks, sharp SaaS/AI metrics, or genuinely insightful investor letters. "
                "Reject portfolio company PR promos, vague hype posts, and shallow recaps."
            ),
        },
        {
            "name": "Technical Deep-Dives Desk",
            "feeds": get_active_feeds(repo_root, "venture", seed_desks, "technical"),
            "max_picks": 5,
            "rubric": (
                "Keep ONLY serious technical writeups (AI architecture, chips, inference, robotics, bio, engineering postmortems) "
                "with real benchmarks, code, or systems depth. Reject surface-level product announcements."
            ),
        },
        {
            "name": "Venture Podcasts Desk",
            "feeds": get_active_feeds(repo_root, "venture", seed_desks, "podcast"),
            "max_picks": 4,
            "rubric": (
                "Keep ONLY must-listen deep conversations with top founders, technical leaders, or investors. "
                "Reject promotional interviews, generic weekly recaps, and repetitive banter."
            ),
        },
    ]

    if args.hn_newest:
        desks.append({
            "name": "HN Newest Gems Desk",
            "fetcher": lambda: discover_hn_newest_gems(
                relevance_keywords=HN_VENTURE_KEYWORDS,
                default_category="opinion",
                scan_count=180,
                max_hn_score=22,
                max_results=14,
            ),
            "max_picks": 4,
            "rubric": (
                "These are under-the-radar links from Hacker News /newest (strictly excluding HN front page). "
                "Be EXTRA skeptical: reject self-promo, Show HN product pitches, and thin posts. Keep ONLY genuine gems."
            ),
        })

    curated = run_parallel_quality_agents(
        desks=desks,
        site_name="Venture News",
        allowed_categories=["opinion", "technical", "podcast"],
        topic_keywords=VENTURE_TOPIC_KEYWORDS,
        category_order=["opinion", "technical", "podcast"],
        max_age_days=args.days,
        per_feed_limit=args.per_feed,
        limit=args.limit,
        use_llm=args.llm,
        min_quality=args.min_quality,
        site_url=args.site_url,
        repo_root=repo_root,
    )

    record_discovery_run(repo_root, "venture", curated)

    payload = json.dumps(curated, indent=2, ensure_ascii=False)
    if args.out:
        Path(args.out).write_text(payload + "\n", encoding="utf-8")
        print(f"Wrote {len(curated)} high-quality Venture News picks to {args.out}")
    else:
        print(payload)


if __name__ == "__main__":
    main()
