import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import fs from "node:fs/promises";

async function spacing(page: Page, container: string, selector: string) {
  const issues = await page.locator(container).evaluateAll((groups, filter) => groups.flatMap(group => {
    const controls = [...group.querySelectorAll<HTMLElement>(filter)]
      .filter(element => element.getClientRects().length && element.getBoundingClientRect().height > 1);
    return controls.flatMap((element, index) => controls.slice(index + 1).flatMap(other => {
      const a = element.getBoundingClientRect(), b = other.getBoundingClientRect();
      const horizontal = Math.max(a.left - b.right, b.left - a.right);
      const vertical = Math.max(a.top - b.bottom, b.top - a.bottom);
      return Math.hypot(Math.max(horizontal, 0), Math.max(vertical, 0)) < 7.9 ?
        [`${element.textContent || element.getAttribute("name")} / ${other.textContent || other.getAttribute("name")}`] : [];
    }));
  }), selector);
  expect(issues).toEqual([]);
}

async function searchSample(page: Page) {
  await page.getByRole("button", { name: "Load sample" }).click();
  await page.getByRole("button", { name: "Search records" }).click();
  await expect(page.getByRole("article").first()).toBeVisible();
}

for (const [width, height] of [[320, 800], [1440, 900]]) {
  test(`sparse discovery, manual index preview and provenance at ${width}×${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    const outgoing: string[] = [];
    page.on("request", request => {
      if (!request.url().startsWith("http://127.0.0.1:4319/")) outgoing.push(request.url());
    });
    await page.goto("/");
    await page.getByRole("radio", { name: "First Name + City" }).check();
    await page.getByRole("button", { name: "Load sample" }).click();
    await expect(page.getByRole("checkbox", { name: "Robert" })).toBeChecked();
    await expect(page.getByRole("radio", { name: "Live public registries" })).toBeDisabled();
    await spacing(page, ".query-picker", "label");
    await spacing(page, ".search-primary", "input");
    await spacing(page, ".search-actions", "button");
    await page.getByRole("checkbox", { name: "Robert" }).uncheck();
    await page.getByRole("button", { name: "Search records" }).click();
    await expect(page.getByRole("article", { name: "Bob N. Cloudberry" })).toBeVisible();
    await expect(page.getByRole("article", { name: "Robert Miles Valefinch" })).toHaveCount(0);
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
    await expect(drawer.locator("time")).toHaveText("2026-12-08 00:00:00 UTC");
    await page.keyboard.press("Escape");
    await expect(hop).toBeFocused();
    await card.getByRole("tab", { name: "Web presence" }).click();
    await card.getByText("Preview public index searches").click();
    const shortcut = card.getByRole("link", { name: "Open LinkedIn index search" });
    await expect(shortcut).toHaveAttribute("rel", "noopener noreferrer");
    const url = new URL((await shortcut.getAttribute("href"))!);
    expect(url.origin).toBe("https://duckduckgo.com");
    expect(url.searchParams.get("q")).toBe('"Robert Miles Valefinch" "Boca Raton" site:linkedin.com');
    await expect(card.getByText('"Robert Miles Valefinch" "Boca Raton" site:linkedin.com')).toBeVisible();
    await spacing(page, ".candidate-grid", "article");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.getByRole("button", { name: "Solid surfaces" }).click();
    expect(await page.locator(".search").evaluate(el => getComputedStyle(el).backgroundColor)).toBe("rgb(255, 255, 255)");
    expect(outgoing).toEqual([]);
  });
}

test("sparse live consent, queued terms, Stop and partial result stay at the browser boundary", async ({ page }) => {
  const id = "f".repeat(32);
  let confirmed = false;
  let releaseRun: (() => void) | undefined;
  const stopped = new Promise<void>(resolve => { releaseRun = resolve; });
  await page.route("**/api/discovery-options", route => route.fulfill({ json: { aliases: { bob: ["Robert"] }, live: true } }));
  await page.route("**/api/discovery-plan", route => route.fulfill({ json: { id, variants: ["Bob", "Robert"], city: "Boca Raton",
    county: "Palm Beach", county_fips: "12099", zip_code: "33432", recipients: [{ provider: "Florida DBPR", fields: "H1 public CSV" }] } }));
  await page.route("**/api/discovery-run", async route => {
    confirmed = true;
    expect(route.request().postDataJSON()).toEqual({ run_id: id });
    await stopped;
    await route.fulfill({ json: { id, mode: "live", partial: "cancelled", status: "abstained no-match", candidates: [], coverage: [] } });
  });
  await page.route("**/api/discovery-status", route => route.fulfill({ json: { stage: "Seed", leads: [],
    outgoing: [{ hop: 1, provider: "Florida DBPR", url: "https://www2.myfloridalicense.com/robots.txt" }] } }));
  await page.route("**/api/discovery-stop", async route => {
    expect(route.request().postDataJSON()).toEqual({ run_id: id });
    await route.fulfill({ json: { stopped: true } });
    releaseRun?.();
  });
  await page.goto("/");
  await page.getByRole("radio", { name: "First Name + City" }).check();
  await page.getByRole("button", { name: "Load sample" }).click();
  await page.getByRole("radio", { name: "Live public registries" }).check();
  await page.getByRole("button", { name: "Preview live search" }).click();
  await expect(page.getByRole("region", { name: "Live query preview" })).toContainText("Bob, Robert · Boca Raton");
  expect(confirmed).toBe(false);
  await page.getByRole("button", { name: "Start live discovery" }).click();
  await expect(page.getByRole("region", { name: "Outbound requests" })).toContainText("https://www2.myfloridalicense.com/robots.txt");
  await page.getByRole("button", { name: "Stop discovery" }).click();
  await expect(page.getByText(/Partial snapshot \(cancelled\)/)).toBeVisible();
  expect(confirmed).toBe(true);
});

test("sparse routes reject cross-origin POSTs and explain unsupported geography", async ({ page, request }) => {
  const denied = await request.post("/api/discovery-plan", { headers: { Origin: "https://example.invalid" },
    data: { first_name: "Bob", city: "Boca Raton" } });
  expect(denied.status()).toBe(403);
  await page.goto("/");
  await page.getByRole("radio", { name: "First Name + City" }).check();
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
    await spacing(page, ".header-inner", "a,button");
    await searchSample(page);
    await expect(page.getByText("Synthetic fixtures")).toBeVisible();
    await expect(page.getByRole("article")).toHaveCount(3);
    await spacing(page, ".export-controls", "button,select");
    await spacing(page, ".fact-groups", "summary");
    await spacing(page, ".candidate-grid", "article");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);

    const entry = page.getByRole("article").first().getByRole("button", { name: /Source-reported current residence/ }).first();
    await entry.click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Close provenance" })).toBeFocused();
    await expect(dialog.locator("time")).toHaveText("2026-11-22 15:10:00 UTC");
    await expect(dialog.getByRole("link")).toHaveAttribute("href", "https://publicscope.example/fixtures/parcel/PB-EX-2308");
    await expect(dialog.getByText(/Match confidence for this record/)).toBeVisible();
    expect(await dialog.evaluate(element => (element as HTMLElement).offsetWidth)).toBeLessThanOrEqual(width);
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
      expect(data.candidate.facts.every((fact: { source: { retrieved_at: string; url: string } }) =>
        fact.source.retrieved_at && fact.source.url)).toBe(true);
    } else {
      expect(content).toContain("## Cited facts");
      expect(content).toContain("<https://publicscope.example/fixtures/parcel/PB-EX-2308>");
    }
    await expect(first.getByRole("status")).toHaveText("Saved locally and downloaded.");
  }
  await page.getByText("Source coverage").click();
  await expect(page.getByRole("link", { name: "CourtListener" })).toBeVisible();
});

test("solid surfaces, live disclosure and loopback request validation", async ({ page, request }) => {
  await page.goto("/");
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
  const field = page.getByRole("textbox", { name: "Full name" });
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("radio", { name: "Name or handle" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(field).toBeFocused();
  await page.keyboard.type("Robert Valefinch");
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
  await page.route("**/api/search", route => route.fulfill({ json: {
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
  } }));
  await page.goto("/");
  await page.getByRole("button", { name: "Load sample" }).click();
  await page.getByRole("radio", { name: "Live public registries" }).check();
  await page.getByRole("button", { name: "Search records" }).click();
  await page.getByText("Source coverage").click();
  const rows = page.locator(".coverage li");
  await expect(rows.filter({ hasText: "Florida Sunbiz" })).toContainText("Direct lookup");
  await expect(rows.filter({ hasText: "Federal Election Commission" })).toContainText("Automated access blocked");
  await expect(rows.filter({ hasText: "CourtListener" })).toContainText("Service unavailable");
  await expect(rows.filter({ hasText: "CMS NPI Registry" })).toContainText("No matches");
  await expect(page.getByRole("link", { name: "Florida Sunbiz" })).toHaveAttribute("href", /^https:\/\/search\.sunbiz\.org\//);
});

test("handle-only search shows distinct public accounts and manual social links", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  const thirdParty: string[] = [];
  page.on("request", request => {
    if (!request.url().startsWith("http://127.0.0.1:4319/")) thirdParty.push(request.url());
  });
  await page.goto("/");
  await page.getByRole("textbox", { name: "@Username / Social Handle" }).fill("@publicscope-example");
  await page.getByRole("button", { name: "Search records" }).click();
  await expect(page.getByRole("article")).toHaveCount(4);
  const first = page.getByRole("article").first();
  await first.getByRole("tab", { name: "Web presence" }).click();
  await expect(first.getByRole("link", { name: "Instagram profile for @publicscope-example" }))
    .toHaveAttribute("href", "https://www.instagram.com/publicscope-example");
  await expect(first.getByRole("link", { name: "TikTok handle search" }))
    .toHaveAttribute("href", "https://www.tiktok.com/search?q=%40publicscope-example");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  await spacing(page, ".dossier-tabs", "button");
  await spacing(page, ".social-matrix li div", "a");
  expect(thirdParty).toEqual([]);
});

for (const width of [320, 1440]) {
  test(`graph provenance and local photo export at ${width}px`, async ({ page }) => {
    const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAQAAAADCAIAAAA7ljmRAAAAE0lEQVR4nGMUqdrIAANMcBY6BwAuGgFF/P+BjwAAAABJRU5ErkJggg==", "base64");
    if (width === 1440) {
      await page.route("**/api/search", async route => {
        const response = await route.fetch();
        const result = await response.json();
        result.candidates[0].facts.push({
          ...result.candidates[0].facts[0], section: "indexes", label: "Public avatar URL",
          value: "https://avatars.githubusercontent.com/u/123", relation: "public-avatar",
          source: { provider: "GitHub public profiles", kind: "open index", url: "https://github.com/example",
            retrieved_at: "2026-12-07T12:00:00Z" },
        });
        await route.fulfill({ response, json: result });
      });
      await page.route("**/api/avatar", route => route.fulfill({ contentType: "image/png", body: png }));
    }
    await page.setViewportSize({ width, height: width === 320 ? 800 : 900 });
    await page.goto("/");
    await page.getByRole("button", { name: "Load sample" }).click();
    await page.getByRole("textbox", { name: "@Username / Social Handle" }).fill("@example-valefinch");
    await page.getByRole("button", { name: "Search records" }).click();
    const first = page.getByRole("article").first();
    await expect(first).toBeVisible();
    await first.getByRole("tab", { name: "Web presence" }).click();
    await expect(first.getByRole("link", { name: "LinkedIn name and location search" }))
      .toHaveAttribute("href", "https://www.linkedin.com/search/results/people/?keywords=Robert+Valefinch+Boca+Raton+FL");
    await first.getByRole("tab", { name: "Connect the Dots" }).click();
    const edge = first.getByRole("button", { name: /^Inspect edge / }).first();
    await edge.focus();
    await page.keyboard.press("Enter");
    const drawer = page.getByRole("dialog");
    await expect(drawer).toBeVisible();
    await expect(drawer.locator("time")).toContainText("UTC");
    await expect(drawer.getByRole("link").first()).toHaveAttribute("href", /^https:\/\/publicscope\.example\/fixtures\//);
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
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await first.getByRole("combobox", { name: /^Dossier format for/ }).selectOption("json");
    const waiting = page.waitForEvent("download");
    await first.getByRole("button", { name: "Export dossier" }).click();
    const download = await waiting;
    const dossier = JSON.parse(await fs.readFile((await download.path())!, "utf8"));
    expect(dossier.reference_photo.stored_format).toBe("PNG");
    expect(dossier.candidate.graph.length).toBeGreaterThan(0);
    expect(dossier.candidate.handles).toContain("example-valefinch");
  });
}
