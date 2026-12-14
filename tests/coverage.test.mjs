import assert from "node:assert/strict";
import { test } from "node:test";
import { combineEvaluations, wasSearched } from "../components/source-coverage.mjs";
import { readSearchStream } from "../components/search-stream.mjs";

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
