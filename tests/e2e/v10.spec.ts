import { createHash } from "node:crypto";
import fs from "node:fs/promises";
import { expect, test } from "@playwright/test";

test("Data Manager streams a reviewed artifact and searches the local FTS snapshot", async ({ page }) => {
  await page.goto("/");
  await page.getByText("Local official snapshots", { exact: true }).click();
  await page.getByRole("tab", { name: "Data Manager" }).click();
  const license = '25,RE,"EXAMPLELOCK, TESS",,,,,,BOYNTON BEACH,FL,33435,,BK123,A,,,01/01/2020,01/01/2028,,,BK123,\n';
  const nonFlorida = `25,RE,,${" ".repeat(11_000)},,,,,EXAMPLE,GA,30002,,BK124,A,,,01/01/2020,01/01/2028,,,BK124,\n`;
  const raw = Buffer.from(license + nonFlorida.repeat(1_000));
  expect(raw.byteLength).toBeGreaterThan(10 * 1024 * 1024);
  const now = new Date();
  const manifest = {
    unit: "dbpr:RE_rgn8.csv", layout: "dbpr-license-v1",
    artifact_url: "https://www2.myfloridalicense.com/sto/file_download/extracts/RE_rgn8.csv",
    publication: now.toISOString().slice(0, 10), retrieved_at: now.toISOString(),
    expires_at: new Date(now.getTime() + 36_000_000).toISOString(), sha256: createHash("sha256").update(raw).digest("hex"),
    bytes: raw.length, row_limit: 1_002, public_distribution_confirmed: true,
  };
  await page.getByLabel("Official local CSV, fixed-width text or ZIP").setInputFiles({ name: "extract.csv", mimeType: "text/csv", buffer: raw });
  await page.getByLabel("Reviewed snapshot manifest").setInputFiles({ name: "manifest.json", mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(manifest)) });
  await page.getByRole("button", { name: "Import or refresh snapshot" }).click();
  await expect(page.getByText("dbpr:RE_rgn8.csv · active · 1 observations", { exact: true }).first()).toBeVisible();
  await page.getByRole("tab", { name: "Snapshot search" }).click();
  await page.getByLabel("Name, organization or public ID").fill("EXAMPLELOCK");
  await page.getByRole("button", { name: "Search local snapshots" }).click();
  await expect(page.getByText("Tess Examplelock", { exact: true })).toBeVisible();
  await expect(page.getByText("EXAMPLELOCK, TESS", { exact: true })).toHaveCount(0);
});

test("owner confirms a public URL and the operator attestation stays out of derived evidence", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("button", { name: "Load sample" }).click();
  await page.getByRole("button", { name: "Search records" }).click();
  const card = page.locator("article.candidate").first();
  await card.getByRole("tab", { name: "Evidence Board" }).click();
  await card.getByText("Assisted Browser Capture", { exact: true }).click();
  const capture = card.locator("details.access-tools");
  await capture.getByLabel("Public profile URL only").check();
  await capture.getByLabel("Exact public record URL").fill("https://x.com/example_case");
  await capture.getByLabel("I saw this unrestricted public record while signed out.").check();
  const external: string[] = [];
  page.on("request", request => { if (!request.url().startsWith("http://127.0.0.1:4319/")) external.push(request.url()); });
  await capture.getByRole("button", { name: "Review capture" }).click();
  await capture.getByRole("button", { name: "Confirm and pin" }).click();
  await expect(capture.getByText("Operator attestation pinned.")).toBeVisible();
  const operation = page.waitForResponse(response => response.url().endsWith("/api/dossier"));
  await card.getByRole("combobox", { name: /dossier format/i }).selectOption("json");
  await card.getByRole("button", { name: /Export/ }).click();
  const response = await operation;
  expect(response.ok()).toBeTruthy();
  const exported = await response.json();
  expect(exported.operator_attested_records[0]).toMatchObject({ provenance: "operator_attested", identity_weight: 0, hops: 0 });
  expect(JSON.stringify(exported.candidate)).not.toContain("example_case");
  const filename = response.headers()["content-disposition"].match(/filename="?([^";]+)/)?.[1];
  expect(filename).toMatch(/^publicscope-[a-f0-9]{32}\.json$/);
  await capture.getByRole("button", { name: "Revoke capture" }).click();
  await expect(capture.getByText("Capture revoked.")).toBeVisible();
  const runtimeNames = await fs.readdir(".runtime", { withFileTypes: true });
  const present = await Promise.all(runtimeNames.filter(entry => entry.isDirectory() && entry.name.startsWith("e2e-")).map(entry =>
    fs.access(`.runtime/${entry.name}/dossiers/${filename}`).then(() => true, () => false)));
  expect(present.some(Boolean)).toBeFalsy();
  expect(external).toEqual([]);
});
