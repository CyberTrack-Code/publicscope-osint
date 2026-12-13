import { expect, test } from "@playwright/test";
import { createHash } from "node:crypto";
import type { SearchResult } from "../../components/types";

const headers = { Origin: "http://127.0.0.1:4319" };

test("owner reconnects with cursor while a second tab stays read-only and cannot Stop", async ({ page, context, request }) => {
  await page.goto("/");
  const watch = await context.newPage();
  await watch.goto("/");
  const launch = await request.post("/api/research-plan", { headers, data: { query: "Research Alex in Boynton" } });
  expect(launch.status()).toBe(200);
  const { id, owner_token } = await launch.json();
  expect(owner_token).toMatch(/^[a-f0-9]{64}$/);
  const start = await page.evaluate(async ({ id, owner_token }) => {
    const controller = new AbortController();
    const body = { run_id: id, owner_token };
    const response = await fetch("/api/search-stream", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: controller.signal,
    });
    const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
    const first = (await reader.read()).value;
    controller.abort();
    const cursor = Number(first!.match(/id: (\d+)/)?.[1] ?? 0);
    // Wait for the interrupted stream to unwind before reopening within the owner lease.
    await reader.cancel().catch(() => undefined);
    void fetch("/api/search-stream", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...body, cursor }),
    }).then(reply => { document.body.dataset.ownerStatus = String(reply.status); return reply.text(); });
    return response.status;
  }, { id, owner_token });
  expect(start).toBe(200);
  await expect(page.locator("body")).toHaveAttribute("data-owner-status", "200");
  await watch.getByRole("button", { name: "Watch active search" }).click();
  await expect(watch.getByText("Read-only view")).toBeVisible();
  expect(await watch.getByRole("button", { name: "Stop discovery" }).count()).toBe(0);
  const denied = await watch.evaluate(async id => (await fetch("/api/discovery-stop", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ run_id: id }),
  })).status, id);
  expect(denied).toBe(403);
  const intruders = await Promise.all(Array.from({ length: 6 }, () =>
    request.post("/api/discovery-stop", { headers, data: { run_id: id } })));
  expect(intruders.every(reply => reply.status() === 403)).toBe(true);
  const current = await request.post("/api/active-discovery", { headers, data: {} });
  expect(await current.json()).toEqual({ run_id: id });
  const wrongToken = await request.post("/api/discovery-stop", { headers, data: { run_id: id, owner_token: "wrong" } });
  expect(wrongToken.status()).toBe(403);
  const stoppedAt = Date.now();
  const stop = await request.post("/api/discovery-stop", { headers, data: { run_id: id, owner_token } });
  expect(stop.ok()).toBeTruthy();
  await expect(watch.getByText(/Partial snapshot \(cancelled\)/)).toBeVisible({ timeout: 1000 });
  const elapsed = Date.now() - stoppedAt;
  const sealed = await request.post("/api/discovery-stop", { headers, data: { run_id: id, owner_token } });
  expect(await sealed.json()).toEqual({ stopped: true, terminal: true });
  const passiveCursor = await request.post("/api/search-stream", { headers, data: { run_id: id, cursor: 0 } });
  const frames = await passiveCursor.text();
  expect(frames.match(/event: result/g)?.length).toBe(1);
  console.log(`V6-G5 Chromium two tabs, owner reconnect, observer Stop 403, idempotent owner Stop, 1 terminal, cancellation ${elapsed}ms`);
});

test("loopback authority covers UI, static resources and stream setup", async ({ page, request }) => {
  await page.goto("/");
  const asset = await page.locator('script[src^="/_next/static"]').first().getAttribute("src");
  for (const path of ["/", asset!, "/api/search-stream"]) {
    const response = await request.get(path, { headers: { Host: "rebind.invalid", Origin: "https://rebind.invalid" } });
    expect([403, 421]).toContain(response.status());
  }
  const foreign = await request.post("/api/search-stream", { headers: { Origin: "https://foreign.invalid" },
    data: { run_id: "a".repeat(32) } });
  expect(foreign.status()).toBe(403);
  console.log("V6-G5 Chromium forged Host denied for page, static asset and SSE; foreign Origin denied");
});

test("disconnecting an observer preserves the run and disconnecting its owner starts the lease", async ({ page, context, request }) => {
  await page.goto("/");
  const observer = await context.newPage();
  await observer.goto("/");
  const plan = await request.post("/api/research-plan", { headers, data: { query: "Research Alex in Boynton" } });
  const { id, owner_token } = await plan.json();
  const ownerStream = await page.evaluate(async ({ id, owner_token }) => {
    const stream = await fetch("/api/search-stream", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ run_id: id, owner_token }),
    });
    return stream.status;
  }, { id, owner_token });
  expect(ownerStream).toBe(200);
  await observer.getByRole("button", { name: "Watch active search" }).click();
  await expect(observer.getByText("Read-only view")).toBeVisible();
  await observer.close();
  const active = async () => (await (await request.post("/api/active-discovery", { headers, data: {} })).json()).run_id;
  expect(await active()).toBe(id);
  const disconnectedAt = Date.now();
  await page.close();
  expect(await active()).toBe(id);
  await expect.poll(active, { timeout: 3500 }).toBeNull();
  const elapsed = Date.now() - disconnectedAt;
  expect(elapsed).toBeGreaterThanOrEqual(1950);
  const snapshot = await request.post("/api/discovery-read", { headers, data: { run_id: id } });
  expect((await snapshot.json()).partial).toBe("cancelled");
  console.log(`V6-G5 Chromium passive disconnect preserved active run; owner disconnect sealed cancelled snapshot after ${elapsed}ms (2s lease)`);
});

test("every Executive Briefing line opens the same atomic citation carried in both dossier formats", async ({ page, request }) => {
  await page.goto("/");
  await page.getByRole("radio", { name: "Offline fixtures" }).check();
  const streamed = page.waitForRequest(request => request.url().endsWith("/api/search-stream"));
  const command = page.getByRole("textbox", { name: "Ask or Search Anything" });
  await command.fill("Alex in Boynton");
  await command.press("Enter");
  const panel = page.getByRole("region", { name: "AI Executive Intelligence Briefing" });
  const { run_id } = (await streamed).postDataJSON();
  await expect(panel).toBeVisible();
  const persisted = await request.post("/api/discovery-read", { headers, data: { run_id } });
  expect(persisted.ok()).toBeTruthy();
  const run: SearchResult = await persisted.json();
  const more = panel.locator("summary");
  if (await more.count()) await more.click();
  const claims = panel.locator(".briefing-claim");
  const lines = run.briefing!.lines;
  expect(lines.length).toBeGreaterThan(0);
  await expect(claims).toHaveCount(lines.length);
  for (const [index, line] of lines.entries()) {
    expect(line.evidence).toHaveLength(1);
    const [fact] = line.evidence;
    await expect(claims.nth(index)).toHaveText(line.text);
    await claims.nth(index).click();
    const drawer = page.getByRole("dialog");
    await expect(drawer.getByText("Record ID", { exact: true }).locator("..").locator("dd")).toHaveText(fact.source.record_id!);
    await expect(drawer.locator("time").first()).toHaveAttribute("datetime", fact.source.retrieved_at);
    await expect(drawer.getByRole("link").first()).toHaveAttribute("href", fact.source.url);
    await page.keyboard.press("Escape");
  }
  const exported = [];
  for (const candidate of run.candidates) {
    const json = await request.post("/api/dossier", { headers, data: { entity_id: candidate.id, format: "json" } });
    expect(json.ok()).toBeTruthy();
    const md = await request.post("/api/dossier", { headers, data: { entity_id: candidate.id, format: "md" } });
    expect(md.ok()).toBeTruthy();
    const markdown = (await md.text()).split("## Executive briefing\n\n")[1]?.split("\n\n")[0] ?? "";
    const dossierLines = (await json.json()).briefing.lines as typeof lines;
    const rows = markdown ? markdown.split("\n") : [];
    expect(rows).toHaveLength(dossierLines.length);
    for (const [index, line] of dossierLines.entries()) {
      const [fact] = line.evidence;
      const row = rows[index].replace(/\\([!-~])/g, "$1");
      expect(row).toBe(`- ${line.text} · ${fact.source.record_id} · ${fact.label} · <${fact.source.url}> · ${fact.source.retrieved_at.replace(/Z$/, "+00:00")}`);
      exported.push(line);
    }
  }
  expect(exported).toHaveLength(lines.length);
  expect(exported).toEqual(expect.arrayContaining(lines));
  const digest = (entries: typeof lines) => createHash("sha256")
    .update(entries.map(entry => JSON.stringify(entry)).sort().join("\n")).digest("hex");
  expect(digest(exported)).toBe(digest(lines));
  console.log(`V6-G4 fixture Executive Briefing ${lines.length} atomic lines, exact field/publisher ID/URL/UTC in SQLite snapshot, Chromium drawer, Markdown and JSON; canonical JSON SHA-256 ${digest(lines)}`);
});

test("320×800 photo-only draft honors orientation and rejects a 4001×4000 header", async ({ page }) => {
  // An 8×4 JPEG with EXIF orientation 6, and a PNG with an oversized header.
  const rotated = Buffer.from("/9j/4AAQSkZJRgABAQAAAQABAAD/4QAiRXhpZgAATU0AKgAAAAgAAQESAAMAAAABAAYAAAAAAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAAEAAgBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAACP/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AP7//2Q==", "base64");
  const oversized = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAD6EAAA+gAQAAAAApxrWRAAAACElEQVR4nAMAAAAAAUgGidIAAAAASUVORK5CYII=", "base64");
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto("/");
  await page.getByText("Saved evidence and photo drafts", { exact: true }).click();
  const input = page.getByLabel("Open local photo draft");
  const search = await page.getByRole("button", { name: "Search local index" }).boundingBox();
  const file = await input.boundingBox();
  expect(file!.y - (search!.y + search!.height)).toBeGreaterThanOrEqual(8);
  await input.setInputFiles({ name: "rotated.jpg", mimeType: "image/jpeg", buffer: rotated });
  const image = page.getByRole("img", { name: "Sanitized local photo draft" });
  await expect(image).toBeVisible();
  await expect.poll(() => image.evaluate(element => {
    const draft = element as HTMLImageElement;
    return [draft.naturalWidth, draft.naturalHeight];
  })).toEqual([4, 8]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  await input.setInputFiles({ name: "oversized.png", mimeType: "image/png", buffer: oversized });
  const alert = page.locator(".local-library").getByRole("alert");
  await expect(alert).toHaveText("The photo exceeds 16 million pixels.");
  await expect(image).toHaveCount(0);
  const contrast = await alert.evaluate(element => {
    const text = getComputedStyle(element).color.match(/\d+/g)!.slice(0, 3).map(Number);
    const surface = getComputedStyle(element.closest("details")!).backgroundColor.match(/[\d.]+/g)!.map(Number);
    const lum = (rgb: number[]) => rgb.map(value => value / 255)
      .map(value => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4)
      .reduce((acc, value, index) => acc + value * [0.2126, 0.7152, 0.0722][index], 0);
    return (lum(surface.slice(0, 3).map(value => value * (surface[3] ?? 1))) + 0.05) / (lum(text) + 0.05);
  });
  expect(contrast).toBeGreaterThanOrEqual(7);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  console.log(`V6-G5 Chromium photo-only 320×800, EXIF-oriented 8×4 JPEG became 4×8, 4001×4000 header rejected, alert contrast ${contrast.toFixed(2)}:1 over black, ≥8 px clearance, zero overflow`);
});

test("malformed live research input cannot create or dispatch a run", async ({ request }) => {
  for (const data of ["{ malformed", JSON.stringify({ query: "x".repeat(400), mode: "live" }),
    JSON.stringify({ query: "Boynton", mode: "live", hops: 4 })]) {
    const response = await request.post("/api/research-plan", {
      headers: { ...headers, "Content-Type": "application/json" }, data,
    });
    expect(response.status()).toBe(422);
  }
  const active = await request.post("/api/active-discovery", { headers, data: {} });
  expect(await active.json()).toEqual({ run_id: null });
  console.log("V6-G6 Chromium malformed JSON, overlong input and undeclared hop rejected with 422; 0 runs dispatched");
});
