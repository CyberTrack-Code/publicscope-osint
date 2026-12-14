import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import fs from "node:fs/promises";
import path from "node:path";
import { randomBytes } from "node:crypto";

test("worker restart aborts an unsealed stream and preserves committed citations", async ({ page, request }) => {
  const headers = { Origin: "http://127.0.0.1:4319" };
  const post = (route: string, data: object, owner?: string) =>
    request.post(`/api/${route}`, { data, headers: { ...headers, ...(owner ? { "X-PublicScope-Run-Capability": owner } : {}) } });
  const runtime = process.env.PUBLICSCOPE_E2E_RUNTIME!;
  const makePlan = async (query: string) => {
    const response = await post("research-plan", { query });
    expect(response.ok()).toBeTruthy();
    return await response.json() as { id: string; owner_token: string };
  };
  const sealed = await makePlan("Alex in Boynton");
  const body = { run_id: sealed.id };
  const first = await post("search-stream", body, sealed.owner_token);
  expect(first.ok()).toBeTruthy();
  expect(await first.text()).toContain("event: result");
  const snapshot = await (await post("discovery-read", body)).json();
  const candidate = snapshot.candidates[0];
  const index = { text: candidate.name.split(" ")[0] };
  const dossier = { entity_id: candidate.id, format: "json" };
  const before = await (await post("local-index", index)).json();
  const firstFile = await (await post("dossier", dossier)).json();
  delete firstFile.created_at;
  expect(before.length).toBeGreaterThan(0);

  const active = await makePlan("Research Alex in Boynton");
  await page.goto("/");
  const connected = await page.evaluate(async ({ id, owner_token }) => {
    const stream = await fetch("/api/search-stream", {
      method: "POST", headers: { "Content-Type": "application/json", "X-PublicScope-Run-Capability": owner_token },
      body: JSON.stringify({ run_id: id }),
    });
    void stream.text().catch(() => undefined);
    return stream.status;
  }, active);
  expect(connected).toBe(200);
  expect((await post("discovery-stop", { run_id: active.id })).status()).toBe(403);
  expect(await (await post("active-discovery", {})).json()).toEqual({ run_id: active.id });
  const dossiers = path.join(runtime, "dossiers");
  await fs.mkdir(dossiers, { recursive: true });
  const staged = path.join(dossiers, `.${randomBytes(16).toString("hex")}.part`);
  await fs.writeFile(staged, "synthetic interrupted publication", { flag: "wx" });
  await fs.writeFile(path.join(runtime, "chromium-restart"), "", { flag: "wx" });
  await expect.poll(async () => (await post("active-discovery", {})).status() === 200 &&
    (await post("search-stream", { run_id: active.id }, sealed.owner_token)).status() === 404).toBe(true);
  await expect(fs.stat(staged)).rejects.toMatchObject({ code: "ENOENT" });
  expect((await post("discovery-stop", body, sealed.owner_token)).status()).toBe(403);
  expect((await post("search-stream", body, sealed.owner_token)).status()).toBe(403);
  const replay = await post("search-stream", body);
  expect((await replay.text()).split("event: result")[1]).toBe((await first.text()).split("event: result")[1]);
  expect(await (await post("local-index", index)).json()).toEqual(before);
  const secondFile = await (await post("dossier", dossier)).json();
  delete secondFile.created_at;
  expect(secondFile).toEqual(firstFile);
  console.log("Gate 4 / V12-G7 Chromium: worker restart retired owner access and unsealed staging; terminal, FTS and dossier citations replayed unchanged.");
});

async function spacing(page: Page, container: string, selector: string) {
  const issues = await page.locator(container).evaluateAll((groups, filter) => groups.flatMap(group => {
    const controls = [...group.querySelectorAll<HTMLElement>(filter)]
      .filter(element => element.getClientRects().length && element.getBoundingClientRect().height > 1);
    return controls.flatMap((element, index) => controls.slice(index + 1).flatMap(other => {
      const a = element.getBoundingClientRect(), b = other.getBoundingClientRect();
      const horizontal = Math.max(a.left - b.right, b.left - a.right);
      const vertical = Math.max(a.top - b.bottom, b.top - a.bottom);
      return Math.hypot(Math.max(horizontal, 0), Math.max(vertical, 0)) < 8 ?
        [`${element.textContent || element.getAttribute("name")} / ${other.textContent || other.getAttribute("name")}`] : [];
    }));
  }), selector);
  expect(issues).toEqual([]);
}

async function controlContrast(control: ReturnType<Page["locator"]>) {
  return control.evaluate(element => {
    const styles = getComputedStyle(element);
    const luminance = (color: string) => (color.match(/\d+(?:\.\d+)?/g) || []).slice(0, 3)
      .map(value => Number(value) / 255)
      .map(value => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4)
      .reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
    const pair = [luminance(styles.color), luminance(styles.backgroundColor)].sort((a, b) => a - b);
    return (pair[1] + 0.05) / (pair[0] + 0.05);
  });
}

test("analyst ranking, one-click pivot and interactive contrast", async ({ page }) => {
  await page.goto("/");
  const analyst = page.getByRole("combobox", { name: "AI Analyst Mode" });
  await expect(analyst).toHaveValue("auto");
  const contrast = [await controlContrast(analyst)];
  await searchSample(page);
  const top = page.getByRole("article").first();
  await expect(top.getByText("AI Rank #1")).toBeVisible();
  await expect(top.getByText(/Record \[T00\]/)).toBeVisible();
  const pivot = top.getByRole("button", { name: "Search co-filer Matilda Fictionwren" });
  await expect(pivot).toBeVisible();
  contrast.push(await controlContrast(pivot));
  await pivot.focus();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Shift+Tab");
  await expect(pivot).toBeFocused();
  contrast.push(await controlContrast(pivot));
  const outlined = await pivot.evaluate(element => [getComputedStyle(element).outlineStyle, getComputedStyle(element).outlineWidth]);
  expect(outlined).toEqual(["solid", "3px"]);
  await pivot.hover();
  contrast.push(await controlContrast(pivot));
  await page.mouse.down();
  contrast.push(await controlContrast(pivot));
  await page.mouse.move(0, 0);
  await page.mouse.up();
  const pivotPlan = page.waitForRequest(request => request.url().endsWith("/api/smart-plan") &&
    request.postDataJSON()?.full_name === "Matilda Fictionwren");
  await pivot.click();
  await pivotPlan;
  await expect(page.getByRole("textbox", { name: "Full name" })).toHaveValue("Matilda Fictionwren");
  await expect(page.getByText("Abstained · no match")).toBeVisible();
  const submit = page.getByRole("button", { name: "Search records" });
  contrast.push(await controlContrast(submit));
  await submit.hover();
  contrast.push(await controlContrast(submit));
  for (const ratio of contrast) expect(ratio).toBeGreaterThanOrEqual(7);
  console.log(`PS4/PS5 Chromium AI rank, cited co-filer pivot posts immediately; normal/hover/focus/active text min ${Math.min(...contrast).toFixed(2)}:1`);
});

test("last name, full name and duplicate citations use the unified query form", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("radio", { name: "Offline fixtures" }).check();
  await page.getByRole("textbox", { name: "Last name" }).fill("Marshlark");
  await page.getByRole("textbox", { name: "City", exact: true }).fill("Boca Raton, FL");
  await page.getByRole("button", { name: "Search records" }).click();
  await expect(page.getByRole("article")).toHaveCount(4);
  await page.getByRole("textbox", { name: "Last name" }).clear();
  await page.getByText("Additional match criteria").click();
  await page.getByRole("textbox", { name: "Full name" }).fill("Alex Cloudwillow");
  await page.getByRole("button", { name: "Search records" }).click();
  const card = page.getByRole("article", { name: "Alex Cloudwillow" });
  await expect(card).toBeVisible();
  await card.locator(".name-fact").click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByText("Duplicate observation")).toBeVisible();
  await expect(drawer.getByRole("link", { name: "https://publicscope-fixture.invalid/dbpr/copy-b" })).toBeVisible();
  console.log("PS2/PS3 Chromium surname + city, full name + city, and exact cited duplicate lineage passed");
});

async function searchSample(page: Page) {
  await page.getByRole("button", { name: "Load sample" }).click();
  await page.getByRole("button", { name: "Search records" }).click();
  await expect(page.getByRole("article").first()).toBeVisible();
}

for (const [width, height] of [[320, 800], [1440, 900]]) {
  test(`deductive board, conflicts and cited timeline at ${width}×${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.goto("/");
    await page.getByRole("radio", { name: "Offline fixtures" }).check();
    await page.getByRole("textbox", { name: "First name", exact: true }).fill("Cora");
    await page.getByRole("textbox", { name: "Last name", exact: true }).fill("Meridian");
    await page.getByRole("textbox", { name: "City", exact: true }).fill("Lakeland");
    await page.getByRole("textbox", { name: "ZIP", exact: true }).fill("33801");
    await page.getByRole("button", { name: "Search records" }).click();
    const card = page.getByRole("article", { name: "Cora June Meridian" }).first();
    const tab = card.getByRole("tab", { name: "Connect the Dots" });
    await tab.click();
    await tab.press("ArrowRight");
    const boardTab = card.getByRole("tab", { name: "Evidence Board" });
    await expect(boardTab).toBeFocused();
    await expect(boardTab).toHaveAttribute("aria-selected", "true");
    const board = card.getByRole("region", { name: "Evidence string-board" });
    const pins = board.getByRole("list", { name: "Pinned evidence" });
    await expect(pins.getByRole("button", { name: /License.*PK-L-17/i })).toBeVisible();
    const conflict = board.getByRole("list", { name: "Deductive threads" }).getByRole("button", { name: /Conflict veto/ }).first();
    await conflict.focus();
    await page.keyboard.press("Enter");
    const drawer = page.getByRole("dialog");
    await expect(drawer.getByText("Additional citations")).toBeVisible();
    await expect(drawer.getByText("Cora Jane Meridian", { exact: false }).first()).toBeVisible();
    await expect(drawer.getByRole("link", { name: "PK-L-43" })).toHaveAttribute("href", "https://publicscope-fixture.invalid/dbpr/PK-L-43");
    await page.keyboard.press("Escape");
    await expect(conflict).toBeFocused();
    const pin = pins.getByRole("button", { name: /License.*PK-L-17/i });
    await pin.focus();
    await pin.press("Space");
    await expect(drawer.getByRole("link").first()).toHaveAttribute("href", "https://publicscope-fixture.invalid/dbpr/PK-L-17");
    await page.keyboard.press("Escape");
    await expect(pin).toBeFocused();
    await card.getByText("Deductive case narrative", { exact: true }).click();
    for (const phase of ["Observe", "Hypothesize", "Cross-Examine", "Reconstruct"]) {
      await expect(card.locator(".deduction-steps").getByText(phase, { exact: true })).toBeVisible();
    }
    await card.getByText("Chronological timeline", { exact: true }).click();
    const dates = await card.locator(".timeline-date").allTextContents();
    expect(dates).toEqual([...dates].sort());
    expect(dates).toContain("2023-02-17");
    expect(dates).not.toContain("2021-04-09");
    expect(dates).toContain("2024-06-03");
    await card.getByText("Investigative next moves", { exact: true }).click();
    await expect(card.getByRole("button", { name: "Search co-grantee Mila Examplefern" })).toBeVisible();
    await spacing(card.page(), ".board-pins", "button");
    await spacing(card.page(), ".board-threads", "button");
    await spacing(card.page(), ".case-timeline", ":scope > li");
    await spacing(card.page(), ".deduction-steps", "li > button, li > a");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    expect(await controlContrast(pin)).toBeGreaterThanOrEqual(7);
    expect(await controlContrast(conflict)).toBeGreaterThanOrEqual(7);
    console.log(`v4 ${width}×${height}: cited board pins and conflict threads, keyboard focus return, sorted timeline, ≥8 px clearance`);
  });
}

for (const [width, height] of [[320, 800], [1440, 900]]) {
  test(`sparse discovery, manual index preview and provenance at ${width}×${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    const outgoing: string[] = [];
    page.on("request", request => {
      if (!request.url().startsWith("http://127.0.0.1:4319/")) outgoing.push(request.url());
    });
    await page.goto("/");
    await page.getByRole("button", { name: "Load sample" }).click();
    await expect(page.getByRole("checkbox", { name: "Robert" })).toBeChecked();
    await spacing(page, ".sparse-criteria", "label");
    await spacing(page, ".search-primary", "input");
    await spacing(page, ".search-actions", "button");
    await page.getByRole("checkbox", { name: "Robert" }).uncheck();
    await page.getByRole("button", { name: "Search records" }).click();
    await expect(page.getByRole("article", { name: "Bob N. Cloudberry" })).toBeVisible();
    await expect(page.getByRole("article", { name: "Robert Miles Valefinch" })).toHaveCount(0);
    await expect(page.locator(".search-skeleton")).toHaveCount(0);
    await page.getByRole("checkbox", { name: "Robert" }).check();
    await page.getByRole("button", { name: "Search records" }).click();
    const card = page.getByRole("article", { name: "Robert Miles Valefinch" }).first();
    await expect(card.getByText("Corroborated", { exact: true })).toBeVisible();
    await card.getByText("Hop-by-hop evidence").click();
    const hop = card.getByRole("button", { name: /Hop 3.*instrument-A10/ });
    await hop.focus();
    await page.keyboard.press("Enter");
    const drawer = page.getByRole("dialog");
    await expect(drawer.getByText("Hop 3 · replay")).toBeVisible();
    await expect(drawer.getByText("Filing-A10", { exact: true })).toBeVisible();
    await expect(card.getByText("AI Rank #1")).toBeVisible();
    await expect(drawer.locator("time")).toHaveText("2026-12-08 00:00:00 UTC");
    await page.keyboard.press("Escape");
    await expect(hop).toBeFocused();
    await card.getByRole("tab", { name: "Web presence" }).click();
    await card.getByText("Preview public index searches").click();
    const shortcut = card.getByRole("link", { name: "Open LinkedIn index search" });
    await expect(shortcut).toHaveAttribute("rel", "noopener noreferrer");
    const url = new URL((await shortcut.getAttribute("href"))!);
    expect(url.origin).toBe("https://www.linkedin.com");
    expect(url.searchParams.get("keywords")).toBe("Robert Miles Valefinch Boca Raton");
    await expect(card.getByText("Robert Miles Valefinch Boca Raton", { exact: true }).last()).toBeVisible();
    const peopleLink = card.getByRole("link", { name: "LinkedIn name and location search" });
    await expect(peopleLink).toHaveAttribute("href", /^https:\/\/www\.linkedin\.com\/search\/results\/people\/\?keywords=/);
    const videoLink = card.getByRole("link", { name: "Public videos", exact: true });
    await expect(videoLink).toHaveAttribute("href", /^https:\/\/www\.youtube\.com\/results\?search_query=/);
    await expect(card.getByRole("link", { name: "TikTok #bocaraton" })).toHaveAttribute("href", "https://www.tiktok.com/tag/bocaraton");
    await spacing(page, ".candidate-grid", "article");
    await spacing(page, ".summary-strip", ":scope > div");
    await spacing(page, ".analyst-pivots", ":scope > div");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.getByRole("button", { name: "Solid surfaces" }).click();
    expect(await page.locator(".search").evaluate(el => getComputedStyle(el).backgroundColor)).toBe("rgb(255, 255, 255)");
    expect(outgoing).toEqual([]);
    console.log(`PS5 ${width}×${height} no overflow; ≥8 px search, aliases, actions, summary, cards and pivot groups; keyboard drawer return; 0 third-party browser requests`);
  });
}

test("live coverage renders during the SSE stream and Stop yields a partial snapshot", async ({ page }) => {
  const id = "f".repeat(32);
  const owner = "d".repeat(64);
  await page.route("**/api/smart-plan", route => route.fulfill({ json: { id, variants: ["Bob", "Robert"], city: "Boca Raton",
    owner_token: owner,
    state: "FL", county: "Palm Beach", county_fips: "12099", zip_code: "33432",
    recipients: [{ provider: "Florida DBPR", fields: "H1 public CSV" }] } }));
  await page.route("**/api/discovery-stop", route => {
    expect(route.request().postDataJSON()).toEqual({ run_id: id, owner_epoch: 0 });
    expect(route.request().headers()["x-publicscope-run-capability"]).toBe(owner);
    return route.fulfill({ json: { stopped: true } });
  });
  await page.addInitScript(runId => {
    const original = window.fetch;
    const encoder = new TextEncoder();
    let stream: ReadableStreamDefaultController<Uint8Array> | undefined;
    const send = (event: string, data: unknown) => stream?.enqueue(encoder.encode("event: " + event + "\ndata: " +
      JSON.stringify(data) + "\n\n"));
    window.fetch = async (input, init) => {
      if (input === "/api/search-stream") {
        return new Response(new ReadableStream({
          start(controller) {
            stream = controller;
            send("progress", { stage: "Seed", leads: [], outgoing: [
              { hop: 1, provider: "Florida DBPR", url: "https://www2.myfloridalicense.com/robots.txt" },
            ] });
            send("coverage", { provider: "Florida DBPR", family: "Licenses and identifiers", count: 2, status: "ok" });
          },
        }), { headers: { "Content-Type": "text/event-stream" } });
      }
      const response = await original(input, init);
      if (input === "/api/discovery-stop" && response.ok) {
        send("result", { id: runId, mode: "live", partial: "cancelled", status: "abstained no-match",
          candidates: [], coverage: [] });
        stream?.close();
      }
      return response;
    };
  }, id);
  await page.goto("/");
  await page.getByRole("button", { name: "Load sample" }).click();
  await page.getByRole("radio", { name: "Live public registries" }).check();
  await page.getByRole("checkbox", { name: /confirm a lawful purpose/ }).check();
  await page.getByRole("button", { name: "Preview live search" }).click();
  await expect(page.getByRole("region", { name: "Live query preview" })).toContainText("Bob, Robert · Boca Raton");
  await expect(page.getByText("Florida DBPR · 2 hits")).toHaveCount(0);
  await page.getByRole("button", { name: "Start live discovery" }).click();
  await expect(page.getByText("Florida DBPR · 2 hits")).toBeVisible();
  const selector = page.getByRole("combobox", { name: "AI Analyst Mode" });
  await expect(selector).toBeDisabled();
  expect(await controlContrast(selector)).toBeGreaterThanOrEqual(7);
  await expect(page.locator(".summary-strip > div").filter({ hasText: "Licenses" }).locator("dd")).toHaveText("2");
  await page.locator("details[aria-label='Outbound requests'] > summary").click();
  await expect(page.getByText("https://www2.myfloridalicense.com/robots.txt")).toBeVisible();
  await page.getByRole("button", { name: "Stop discovery" }).click();
  await expect(page.getByText(/Partial snapshot \(cancelled\)/)).toBeVisible();
  console.log("PS1/PS2 Chromium SSE: consent preview, 2 hits before terminal event, exact queued URL and Stop partial");
});

test("Terra Co-Pilot narrows an active search and Connect the Dots cites records and signed-out video pins", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("radio", { name: "Offline fixtures" }).check();
  const command = page.getByRole("textbox", { name: "Ask or Search Anything" });
  await command.fill("alex in boynton beach");
  await command.press("Enter");
  const copilot = page.getByRole("region", { name: "Terra Co-Pilot: Optional Narrow-Down" });
  const firstChoice = copilot.locator("button[aria-pressed]").first();
  await expect(firstChoice).toBeVisible();
  await expect(page.getByRole("heading", { name: /Searching local fixtures/ })).toBeVisible();
  await firstChoice.click();
  await expect(firstChoice).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("region", { name: "AI Executive Intelligence Briefing" })).toBeVisible();
  await expect(firstChoice).toHaveAttribute("aria-pressed", "true");
  await copilot.getByRole("button", { name: "Clear filters" }).click();
  const parcel = page.getByRole("region", { name: "Parcel context SYNTH-PBC-001" }).first();
  await expect(parcel.getByText("Same-Street & Subdivision Roll Context")).toBeVisible();
  await parcel.getByRole("button", { name: "Parcel SYNTH-PBC-001" }).click();
  await expect(page.getByRole("dialog").getByRole("link").first())
    .toHaveAttribute("href", /^https:\/\/publicscope-fixture\.invalid\//);
  await page.keyboard.press("Escape");
  const card = page.locator("article.candidate").first();
  await card.getByRole("tab", { name: "Evidence Board" }).click();
  await card.getByText("Assisted Browser Capture").click();
  const capture = card.locator("details.access-tools");
  const video = "https://www.youtube.com/watch?v=abc123ABC_X";
  await capture.getByLabel("Exact public record URL").fill(video);
  await capture.getByLabel("Publisher record ID").fill("abc123ABC_X");
  await capture.getByLabel("Reported field").selectOption("Public video title");
  await capture.getByLabel("Reported value").fill("Sailboat Repair #Woodwork");
  await capture.getByLabel("I saw this unrestricted public record while signed out.").check();
  await capture.getByRole("button", { name: "Review capture" }).click();
  await capture.getByRole("button", { name: "Confirm and pin" }).click();
  await expect(capture.getByText("Operator attestation pinned.")).toBeVisible();
  await card.getByRole("tab", { name: "Connect the Dots" }).click();
  const summary = card.getByRole("region", { name: "AI Intelligence Summary" });
  await expect(summary.locator(".briefing-lines a").first()).toHaveAttribute("href", /^https:\/\/publicscope-fixture\.invalid\//);
  await expect(summary.getByRole("link", { name: /Sailboat Repair/ })).toHaveAttribute("href", video);
});

test("ready Tavily sends the previewed subject query and pins leads with zero registry candidates", async ({ page }) => {
  const query = "Browser Fixture Boynton Beach";
  let calls = 0;
  let releaseTavily = () => {};
  const waiting = new Promise<void>(resolve => { releaseTavily = resolve; });
  await page.route("**/api/search-stream", route => route.fulfill({
    contentType: "text/event-stream",
    body: "event: result\ndata: " + JSON.stringify({ id: "empty-registries", mode: "live", coverage: [], candidates: [] }) + "\n\n",
  }));
  await page.route("**/api/licensed-provider", async route => {
    const body = route.request().postDataJSON();
    expect(body).toEqual({ provider: "tavily", operation: "status" });
    await route.fulfill({ json: { status: "ready", subject_search: true } });
  });
  await page.route("**/api/tavily-run", async route => {
    expect(route.request().postDataJSON()).toMatchObject({ run_id: expect.stringMatching(/^[a-f0-9]{32}$/) });
    expect(route.request().headers()["x-publicscope-run-capability"]).toMatch(/^[a-f0-9]{64}$/);
    calls++;
    await waiting;
    await route.fulfill({ json: { status: "ok", expires_at: new Date(Date.now() + 15 * 60_000).toISOString(), leads: [{
      title: "Browser Fixture mention", url: "https://example.org/subject-mention",
      source: { provider: "Tavily", url: "https://api.tavily.com/search", retrieved_at: new Date().toISOString() },
    }] } });
  });
  try {
    await page.goto("/");
    const webToggle = page.getByRole("checkbox", { name: "Include live web leads from Tavily" });
    await expect(webToggle).toBeChecked();
    await page.getByRole("textbox", { name: "Ask or Search Anything" }).fill("browser fixture in boynton beach");
    await page.getByRole("checkbox", { name: /confirm a lawful purpose/ }).check();
    await page.getByRole("button", { name: "Preview live search" }).click();
    const preview = page.getByRole("region", { name: "Live query preview" });
    await expect(preview.getByText(query, { exact: true })).toBeVisible();
    await expect(preview.getByText(/WUSF · visible Chrome/)).toHaveCount(0);
    expect(calls).toBe(0);
    await preview.getByRole("button", { name: "Start live discovery" }).click();
    await expect.poll(() => calls).toBe(1);
    await expect(page.getByText(/No candidates in the records searched/)).toBeVisible();
    await expect(page.locator("article.candidate")).toHaveCount(0);
    const tavily = page.getByRole("region", { name: "Tavily live web leads" });
    await expect(tavily.getByText(/Searching Tavily/)).toBeVisible();
    await expect(page.getByRole("region", { name: "Live Chrome Co-Pilot" })).toHaveCount(0);
    releaseTavily();
    await expect(tavily.getByRole("link", { name: "Browser Fixture mention" })).toBeVisible();
    const pin = tavily.getByRole("button", { name: "Pin to Evidence Board" });
    const board = page.getByRole("region", { name: "Evidence Board web leads" });
    await pin.click();
    await expect(pin).toHaveAttribute("aria-pressed", "true");
    await expect(board.getByRole("link", { name: "Browser Fixture mention" })).toHaveAttribute("href", "https://example.org/subject-mention");
    await expect(board.getByRole("link", { name: "Tavily" })).toHaveAttribute("href", "https://api.tavily.com/search");
    await expect(board.locator("time")).toContainText("UTC");
    await pin.click();
    await expect(board).toHaveCount(0);
    await pin.click();
    await webToggle.uncheck();
    await expect(tavily).toHaveCount(0);
    await expect(board).toHaveCount(0);
    await page.unroute("**/api/search-stream");
    await page.getByRole("button", { name: "Preview live search" }).click();
    await expect(preview).toBeVisible();
    await expect(preview.getByText(query, { exact: true })).toHaveCount(0);
    await preview.getByRole("button", { name: "Start live discovery" }).click();
    await expect(page.locator("article.candidate").first()).toBeVisible();
    expect(calls).toBe(1);
  } finally {
    releaseTavily();
  }
});

test("live Chrome pauses without blocking sources and pins public context beside interactive parcel evidence", async ({ page, request }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await page.route("https://services.arcgisonline.com/**", route => route.abort());
  await page.goto("/");
  await page.getByRole("textbox", { name: "Ask or Search Anything" }).fill("browser fixture in boynton beach");
  await page.getByLabel("I confirm a lawful purpose and an adult subject for this live search.").check();
  await page.getByRole("button", { name: "Preview live search" }).click();
  const preview = page.getByRole("region", { name: "Live query preview" });
  await expect(preview).toBeVisible();
  await expect(preview.getByText(/WUSF · visible Chrome/)).toHaveCount(0);
  await page.getByRole("button", { name: "Open in Chrome Co-Pilot", exact: true }).click();
  await expect(preview.getByText(/WUSF · visible Chrome/)).toBeVisible();
  await preview.getByRole("button", { name: /Start|Run/ }).click();
  const chrome = page.getByRole("region", { name: "Live Chrome Co-Pilot" });
  await expect(chrome.getByText(/Chrome needs your help/)).toBeVisible();
  await expect(page.getByRole("heading", { name: /Searching public registries/ })).toBeVisible();
  await expect(page.getByRole("region", { name: "AI Executive Intelligence Briefing" })).toBeVisible();
  const denied = await request.post("/api/chrome-copilot/resume", { headers: { Origin: "http://127.0.0.1:4319" },
    data: { run_id: "a".repeat(32) } });
  expect(denied.status()).toBe(403);
  await chrome.getByRole("button", { name: /Take Control in Chrome/ }).click();
  await chrome.getByRole("button", { name: "Pin to Evidence Board & Update Terra Summary" }).click();
  const card = page.locator("article.candidate").first();
  await expect(card.getByRole("region", { name: "Satellite and Google Earth parcel explorer" })).toBeVisible();
  await card.getByRole("tab", { name: "Connect the Dots" }).click();
  await expect(card.getByRole("region", { name: "AI Intelligence Summary" }).getByRole("link", { name: "Public browser fixture headline" }))
    .toHaveAttribute("href", "https://www.wusf.org/local/2025-06-14/browser-fixture");
  const map = card.getByRole("region", { name: "Satellite and Google Earth parcel explorer" });
  await map.getByRole("combobox", { name: "Parcel", exact: true }).selectOption("FIXTURE-2");
  await expect(map.getByRole("button", { name: /Independent Example LLC/ })).toBeVisible();
  await expect(map.getByRole("link", { name: "Open in Google Earth 3D" })).toHaveAttribute("href",
    "https://earth.google.com/web/@26.5253,-80.0698,120a,350d,35y,0h,45t,0r");
  await expect(map.locator("img").first()).toHaveAttribute("src", /World_Imagery\/MapServer\/tile\/17\//);
  await map.getByRole("button", { name: "Hide satellite imagery" }).click();
  await expect(map.locator("img")).toHaveCount(0);
  await map.getByRole("button", { name: "Load satellite imagery" }).click();
  await expect(map.locator("img").first()).toHaveAttribute("src", /World_Imagery\/MapServer\/tile\/17\//);
  await map.getByRole("button", { name: "Zoom in" }).click();
  await expect(map.locator("img").first()).toHaveAttribute("src", /World_Imagery\/MapServer\/tile\/18\//);
  await expect(card.getByRole("button", { name: /Inspect edge.*Independent Example LLC/ })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
});

for (const [width, height] of [[1440, 900], [320, 800]]) {
  test(`startup sync, live preview and release UI at ${width}×${height}`, async ({ page, request, context }) => {
    await page.setViewportSize({ width, height });
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    page.on("console", message => {
      if (message.type() === "error" || /hydration/i.test(message.text())) errors.push(`${message.location().url} ${message.text()}`);
    });
    const image = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAQAAAADCAIAAAA7ljmRAAAAE0lEQVR4nGMUqdrIAANMcBY6BwAuGgFF/P+BjwAAAABJRU5ErkJggg==", "base64");
    await page.route("https://services.arcgisonline.com/**", route => route.fulfill({ contentType: "image/png", body: image }));
    const headers = { Origin: "http://127.0.0.1:4319" };
    const lead = { title: "Public mention for the browser replay", url: "https://example.org/browser-replay",
      source: { provider: "Tavily", url: "https://api.tavily.com/search", retrieved_at: "2026-12-08T00:00:00Z" } };
    const topics: string[] = [];
    await page.route("**/api/licensed-provider", route => {
      const body = route.request().postDataJSON();
      expect(body).toEqual({ provider: "tavily", operation: "status" });
      return route.fulfill({ json: { status: "ready", subject_search: true } });
    });
    await page.route("**/api/tavily-run", route => {
      const body = route.request().postDataJSON();
      expect(body).toMatchObject({ run_id: expect.stringMatching(/^[a-f0-9]{32}$/) });
      topics.push(body.topic);
      return route.fulfill({ json: body.topic === "news" ? { status: "empty" } : { status: "ok", leads: [lead] } });
    });

    await page.goto("/");
    await expect(page.locator(".sync-pill")).toContainText("17 registered sources");
    await expect.poll(async () => {
      const response = await request.post("/api/snapshot-search", { headers, data: { text: "BK543", exact_id: true } });
      return ((await response.json()) as { publisher_id: string }[]).some(row => row.publisher_id === "BK543");
    }).toBe(true);
    await expect(page.getByRole("checkbox", { name: "Include live web leads from Tavily" })).toBeChecked();
    await page.getByRole("textbox", { name: "Ask or Search Anything" }).fill("Browser Fixture in Boynton Beach");
    await page.getByRole("checkbox", { name: /confirm a lawful purpose/ }).check();
    await page.getByRole("button", { name: "Preview live search" }).click();
    const preview = page.getByRole("region", { name: "Live query preview" });
    await expect(preview.getByText("Browser Fixture Boynton Beach", { exact: true })).toBeVisible();
    expect(topics).toEqual([]);
    await preview.getByRole("button", { name: /Start|Run/ }).click();
    await expect(page.locator(".search-skeleton")).toBeVisible();
    const card = page.locator("article.candidate").first();
    await expect(card).toBeVisible();
    await expect(page.locator(".search-skeleton")).toHaveCount(0);
    const map = card.getByRole("region", { name: "Satellite and Google Earth parcel explorer" });
    await expect(map.getByRole("button", { name: "Hide satellite imagery" })).toBeVisible();
    await map.getByRole("button", { name: "Zoom in" }).click();
    await map.getByRole("combobox", { name: "Parcel", exact: true }).selectOption("FIXTURE-2");
    await expect(map.getByRole("link", { name: "Open in Google Earth 3D" })).toHaveAttribute("href", /26\.5253,-80\.0698/);
    await map.getByRole("button", { name: "Map provenance" }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(map.getByRole("button", { name: "Map provenance" })).toBeFocused();
    await card.getByRole("tab", { name: "Connect the Dots" }).click();
    await expect(card.getByRole("region", { name: "AI Intelligence Summary" })).toBeVisible();

    const tavily = page.getByRole("region", { name: "Tavily live web leads" });
    await expect(tavily.getByText("Tavily Live", { exact: true })).toBeVisible();
    await tavily.getByRole("button", { name: "Pin to Evidence Board" }).click();
    await expect(tavily.getByRole("status").filter({ hasText: "Pinned" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Evidence Board web leads" }).getByRole("link", { name: lead.title })).toBeVisible();
    await expect.poll(() => topics).toEqual(["general", "news"]);
    const launch = page.getByRole("button", { name: "Open All Official Portals in Chrome" });
    await expect(launch).toBeVisible();
    await spacing(page, ".coverage-launch", "button,span");
    expect(await controlContrast(launch)).toBeGreaterThanOrEqual(7);
    await launch.click();
    await expect(page.locator(".coverage-launch").getByRole("status")).toHaveText(/Opened (?:[7-9]|1[0-7]) official portals in Chrome/);
    await page.getByText("Coverage & Direct Lookup", { exact: true }).click();
    const evaluations = page.getByRole("region", { name: "Registered source evaluations" });
    await expect(evaluations.getByRole("heading")).toHaveText("17 source groups evaluated");
    await expect(evaluations.locator("dt")).toHaveCount(17);
    await expect(evaluations.getByText("The Bar provides non-exempt membership extracts by request.")).toBeVisible();
    await expect(page.locator(".coverage > summary")).toContainText("17 of 17 source groups evaluated & active");
    await expect(evaluations.getByText("Florida DBPR (All 14 Regions + Trades)", { exact: true })).toHaveCount(1);
    await expect(evaluations.getByText(/Lookup did not finish/)).toHaveCount(0);
    await expect(evaluations.getByText("Ready · 1-Click Portal", { exact: true }).first()).toBeVisible();
    await expect(evaluations.getByText(/Outside this search|Setup or approval required|Automated access blocked/)).toHaveCount(0);
    await card.getByRole("tab", { name: "Evidence Board" }).click();
    await expect(card.getByRole("list", { name: "Pinned evidence" })).toBeVisible();
    await card.getByRole("button", { name: "Copy summary", exact: true }).click();
    await expect(card.getByRole("status").filter({ hasText: /^Copied$/ })).toBeVisible();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toContain("Browser Fixture");
    const exportFile = page.waitForEvent("download");
    await card.getByRole("button", { name: "Export dossier" }).click();
    await expect((await exportFile).suggestedFilename()).toMatch(/^publicscope-.*\.md$/);

    for (const solid of [false, true]) {
      if (solid) await page.getByRole("button", { name: /High-Contrast Solid Mode/ }).click();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      for (const selector of [".header-inner", ".command-actions", ".dossier-tabs", ".evidence-actions", ".export-controls", ".briefing-lines > li"]) {
        await spacing(page, selector, "button, select, a");
      }
      await spacing(page, ".parcel-map-viewport", ".parcel-marker");
      for (const selector of [".sync-pill", ".strategist-status", ".display-toggle", ".export-controls button"]) {
        expect(await controlContrast(page.locator(selector).first())).toBeGreaterThanOrEqual(7);
      }
      const audit = await new AxeBuilder({ page }).withRules(["color-contrast-enhanced"]).analyze();
      expect(audit.violations.flatMap(issue => issue.nodes.map(node => node.target.join(" ")))).toEqual([]);
      await page.screenshot({ path: test.info().outputPath(`release-${width}x${height}-${solid ? "solid" : "glass"}.png`) });
    }
    await page.getByText("Saved case bookmarks and recent searches", { exact: true }).click();
    const shelf = page.locator(".case-shelf");
    await shelf.getByRole("button", { name: "Bookmark current query" }).click();
    await expect(shelf.getByRole("status")).toHaveText("Case bookmark saved locally.");
    expect(errors).toEqual([]);
  });
}

test("a published reverse phone stays in the cited local lane and offers clipboard copy", async ({ page }) => {
  const phone = "(561) 555-0199";
  await page.route("**/api/snapshot-search", async route => {
    expect(route.request().postDataJSON()).toEqual({ text: "5615550199", phone: true });
    await route.fulfill({ json: [{ name: "Example Practice", role: "Practice", city: "Miami", county: "Miami-Dade",
      status: "Current", organization: "", context: {}, locator: "CSV record 7", phone,
      publisher_id: "FIXTURE001", source: { unit: "mqa:fixture", publication: "2026-01-01",
        publisher: "Florida Health MQA", artifact_url: "https://www.floridahealth.gov/fixture.csv",
        retrieved_at: "2026-01-01T00:00:00Z" } }] });
  });
  const external: string[] = [];
  page.on("request", request => {
    if (!request.url().startsWith("http://127.0.0.1:4319/")) external.push(request.url());
  });
  await page.goto("/");
  const search = page.getByRole("textbox", { name: "Ask or Search Anything" });
  await search.fill("+1 (561) 555-0199");
  await search.press("Enter");
  const result = page.getByRole("region", { name: "Published registry phone matches" });
  await expect(result.getByText(`Published Business / Registry Phone · ${phone}`)).toBeVisible();
  await expect(result.getByRole("button", { name: "Copy Phone" })).toBeVisible();
  await expect(result.getByText(/FIXTURE001.*CSV record 7/)).toBeVisible();
  await expect(result.getByRole("link", { name: "Florida Health MQA artifact" }))
    .toHaveAttribute("href", "https://www.floridahealth.gov/fixture.csv");
  expect(external).toEqual([]);
});

test("Connect Provider shows Terra verification without returning the submitted key", async ({ page }) => {
  const fixtureKey = "fixture-api-value";
  await page.route("**/api/terra-provider", async route => {
    expect(route.request().postDataJSON()).toEqual({ operation: "connect", consent: true, key: fixtureKey });
    await route.fulfill({ json: { status: "ready", model: "gpt-6.1-terra" } });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Connect provider" }).click();
  const panel = page.getByRole("dialog", { name: "Connect provider" });
  await panel.getByLabel("OpenAI project API key").fill(fixtureKey);
  await panel.getByRole("button", { name: "Test & Activate Terra" }).click();
  await expect(panel.getByText("Ready · gpt-6.1-terra", { exact: true })).toBeVisible();
  await expect(panel.getByLabel("OpenAI project API key")).toHaveValue("");
});

test("sparse routes reject cross-origin POSTs and explain unsupported geography", async ({ page, request }) => {
  const denied = await request.post("/api/smart-plan", { headers: { Origin: "https://example.invalid" },
    data: { first_name: "Bob", city: "Boca Raton" } });
  expect(denied.status()).toBe(403);
  await page.goto("/");
  await page.getByRole("radio", { name: "Offline fixtures" }).check();
  await page.getByRole("textbox", { name: "First name", exact: true }).fill("Alex");
  await page.getByRole("textbox", { name: "City", exact: true }).fill("Unknown City");
  await page.getByRole("button", { name: "Search records" }).click();
  await expect(page.locator(".results").getByRole("alert")).toContainText("do not identify a supported Florida locality");
});

for (const [width, height] of [[320, 800], [1440, 900]]) {
  test(`search, source drawer and layout at ${width}×${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    const violations: string[] = [];
    page.on("pageerror", error => violations.push(error.message));
    page.on("console", message => {
      if (/content security policy|hydration/i.test(message.text())) violations.push(message.text());
    });
    const response = await page.goto("/");
    expect(response?.headers()["content-security-policy"]).toContain("'strict-dynamic'");
    await expect(page.getByRole("heading", { name: "Public records search" })).toBeVisible();
    await page.getByText("Additional match criteria").click();

    await spacing(page, ".search-primary", "input");
    await spacing(page, ".advanced-fields", "input");
    await spacing(page, ".mode-picker", "label");
    await spacing(page, ".search-actions", "button");
    await spacing(page, ".header-inner", "a,button,select");
    await searchSample(page);
    await expect(page.getByText("Synthetic fixtures")).toBeVisible();
    await expect(page.getByRole("article").first()).toBeVisible();
    await spacing(page, ".export-controls", "button,select");
    await spacing(page, ".fact-groups", "summary");
    await spacing(page, ".candidate-grid", "article");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);

    const entry = page.getByRole("article").first().locator(".name-fact");
    await entry.click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Close provenance" })).toBeFocused();
    await expect(dialog.locator("time")).toHaveText("2026-12-08 00:00:00 UTC");
    await expect(dialog.getByRole("link").first()).toHaveAttribute("href", /^https:\/\/publicscope-fixture\.invalid\//);
    await expect(dialog.getByText(/Match confidence for this record/)).toBeVisible();
    expect(await dialog.evaluate(element => (element as HTMLElement).offsetWidth)).toBeLessThanOrEqual(width);
    await page.screenshot({ path: test.info().outputPath(`v132-provenance-${width}x${height}.png`) });
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(entry).toBeFocused();
    expect(violations).toEqual([]);
  });
}

test("exports Markdown and JSON and reports unavailable sources", async ({ page }) => {
  await page.goto("/");
  await searchSample(page);
  const first = page.getByRole("article").first();
  const button = first.getByRole("button", { name: "Export dossier" });
  const analystLinks = first.locator(".analyst-citations a");
  const pivotLinks = first.locator(".analyst-pivots small a");
  for (const format of ["md", "json"]) {
    await first.getByRole("combobox").selectOption(format);
    const waiting = page.waitForEvent("download");
    await button.click();
    const download = await waiting;
    const disk = await download.path();
    expect(download.suggestedFilename()).toMatch(new RegExp(`^publicscope-[0-9a-f]{32}\\.${format}$`));
    const content = await fs.readFile(disk!, "utf8");
    if (format === "json") {
      const data = JSON.parse(content);
      expect(data.mode).toBe("offline");
      expect(data.candidate.ai_rank).toBe(1);
      expect(data.candidate.ai_citations[0].source.url).toMatch(/^https:/);
      for (const [index, cited] of data.candidate.ai_citations.entries()) {
        await expect(analystLinks.nth(index)).toHaveText(cited.record_key);
        await expect(analystLinks.nth(index)).toHaveAttribute("href", cited.source.url);
        await expect(analystLinks.nth(index).locator("..")).toContainText("2026-12-08 00:00:00 UTC");
      }
      for (const [index, pivot] of data.candidate.next_best_pivots.entries()) {
        await expect(pivotLinks.nth(index)).toHaveText(pivot.citation.record_key);
        await expect(pivotLinks.nth(index)).toHaveAttribute("href", pivot.citation.source.url);
        await expect(pivotLinks.nth(index).locator("..")).toContainText("2026-12-08 00:00:00 UTC");
      }
      expect(data.candidate.facts.every((fact: { source: { retrieved_at: string; url: string } }) =>
        fact.source.retrieved_at && fact.source.url)).toBe(true);
    } else {
      expect(content).toContain("## Cited facts");
      expect(content).toContain("## AI evidence summary");
      expect(content).toMatch(/<https:\/\/publicscope-fixture\.invalid\//);
      expect(content).toContain("instrument\\-A10 · Co\\-reporting owner on filing");
    }
    await expect(first.getByRole("status").filter({ hasText: "Saved locally and downloaded." })).toBeVisible();
  }
  await page.getByText("Source coverage", { exact: true }).click();
  await page.locator(".coverage-evaluations dl > div").filter({ hasText: "Florida DBPR (All 14 Regions + Trades)" })
    .getByText("Publisher and snapshot details").click();
  await expect(page.getByRole("link", { name: "Florida DBPR" })).toBeVisible();
  console.log("PS3 Chromium AI rationale and pivot cards match JSON citations with exact URLs and UTC; Markdown retains pivot record and field");
});

test("solid surfaces, live disclosure and loopback request validation", async ({ page, request }) => {
  await page.goto("/");
  await expect(page.getByRole("radio", { name: "Live public registries + open web", exact: true })).toBeChecked();
  const control = page.getByRole("button", { name: "Solid surfaces" });
  await control.click();
  await expect(control).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".search.surface")).toHaveCSS("background-color", "rgb(255, 255, 255)");
  await page.getByRole("radio", { name: "Live public registries" }).check();
  await expect(page.getByText(/Live mode sends search terms/)).toBeVisible();
  const body = { full_name: "Robert Valefinch", mode: "offline" };
  const external = await request.post("/api/search", { data: body, headers: { Origin: "https://elsewhere.example" } });
  expect(external.status()).toBe(403);
  const missing = await request.post("/api/search", { data: body });
  expect(missing.status()).toBe(403);
  const oversized = await request.post("/api/search", {
    data: { ...body, big: "x".repeat(4200) }, headers: { Origin: "http://127.0.0.1:4319" },
  });
  expect(oversized.status()).toBe(413);
  const worker = await request.get("http://127.0.0.1:4320/health");
  expect(worker.status()).toBe(403);
});

test("keyboard search, accessibility scans, and reduced transparency", async ({ page }) => {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-transparency", value: "reduce" }] });
  await page.goto("/");
  expect(await page.evaluate(() => matchMedia("(prefers-reduced-transparency: reduce)").matches)).toBe(true);
  await expect(page.locator(".search.surface")).toHaveCSS("background-color", "rgb(255, 255, 255)");
  await expect(page.locator(".search.surface")).toHaveCSS("backdrop-filter", "none");
  const field = page.getByRole("textbox", { name: "First name", exact: true });
  for (let index = 0; index < 4; index++) await page.keyboard.press("Tab");
  await expect(page.getByRole("textbox", { name: "Ask or Search Anything" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.locator('[aria-label="Quick-start examples"]').getByRole("button").first()).toBeFocused();
  for (let index = 0; index < 4; index++) await page.keyboard.press("Tab");
  await expect(field).toBeFocused();
  await page.getByRole("radio", { name: "Offline fixtures" }).check();
  await field.focus();
  await page.keyboard.type("Bob");
  await page.getByRole("textbox", { name: "City", exact: true }).fill("Boca Raton");
  await page.keyboard.press("Enter");
  const first = page.getByRole("article").first();
  await expect(first).toBeVisible();
  const analyzer = () => new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]);
  const violations = (await analyzer().analyze()).violations.flatMap(issue =>
    issue.nodes.map(node => `${issue.id} ${node.target.join(", ")}`));
  expect(violations).toEqual([]);
  await first.getByRole("heading", { level: 3 }).getByRole("button").click();
  await expect(page.getByRole("dialog")).toBeVisible();
  expect((await analyzer().analyze()).violations.map(issue => issue.id)).toEqual([]);
});

test("blocked APIs and official portal links are distinct from an empty live result", async ({ page }) => {
  await page.route("**/api/search-stream", route => route.fulfill({ contentType: "text/event-stream", body: "event: result\ndata: " + JSON.stringify({
    id: "coverage-fixture", mode: "live", candidates: [],
    coverage: [
      { provider: "Florida Sunbiz", family: "Corporations", status: "manual", count: 0,
        url: "https://search.sunbiz.org/Inquiry/CorporationSearch/ByOfficerOrRegisteredAgent", detail: "Open the official lookup." },
      { provider: "Federal Election Commission", family: "Campaign finance", status: "blocked", count: 0,
        url: "https://www.fec.gov/data/receipts/individual-contributions/", detail: "Provider robots policy blocks this endpoint." },
      { provider: "CourtListener", family: "Open indexes", status: "unavailable", count: 0,
        url: "https://www.courtlistener.com/recap/", detail: "Provider connection failed." },
      { provider: "CMS NPI Registry", family: "Licenses and identifiers", status: "empty", count: 0,
        url: "https://npiregistry.cms.hhs.gov/", detail: "Bounded search of the available index." },
    ],
  }) + "\n\n" }));
  await page.goto("/");
  await page.getByRole("button", { name: "Load sample" }).click();
  await page.getByRole("radio", { name: "Live public registries" }).check();
  await page.getByRole("checkbox", { name: /confirm a lawful purpose/ }).check();
  await page.getByRole("button", { name: "Preview live search" }).click();
  await page.getByRole("button", { name: "Start live discovery" }).click();
  await page.getByText("Coverage & Direct Lookup", { exact: true }).click();
  const rows = page.locator(".coverage li");
  await expect(rows.filter({ hasText: "Florida Sunbiz" })).toContainText("Direct lookup");
  await expect(rows.filter({ hasText: "Federal Election Commission" })).toContainText("Publisher access blocked");
  await expect(rows.filter({ hasText: "Federal Election Commission" }).getByRole("link", { name: "Open official lookup" })).toBeVisible();
  await expect(rows.filter({ hasText: "CourtListener" })).toContainText("Publisher unavailable");
  await expect(rows.filter({ hasText: "CMS NPI Registry" })).toContainText("No matches");
  await expect(page.getByRole("link", { name: "Florida Sunbiz" })).toHaveAttribute("href", /^https:\/\/search\.sunbiz\.org\//);
});

test("live index previews keep their citation in the briefing, card and graph panel", async ({ page }) => {
  await page.route("**/api/search-stream", route => route.fulfill({
    contentType: "text/event-stream",
    body: "event: result\ndata: " + JSON.stringify({
      id: "index-preview-replay", mode: "live", coverage: [],
      candidates: [{ id: "sample", name: "Example Person", confidence: 20, records: 1, status: "provisional",
        facts: [{ section: "identity", label: "Name as reported", value: "Example Person", weight: 0,
          record_key: "example:1", factors: [], provenance: { status: "live" },
          source: { provider: "Example registry", url: "https://registry.example/records/1", retrieved_at: "2026-12-08T00:00:00Z" } }],
        factors: [], handles: [], graph: [] }],
      briefing: { lines: [], follow_ups: [] },
      leads: [{ url: "https://publisher.example/news/item", title: "Publisher headline", snippet: "Publisher preview.",
        source: { provider: "Search index", url: "https://index.example/results", retrieved_at: "2026-12-08T00:00:00Z" } }],
    }) + "\n\n",
  }));
  await page.goto("/");
  await expect(page.getByRole("radio", { name: "Live public registries + open web" })).toBeChecked();
  await page.getByRole("textbox", { name: "First name", exact: true }).fill("Example");
  await page.getByRole("textbox", { name: "City", exact: true }).fill("Boynton Beach");
  await page.getByRole("checkbox", { name: /confirm a lawful purpose/ }).check();
  await page.getByRole("button", { name: "Preview live search" }).click();
  await page.getByRole("button", { name: "Start live discovery" }).click();
  const card = page.getByRole("article", { name: "Example Person" });
  const briefing = page.getByRole("region", { name: "AI Executive Intelligence Briefing" });
  const cardLead = card.locator(":scope > details.index-shortcuts");
  await expect(card.locator(":scope > [aria-label='Live record sources']")).toContainText("1 live record");
  await card.getByRole("tab", { name: "Connect the Dots" }).click();
  const graph = card.getByRole("tabpanel", { name: "Connect the Dots" });
  await expect(graph.getByRole("link", { name: "Example registry" })).toHaveAttribute("href", "https://registry.example/records/1");
  for (const panel of [briefing, cardLead, graph]) {
    await expect(panel.getByRole("link", { name: "Publisher headline" })).toHaveAttribute("href", "https://publisher.example/news/item");
    await expect(panel.getByRole("link", { name: "Search index" })).toHaveAttribute("href", "https://index.example/results");
    await expect(panel.getByText("Publisher preview.")).toBeVisible();
    await expect(panel.locator("time").first()).toHaveText("2026-12-08 00:00:00 UTC");
  }
});

test("handle-only search shows distinct public accounts and manual social links", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  const thirdParty: string[] = [];
  page.on("request", request => {
    if (!request.url().startsWith("http://127.0.0.1:4319/")) thirdParty.push(request.url());
  });
  await page.goto("/");
  await page.getByRole("radio", { name: "Offline fixtures" }).check();
  await page.getByRole("textbox", { name: "@Username / Social Handle" }).fill("@publicscope-example");
  await page.getByRole("button", { name: "Search records" }).click();
  await page.getByRole("button", { name: "Search DEV Community" }).click();
  await expect(page.getByRole("article")).toHaveCount(1);
  const first = page.getByRole("article").first();
  await first.getByRole("tab", { name: "Web presence" }).click();
  await expect(first.getByRole("link", { name: "Instagram profile for @publicscope-example" }))
    .toHaveAttribute("href", "https://www.instagram.com/publicscope-example");
  await expect(first.getByRole("link", { name: "TikTok handle search" }))
    .toHaveAttribute("href", "https://www.tiktok.com/search/user?q=%40publicscope-example");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  await spacing(page, ".dossier-tabs", "button");
  await spacing(page, ".social-matrix li div", "a");
  expect(thirdParty).toEqual([]);
});

for (const width of [320, 1440]) {
  test(`graph provenance and local photo export at ${width}px`, async ({ page }) => {
    const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAQAAAADCAIAAAA7ljmRAAAAE0lEQVR4nGMUqdrIAANMcBY6BwAuGgFF/P+BjwAAAABJRU5ErkJggg==", "base64");
    if (width === 1440) {
      await page.route("**/api/search-stream", async route => {
        const response = await route.fetch();
        const raw = await response.text();
        const start = raw.lastIndexOf("event: result\ndata: ");
        const result = JSON.parse(raw.slice(start + "event: result\ndata: ".length));
        const card = result.candidates.find((entry: { ai_rank: number }) => entry.ai_rank === 1);
        card.facts.push({
          ...card.facts[0], section: "indexes", label: "Public avatar URL",
          value: "https://avatars.githubusercontent.com/u/123", relation: "public-avatar",
          source: { provider: "GitHub public profiles", kind: "open index", url: "https://github.com/example",
            retrieved_at: "2026-12-07T12:00:00Z" },
        });
        await route.fulfill({ response, body: raw.slice(0, start) + "event: result\ndata: " + JSON.stringify(result) + "\n\n" });
      });
      await page.route("**/api/avatar", route => route.fulfill({ contentType: "image/png", body: png }));
    }
    await page.setViewportSize({ width, height: width === 320 ? 800 : 900 });
    await page.goto("/");
    await page.getByRole("button", { name: "Load sample" }).click();
    await page.getByRole("button", { name: "Search records" }).click();
    const first = page.getByRole("article").first();
    await expect(first).toBeVisible();
    await first.getByRole("tab", { name: "Web presence" }).click();
    await expect(first.getByRole("link", { name: "LinkedIn name and location search" }))
      .toHaveAttribute("href", /keywords=Robert\+Miles\+Valefinch\+Boca\+Raton$/);
    await first.getByRole("tab", { name: "Connect the Dots" }).click();
    const edge = first.getByRole("button", { name: /^Inspect edge / }).first();
    await edge.focus();
    await page.keyboard.press("Enter");
    const drawer = page.getByRole("dialog");
    await expect(drawer).toBeVisible();
    await expect(drawer.locator("time")).toContainText("UTC");
    await expect(drawer.getByRole("link").first()).toHaveAttribute("href", /^https:\/\/publicscope-fixture\.invalid\//);
    await page.keyboard.press("Escape");
    await expect(edge).toBeFocused();
    await first.getByRole("tab", { name: "Reference photo" }).click();
    await first.getByLabel("Attach local photo").setInputFiles({ name: "sample.png", mimeType: "image/png", buffer: png });
    await expect(first.getByRole("img", { name: "Local reference photo" })).toBeVisible();
    if (width === 1440) {
      await first.getByRole("button", { name: "Load public avatar" }).click();
      await expect(first.getByRole("img", { name: "Publisher-reported public avatar" })).toBeVisible();
    } else {
      await expect(first.getByText("No eligible public avatar")).toBeVisible();
    }
    await expect(first.getByText("No EXIF found")).toBeVisible();
    await spacing(page, ".dossier-tabs", "button");
    await spacing(page, ".photo-comparison", "figure");
    await first.getByRole("tab", { name: "Evidence Board" }).click();
    await first.getByRole("list", { name: "Pinned evidence" }).getByRole("button", { name: /Reference photo/ }).click();
    await expect(drawer.getByText("Operator-supplied photo for manual visual comparison")).toBeVisible();
    await expect(drawer.getByText("http://127.0.0.1:4319/api/photo-preview")).toBeVisible();
    await expect(drawer.getByText(/Match confidence for this record/)).toHaveCount(0);
    await page.keyboard.press("Escape");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await first.getByRole("combobox", { name: /^Dossier format for/ }).selectOption("json");
    const waiting = page.waitForEvent("download");
    await first.getByRole("button", { name: "Export dossier" }).click();
    const download = await waiting;
    const dossier = JSON.parse(await fs.readFile((await download.path())!, "utf8"));
    expect(dossier.reference_photo.stored_format).toBe("PNG");
    expect(dossier.candidate.graph.length).toBeGreaterThan(0);
    expect(dossier.candidate.ai_rank).toBe(1);
  });
}
for (const [width, height] of [[320, 800], [1440, 900]]) {
  test(`keyless Boynton command, three-hop briefing and provenance at ${width}×${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    const outbound: string[] = [];
    page.on("request", request => {
      if (!request.url().startsWith("http://127.0.0.1:4319/")) outbound.push(request.url());
    });
    await page.goto("/");
    await page.getByRole("radio", { name: "Offline fixtures" }).check();
    await expect(page.locator(".strategist-status")).toHaveText("Analyst: $0 Built-In Strategist");
    const command = page.getByRole("textbox", { name: "Ask or Search Anything" });
    await expect(page.locator(".search-hero")).toHaveCSS("background-image", /rgb\(125, 211, 252\)/);
    await command.fill("alex in boynton beach fl @mixed.handle");
    await expect(command).toHaveValue("Alex In Boynton Beach FL @mixed.handle");
    const city = page.getByRole("textbox", { name: "City", exact: true });
    await city.fill("boynton beach");
    await expect(city).toHaveValue("Boynton Beach");
    await city.clear();
    await command.fill(width === 320 ? "boynton" : "alex in boynton");
    await command.press("Enter");
    const plan = page.getByRole("region", { name: "AI query interpretation" });
    await expect(plan.getByText("Boynton Beach, Palm Beach County, FL")).toBeVisible();
    await expect(plan.getByText("County FIPS 12099")).toBeVisible();
    await plan.getByText("Research plan", { exact: true }).click();
    await expect(plan.getByText(/ZIP search hints.*33437/)).toBeVisible();
    await expect(plan.getByText("Property records", { exact: true })).toBeVisible();
    const briefing = page.getByRole("region", { name: "AI Executive Intelligence Briefing" });
    const claim = briefing.locator(".briefing-claim").first();
    await expect(claim).toBeVisible();
    expect(await controlContrast(claim)).toBeGreaterThanOrEqual(7);
    expect(await controlContrast(page.locator(".strategist-status"))).toBeGreaterThanOrEqual(7);
    await spacing(page, ".research-chips", "li");
    await spacing(page, ".briefing-follow", "button");
    await expect(page.getByText("Autonomous follow-ups")).toBeVisible();
    await page.getByText("Autonomous follow-ups").click();
    await expect(page.getByRole("button", { name: /^Hop 2/ }).first()).toBeVisible();
    await expect(page.getByRole("button", { name: /^Hop 3/ }).first()).toBeVisible();
    await claim.click();
    const drawer = page.getByRole("dialog");
    await expect(drawer).toBeVisible();
    await expect(drawer.locator("time").first()).toHaveText("2026-12-08 00:00:00 UTC");
    await expect(drawer.getByRole("link").first()).toHaveAttribute("href", /^https:\/\/publicscope-fixture\.invalid\//);
    await expect(drawer.getByText("Record ID", { exact: true }).locator("..")).toContainText("BB-");
    await page.keyboard.press("Escape");
    await expect(claim).toBeFocused();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    const follow = briefing.getByRole("button", { name: /What does the roll publish/ }).first();
    await expect(follow).toBeVisible();
    const pivot = page.waitForRequest(request => request.url().endsWith("/api/research-plan") && !!request.postDataJSON().keyword);
    await follow.click();
    expect((await pivot).postDataJSON().county).toBe("12099");
    expect(outbound).toEqual([]);
  });
}

test("provider status does not report live usage from a preview response", async ({ page }) => {
  await page.route("**/api/discovery-options", route => route.fulfill({ json: {
    aliases: {}, openai_configured: true, openai_model: "gpt-6.1-terra", terra_status: "untested",
  } }));
  await page.route("**/api/research-plan", async route => {
    const response = await route.fetch();
    const plan = await response.json();
    plan.research.strategist = "openai";
    await route.fulfill({ response, json: plan });
  });
  await page.goto("/");
  await page.getByRole("radio", { name: "Offline fixtures" }).check();
  await page.getByRole("combobox", { name: "AI Analyst Mode" }).selectOption("auto");
  await expect(page.locator(".strategist-status")).toHaveText("Analyst: $0 Built-In Strategist");
  const command = page.getByRole("textbox", { name: "Ask or Search Anything" });
  await command.fill("Boynton");
  await command.press("Enter");
  await expect(page.locator(".strategist-status")).toHaveText("Analyst: $0 Built-In Strategist");
  await expect(page.getByRole("region", { name: "AI Executive Intelligence Briefing" })).toBeVisible();
});
