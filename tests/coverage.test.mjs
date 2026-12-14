import assert from "node:assert/strict";
import { test } from "node:test";
import { combineEvaluations, isActiveSource, supplementalCoverage, wasSearched } from "../components/source-coverage.mjs";
import { readSearchStream } from "../components/search-stream.mjs";
import { officialPortalLinks } from "../components/social-links.mjs";

test("source coverage excludes fixture, policy and unavailable outcomes from searched totals", () => {
  const receipts = [
    { provider: "DBPR", status: "cached", count: 1 },
    { provider: "CMS", status: "empty", count: 0 },
    { provider: "GIS", status: "fixture", count: 4 },
    { provider: "Bar", status: "unavailable", count: 0 },
    { provider: "OpenFEC", status: "blocked", count: 0 },
    { provider: "Tavily", status: "policy disabled", count: 0, detail: "Approval required." },
  ];
  assert.equal(receipts.filter(wasSearched).length, 2);
  assert.equal(combineEvaluations(receipts, { status: "searching" }).filter(wasSearched).length, 2);
  assert.equal(combineEvaluations(receipts, { status: "empty" }).filter(wasSearched).length, 3);
  assert.equal(combineEvaluations(receipts, { status: "partial", leads: [{}] }).filter(wasSearched).length, 3);
  assert.equal(combineEvaluations(receipts, { status: "rate-limited" }).at(-1).status, "rate-limited");
  assert.equal(receipts.at(-1).status, "policy disabled");
});

test("official lookups count as active and grouped receipts do not repeat in supplemental coverage", () => {
  const dbpr = { provider: "Florida DBPR", url: "https://example.gov/RE_rgn8.csv", status: "cached", count: 1 };
  const clerk = { provider: "County Clerk", url: "https://example.gov/clerk", status: "manual", count: 0 };
  const groups = [{ provider: "Florida DBPR (All 14 Regions + Trades)", status: "cached", count: 1, receipts: [dbpr] },
    { provider: "Florida Bar", status: "blocked", count: 0, lookup_url: "https://www.floridabar.org/directories/find-mbr/" }];
  assert.equal(groups.filter(isActiveSource).length, 2);
  assert.deepEqual(supplementalCoverage([dbpr, clerk, dbpr, clerk], groups), [clerk]);
});

test("the Chrome batch preview includes only applicable official URLs and deduplicates shared county portals", () => {
  const county = "https://pbcpao.gov/AdvSearch/AdvanceSearch";
  assert.deepEqual(officialPortalLinks([
    { provider: "Florida DOR", lookup_url: county, portal_in_batch: true },
    { provider: "Florida property GIS", lookup_url: county, portal_in_batch: true },
    { provider: "Tavily", portal_in_batch: false },
    { provider: "CMS NPI", lookup_url: "https://npiregistry.cms.hhs.gov/api/?version=2.1", portal_in_batch: true },
  ]), [
    { provider: "Florida DOR", url: county },
    { provider: "CMS NPI", url: "https://npiregistry.cms.hhs.gov/api/?version=2.1" },
  ]);
});

test("a stalled SSE stream releases its reader so the owner can reconnect", async () => {
  let cancelled = false;
  const frames = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode('id: 4\nevent: coverage\ndata: {"provider":"CMS"}\n\n'));
    },
    cancel() { cancelled = true; },
  });
  const events = [];
  await assert.rejects(readSearchStream(new Response(frames, { headers: { "Content-Type": "text/event-stream" } }),
    (event, _data, cursor) => events.push([event, cursor]), { idleTimeoutMs: 10 }), /stopped responding/);
  assert.deepEqual(events, [["coverage", 4]]);
  assert.equal(cancelled, true);
});
