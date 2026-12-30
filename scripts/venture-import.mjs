#!/usr/bin/env node
/**
 * Queue curated Venture News stories (Opinions, Funding, Technical, Podcasts)
 * into the live drip-feed inbox (arc/news/inbox/*.json) so the running server
 * ingests them atomically without restarts, publishes a balanced morning
 * starter batch (`--publish-now N`), and drips the rest throughout the day.
 *
 * Usage:
 *   node scripts/venture-import.mjs [--publish-now 4] [--publish] [--offline] file1.json [file2.json ...]
 */
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { spawnSync } from "node:child_process";

const args = process.argv.slice(2);
let publishAll = false;
let publishNow = 0;
let maxFunding = 8;
let offlineMode = false;
let skipVerify = false;
let maxAgeDays = 14;
let maxFundingAgeDays = 7;
let maxTimeless = 2;
const files = [];

for (let i = 0; i < args.length; i++) {
  const arg = args[i];
  if (arg === "--publish") {
    publishAll = true;
  } else if (arg === "--offline") {
    offlineMode = true;
  } else if (arg === "--no-verify") {
    skipVerify = true;
  } else if (arg === "--max-age-days") {
    const next = Number.parseInt(args[++i] || "", 10);
    if (Number.isFinite(next) && next >= 1) maxAgeDays = next;
  } else if (arg === "--max-funding") {
    const next = Number.parseInt(args[++i] || "", 10);
    if (Number.isFinite(next) && next >= 0) maxFunding = next;
  } else if (arg.startsWith("--max-funding=")) {
    const next = Number.parseInt(arg.split("=")[1] || "", 10);
    if (Number.isFinite(next) && next >= 0) maxFunding = next;
  } else if (arg === "--publish-now") {
    const next = Number.parseInt(args[++i] || "", 10);
    if (!Number.isFinite(next) || next < 0) {
      console.error("--publish-now expects a non-negative integer.");
      process.exit(2);
    }
    publishNow = next;
  } else if (arg.startsWith("--publish-now=")) {
    const next = Number.parseInt(arg.split("=")[1] || "", 10);
    if (!Number.isFinite(next) || next < 0) {
      console.error("--publish-now expects a non-negative integer.");
      process.exit(2);
    }
    publishNow = next;
  } else if (!arg.startsWith("--")) {
    files.push(arg);
  }
}

if (!files.length) {
  console.error(
    "Usage: node scripts/venture-import.mjs [--publish-now N] [--publish] [--offline] file1.json [file2.json ...]",
  );
  process.exit(2);
}

const seen = new Set();
const seenFundingCompanies = new Set();
const seenTitleKeys = new Set();
const cleanEntries = [];

function normalizeTitleKey(t) {
  return String(t || "").toLowerCase().replace(/[^a-z0-9\s]/g, " ").replace(/\s+/g, " ").trim();
}

for (const file of files) {
  const parsed = JSON.parse(readFileSync(file, "utf8"));
  const list = Array.isArray(parsed) ? parsed : (parsed.articles || parsed.stories || []);
  for (const entry of list) {
    if (!entry || typeof entry !== "object") continue;
    const title = String(entry.title || "").trim();
    const url = String(entry.url || "").trim();
    const source = String(entry.source || "").trim();
    const symbols = [
      ...new Set((Array.isArray(entry.symbols) ? entry.symbols : []).map((v) => String(v).trim().toUpperCase()).filter(Boolean)),
    ];
    const tags = [
      ...new Set((Array.isArray(entry.tags) ? entry.tags : []).map((v) => String(v).trim().toLowerCase()).filter(Boolean)),
    ];
    const timeless = Boolean(entry.timeless || tags.includes("timeless") || tags.includes("evergreen"));
    if (!title || !url || !/^https?:\/\//i.test(url)) continue;
    const key = url.toLowerCase();
    const tkey = normalizeTitleKey(title);
    if (seen.has(key) || (tkey && seenTitleKeys.has(tkey))) continue;
    // Never queue two funding articles for the same company in one batch
    if (tags.includes("funding") && symbols.length) {
      const coKey = symbols[0].replace(/[^A-Z0-9]/g, "");
      if (coKey && seenFundingCompanies.has(coKey)) continue;
      if (coKey) seenFundingCompanies.add(coKey);
    }
    seen.add(key);
    if (tkey) seenTitleKeys.add(tkey);
    cleanEntries.push({ title, url, source, symbols, tags, timeless });
  }
}

if (!cleanEntries.length) {
  console.log("No valid entries to import.");
  process.exit(0);
}

const STOPWORDS = new Set([
  "about","after","again","against","almost","also","among","another","around","because","before","being","between",
  "could","during","every","first","found","from","funding","global","great","have","into","just","like","make","many",
  "more","most","much","must","news","next","only","other","over","raises","raised","report","reports","round","says",
  "seed","series","should","since","some","startup","still","such","than","that","their","them","then","there","these",
  "they","this","those","through","today","under","update","venture","very","what","when","where","which","while","will",
  "with","would","year","years",
]);
const GENERIC_PATHS = new Set(["", "/", "/news", "/blog", "/blogs", "/insights", "/investors", "/index.html", "/en", "/en-us", "/us"]);

function isBareHomepageUrl(rawUrl) {
  try {
    const u = new URL(rawUrl);
    const p = u.pathname.replace(/\/+$/, "").toLowerCase();
    return GENERIC_PATHS.has(p) && !u.search;
  } catch {
    return true;
  }
}

function significantWords(text) {
  return [...new Set(
    String(text || "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, " ")
      .split(" ")
      .filter((w) => w.length >= 4 && !STOPWORDS.has(w) && !/^\d{4}$/.test(w))
  )];
}

function canonicalizeUrl(rawUrl) {
  try {
    const u = new URL(rawUrl);
    for (const k of [...u.searchParams.keys()]) {
      if (/^(utm_|fbclid|gclid|mc_cid|mc_eid|oc|yclid|spm)$/i.test(k)) u.searchParams.delete(k);
    }
    return u.toString();
  } catch {
    return rawUrl;
  }
}

function extractPublishedDate(html, rawUrl) {
  const candidates = [];
  const arxivMatch = String(rawUrl || "").match(/arxiv\.org\/(?:abs|pdf)\/(\d{2})(\d{2})\.\d+/i);
  if (arxivMatch) {
    const yy = Number.parseInt(arxivMatch[1], 10);
    const mm = Number.parseInt(arxivMatch[2], 10);
    if (mm >= 1 && mm <= 12) candidates.push(`${2000 + yy}-${String(mm).padStart(2, "0")}-15`);
  }
  if (html) {
    const patterns = [
      /<meta[^>]+(?:property|name)=["'](?:article:published_time|og:published_time|pubdate|publishdate|publication_date|citation_publication_date|citation_date|dc\.date\.issued|date)["'][^>]+content=["']([^"']+)["']/gi,
      /<meta[^>]+content=["']([^"']+)["'][^>]+(?:property|name)=["'](?:article:published_time|og:published_time|pubdate|publishdate|publication_date|citation_publication_date|citation_date|dc\.date\.issued|date)["']/gi,
      /"datePublished"\s*:\s*"([^"]+)"/gi,
      /<time[^>]+datetime=["']([^"']+)["']/gi,
    ];
    for (const re of patterns) {
      let m;
      while ((m = re.exec(html)) !== null) {
        if (m[1]) candidates.push(m[1].trim());
        if (candidates.length >= 8) break;
      }
      if (candidates.length) break;
    }
  }
  const urlDate = String(rawUrl || "").match(/\/(20\d{2})\/(0[1-9]|1[0-2])\/(0[1-9]|[12]\d|3[01])(?:\/|$|-)/);
  if (urlDate) candidates.push(`${urlDate[1]}-${urlDate[2]}-${urlDate[3]}`);

  const nowMs = Date.now();
  const maxFutureMs = nowMs + 3 * 86400_000;
  for (const raw of candidates) {
    const iso = String(raw).match(/(20\d{2})[-/](0[1-9]|1[0-2])[-/](0[1-9]|[12]\d|3[01])/);
    const ts = iso ? Date.parse(`${iso[1]}-${iso[2]}-${iso[3]}T00:00:00Z`) : Date.parse(raw);
    if (Number.isFinite(ts) && ts >= Date.parse("1995-01-01T00:00:00Z") && ts <= maxFutureMs) {
      const ageDays = Math.floor((nowMs - ts) / 86400_000);
      return { isoDate: new Date(ts).toISOString().slice(0, 10), ageDays };
    }
  }
  return null;
}

async function verifyEntry(entry) {
  if (isBareHomepageUrl(entry.url)) {
    return { ok: false, reason: "bare-homepage" };
  }
  if (/^https?:\/\/news\.google\.com\/rss\/articles\//i.test(entry.url)) {
    return { ok: false, reason: "google-news-wrapper" };
  }
  if (skipVerify) return { ok: true, finalUrl: canonicalizeUrl(entry.url) };
  try {
    const res = await fetch(entry.url, {
      redirect: "follow",
      signal: AbortSignal.timeout(10000),
      headers: {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        Accept: "text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
      },
    });
    const finalUrl = canonicalizeUrl(res.url || entry.url);
    if (res.status === 404 || res.status === 410 || res.status >= 500) {
      return { ok: false, reason: `http-${res.status}` };
    }
    if (finalUrl && isBareHomepageUrl(finalUrl)) {
      return { ok: false, reason: "redirected-to-homepage" };
    }
    if (res.status === 401 || res.status === 403 || res.status === 429) {
      const u = new URL(finalUrl);
      const segs = u.pathname.split("/").filter(Boolean);
      const deep = segs.length >= 2 || (segs[0] && segs[0].length >= 14);
      return deep ? { ok: true, finalUrl } : { ok: false, reason: `http-${res.status}-shallow` };
    }
    if (!res.ok) {
      return { ok: false, reason: `http-${res.status}` };
    }
    const ct = (res.headers.get("content-type") || "").toLowerCase();
    if (ct.includes("html")) {
      const html = (await res.text()).slice(0, 48000);
      const tMatch = html.match(/<title[^>]*>([\s\S]*?)<\/title>/i);
      const ogMatch = html.match(/<meta[^>]+property=["']og:title["'][^>]+content=["']([^"']+)["']/i)
        || html.match(/<meta[^>]+content=["']([^"']+)["'][^>]+property=["']og:title["']/i);
      const h1Match = html.match(/<h1[^>]*>([\s\S]*?)<\/h1>/i);
      const pageMeta = [tMatch?.[1] || "", ogMatch?.[1] || "", h1Match?.[1] || ""]
        .join(" ")
        .replace(/<[^>]+>/g, " ")
        .replace(/&[#a-z0-9]+;/gi, " ")
        .toLowerCase();
      if (/\b(page not found|404 not found|error 404|not found\s*\|)\b/i.test(pageMeta)) {
        return { ok: false, reason: "soft-404" };
      }
      const isChallenge = /\b(just a moment|access denied|attention required|verify you are human|robot check)\b/i.test(pageMeta);
      if (!isChallenge && pageMeta.trim().length > 8) {
        const wanted = significantWords(entry.title);
        const hits = wanted.filter((w) => pageMeta.includes(w));
        if (wanted.length >= 2 && hits.length === 0) {
          return { ok: false, reason: `title-mismatch (page="${(tMatch?.[1] || "").trim().slice(0, 70)}")` };
        }
      }
      const pub = extractPublishedDate(html, finalUrl);
      const isFunding = entry.tags.includes("funding");
      const limitDays = isFunding ? maxFundingAgeDays : maxAgeDays;
      if (pub && pub.ageDays > limitDays) {
        const allowTimeless = !isFunding && entry.timeless && entry.tags.includes("technical");
        if (!allowTimeless) {
          return { ok: false, reason: `stale-article(published=${pub.isoDate}, age=${pub.ageDays}d > max=${limitDays}d)` };
        }
        return { ok: true, finalUrl, timelessUsed: true, publishedDate: pub.isoDate, ageDays: pub.ageDays };
      }
      return { ok: true, finalUrl, publishedDate: pub?.isoDate, ageDays: pub?.ageDays };
    }
    return { ok: true, finalUrl };
  } catch (err) {
    return { ok: false, reason: `fetch-error(${err?.name || "err"})` };
  }
}

const verifiedEntries = [];
const verifiedSeen = new Set();
const rejected = [];
let timelessCount = 0;
const checks = await Promise.all(cleanEntries.map(async (entry) => ({ entry, check: await verifyEntry(entry) })));
for (const { entry, check } of checks) {
  if (check.ok) {
    if (check.timelessUsed) {
      if (timelessCount >= maxTimeless) {
        rejected.push({ entry, reason: `timeless-cap-exceeded(max=${maxTimeless})` });
        console.error(`REJECTED [timeless-cap-exceeded] "${entry.title}" -> ${entry.url}`);
        continue;
      }
      timelessCount += 1;
    }
    const resolvedUrl = check.finalUrl || entry.url;
    const canonKey = resolvedUrl.toLowerCase().replace(/\/+$/, "");
    if (verifiedSeen.has(canonKey)) continue;
    verifiedSeen.add(canonKey);
    const { timeless: _tl, ...cleanOut } = entry;
    verifiedEntries.push({ ...cleanOut, url: resolvedUrl });
  } else {
    rejected.push({ entry, reason: check.reason });
    console.error(`REJECTED [${check.reason}] "${entry.title}" -> ${entry.url}`);
  }
}

if (!verifiedEntries.length) {
  console.log(`No verified entries to import (${rejected.length} rejected).`);
  process.exit(0);
}

// Round-robin interleave by category so the queued order itself is balanced.
function entryCategory(e) {
  if (e.tags.includes("podcast")) return "podcast";
  if (e.tags.includes("funding")) return "funding";
  if (e.tags.includes("technical")) return "technical";
  return "opinion";
}

// Cap funding rounds promoted to the main `All` homepage queue (default 8 notable
// deals per batch) so comprehensive Funding Radar coverage never buries Opinions,
// Technical essays, and Podcasts. Prioritize largest disclosed rounds first.
function extractHeadlineUsd(title) {
  const m = String(title || "").match(/(?:\$|€|£|USD\s*)\s*([0-9]+(?:\.[0-9]+)?)\s*([BMK])\b/i);
  if (!m) return 0;
  const val = parseFloat(m[1]);
  const mult = m[2].toUpperCase() === "B" ? 1e9 : m[2].toUpperCase() === "M" ? 1e6 : 1e3;
  return Number.isFinite(val) ? val * mult : 0;
}

const buckets = new Map();
for (const entry of verifiedEntries) {
  const cat = entryCategory(entry);
  if (!buckets.has(cat)) buckets.set(cat, []);
  buckets.get(cat).push(entry);
}
if (buckets.has("funding") && maxFunding >= 0 && buckets.get("funding").length > maxFunding) {
  const fList = buckets.get("funding");
  fList.sort((a, b) => extractHeadlineUsd(b.title) - extractHeadlineUsd(a.title));
  const dropped = fList.length - maxFunding;
  buckets.set("funding", fList.slice(0, maxFunding));
  console.log(`Capped main-feed funding stories to top ${maxFunding} notable rounds (${dropped} radar-only rounds omitted from homepage queue).`);
}
const interleaved = [];
const catOrder = ["opinion", "technical", "podcast", "funding"];
const keys = [...catOrder.filter((k) => buckets.has(k)), ...[...buckets.keys()].filter((k) => !catOrder.includes(k))];
let addedInRound = true;
while (addedInRound) {
  addedInRound = false;
  for (const k of keys) {
    const q = buckets.get(k);
    if (q && q.length) {
      interleaved.push(q.shift());
      addedInRound = true;
    }
  }
}

const effectivePublishNow = publishAll ? interleaved.length : publishNow;
const root = resolve(import.meta.dirname, "..");

if (!offlineMode) {
  const inboxDir = resolve(root, "arc/news/inbox");
  mkdirSync(inboxDir, { recursive: true });
  const stamp = `${Date.now()}-${process.pid}`;
  const tmpPath = resolve(inboxDir, `.batch-${stamp}.tmp`);
  const finalPath = resolve(inboxDir, `batch-${stamp}.json`);
  const payload = {
    createdAt: new Date().toISOString(),
    publishNow: effectivePublishNow,
    articles: interleaved,
  };
  writeFileSync(tmpPath, `${JSON.stringify(payload, null, 2)}\n`, "utf8");
  renameSync(tmpPath, finalPath);
  const byCat = {};
  for (const e of interleaved) {
    const c = entryCategory(e);
    byCat[c] = (byCat[c] || 0) + 1;
  }
  const summary = Object.entries(byCat)
    .map(([k, v]) => `${k}=${v}`)
    .join(", ");
  console.log(
    `Queued ${interleaved.length} stories to live inbox (${summary}); publishNow=${effectivePublishNow}, dripRemaining=${Math.max(0, interleaved.length - effectivePublishNow)}.`,
  );
  process.exit(0);
}

// Offline fallback when server is stopped.
const arcString = (v) => JSON.stringify(v).replace(/@/g, "@@");
const arcList = (vals) => (vals.length ? `(list ${vals.map(arcString).join(" ")})` : "nil");
const program = [
  '(load "news.arc")',
  ...(effectivePublishNow > 0 ? ["(load-news)"] : ["(ensure-newsdirs)", "(ensure-market-backlog)"]),
  '(prn (+ "stored-before=" (len market-backlog*)))',
  ...interleaved.map(
    ({ title, url, source, symbols, tags }) =>
      `(backlog-add ${arcString(title)} ${arcString(url)} ${arcString(source)} ${arcList(symbols)} ${arcList(tags)})`,
  ),
  ...(effectivePublishNow > 0 ? [`(backlog-publish-balanced ${effectivePublishNow})`] : []),
  '(prn (+ "stored-after=" (len market-backlog*)))',
  '(prn (+ "pending=" (len:backlog-pending)))',
].join("\n");

const result = spawnSync("./sharc", [], {
  cwd: root,
  input: `${program}\n`,
  encoding: "utf8",
  env: { ...process.env, MARKET_BACKLOG_IMPORT: "1" },
});

if (result.status !== 0) {
  process.stderr.write(result.stderr || result.stdout || "Import failed.\n");
  process.exit(result.status || 1);
}

const before = Number(result.stdout.match(/stored-before=(\d+)/)?.[1]);
const after = Number(result.stdout.match(/stored-after=(\d+)/)?.[1]);
const pending = result.stdout.match(/pending=(\d+)/)?.[1] || "unknown";
console.log(
  `Imported ${interleaved.length} offline stories (new=${Number.isFinite(after - before) ? after - before : "?"}, publishNow=${effectivePublishNow}, pending=${pending}).`,
);
