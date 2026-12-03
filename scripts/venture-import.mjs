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
let offlineMode = false;
const files = [];

for (let i = 0; i < args.length; i++) {
  const arg = args[i];
  if (arg === "--publish") {
    publishAll = true;
  } else if (arg === "--offline") {
    offlineMode = true;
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
    cleanEntries.push({ title, url, source, symbols, tags });
  }
}

if (!cleanEntries.length) {
  console.log("No valid entries to import.");
  process.exit(0);
}

// Round-robin interleave by category so the queued order itself is balanced.
function entryCategory(e) {
  if (e.tags.includes("podcast")) return "podcast";
  if (e.tags.includes("funding")) return "funding";
  if (e.tags.includes("technical")) return "technical";
  return "opinion";
}

const buckets = new Map();
for (const entry of cleanEntries) {
  const cat = entryCategory(entry);
  if (!buckets.has(cat)) buckets.set(cat, []);
  buckets.get(cat).push(entry);
}
const interleaved = [];
const catOrder = ["funding", "opinion", "technical", "podcast"];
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
