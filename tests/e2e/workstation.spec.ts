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
