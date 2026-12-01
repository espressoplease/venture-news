#!/usr/bin/env node
/**
 * Import VC Opinion and Funding Story entries into Venture News's Sharc backlog
 * (and optionally publish them immediately to the front page with `--publish`).
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { spawnSync } from "node:child_process";

const args = process.argv.slice(2);
const publishNow = args.includes("--publish");
const files = args.filter((a) => !a.startsWith("--"));

if (!files.length) {
  console.error("Usage: node scripts/venture-import.mjs [--publish] file1.json [file2.json ...]");
  process.exit(2);
}

const seen = new Set();
const cleanEntries = [];

for (const file of files) {
  const parsed = JSON.parse(readFileSync(file, "utf8"));
  const list = Array.isArray(parsed) ? parsed : (parsed.stories || []);
  for (const entry of list) {
    const title = String(entry.title || "").trim();
    const url = String(entry.url || "").trim();
    const source = String(entry.source || "").trim();
    const symbols = [...new Set((entry.symbols || []).map((v) => String(v).trim().toUpperCase()).filter(Boolean))];
    const tags = [...new Set((entry.tags || []).map((v) => String(v).trim().toLowerCase()).filter(Boolean))];
    if (!title || !url || !/^https?:\/\//i.test(url)) continue;
    const key = url.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    cleanEntries.push({ title, url, source, symbols, tags });
  }
}

if (!cleanEntries.length) {
  console.log("No valid entries to import.");
  process.exit(0);
}

const arcString = (v) => JSON.stringify(v).replace(/@/g, "@@");
const arcList = (vals) => (vals.length ? `(list ${vals.map(arcString).join(" ")})` : "nil");

const program = [
  '(load "news.arc")',
  ...(publishNow ? ["(load-news)"] : ["(ensure-newsdirs)", "(ensure-market-backlog)"]),
  '(prn (+ "stored-before=" (len market-backlog*)))',
  ...cleanEntries.map(
    ({ title, url, source, symbols, tags }) =>
      `(backlog-add ${arcString(title)} ${arcString(url)} ${arcString(source)} ${arcList(symbols)} ${arcList(tags)})`,
  ),
  ...(publishNow ? [`(backlog-publish-latest ${cleanEntries.length})`] : []),
  '(prn (+ "stored-after=" (len market-backlog*)))',
  '(prn (+ "pending=" (len:backlog-pending)))',
].join("\n");

const root = resolve(import.meta.dirname, "..");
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
  `Imported ${cleanEntries.length} stories (new=${Number.isFinite(after - before) ? after - before : "?"}, pending=${pending}, publishedNow=${publishNow}).`,
);
