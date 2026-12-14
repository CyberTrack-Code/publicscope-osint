import { expect, test } from "@playwright/test";

function luminance(rgb: number[]) {
  const [red, green, blue] = rgb.map(byte => byte / 255).map(level =>
    level <= 0.04045 ? level / 12.92 : ((level + 0.055) / 1.055) ** 2.4);
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

for (const [width, height] of [[320, 800], [1440, 900]]) {
  test(`V12 command center, solid contrast and Quick-Pin at ${width}x${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    const external: string[] = [];
    page.on("request", request => {
      if (!request.url().startsWith("http://127.0.0.1:4319/")) external.push(request.url());
    });
    await page.goto("/");
    const examples = page.locator('[aria-label="Quick-start examples"]');
    const command = page.getByRole("textbox", { name: "Ask or Search Anything" });
    for (const example of ["33498 West Boca", "Miami LLC", "@handle", "Alex in Boynton"]) {
      await examples.getByRole("button", { name: example, exact: true }).click();
      await expect(command).toHaveValue(example === "Alex in Boynton" ? "Alex In Boynton" : example);
    }
    const gaps = await examples.locator("button").evaluateAll(buttons => buttons.slice(1).map((button, index) => {
      const previous = buttons[index].getBoundingClientRect(), next = button.getBoundingClientRect();
      return next.top === previous.top ? next.left - previous.right : next.top - previous.bottom;
    }));
    expect(Math.min(...gaps)).toBeGreaterThanOrEqual(8);
    await page.getByRole("button", { name: /High-Contrast Solid Mode/ }).click();
    await expect(page.locator(".workstation")).toHaveClass(/solid/);
    const colors = await examples.getByRole("button").first().evaluate(button => {
      const style = getComputedStyle(button);
      return [style.color, style.backgroundColor].map(color => (color.match(/\d+/g) || []).slice(0, 3).map(Number));
    });
    const pair = colors.map(luminance).sort((a, b) => a - b);
    const ratio = (pair[1] + 0.05) / (pair[0] + 0.05);
    expect(ratio).toBeGreaterThanOrEqual(7);
    await page.getByRole("radio", { name: "Offline fixtures" }).check();
    await command.press("Enter");
    const card = page.getByRole("article").first();
    await card.getByText("Quick-Pin Public Social URL").click();
    await card.getByText("Bio-Link Pivot Drawer").click();
    await card.getByLabel("Public hub URL").fill("https://www-example.carrd.co/");
    await card.getByLabel("Visible profile links, one per line").fill("https://www.snapchat.com/add/sample-user\nhttps://bit.ly/forbidden");
    await expect(card.getByText(/1 eligible · 1 unsupported/)).toBeVisible();
    await card.getByRole("button", { name: "Review as hub attestation" }).click();
    await card.getByRole("checkbox", { name: /directly observed this target/ }).check();
    await card.getByRole("button", { name: "Review public profile" }).click();
    await card.getByRole("button", { name: "Save attestation" }).click();
    await expect(card.getByRole("list", { name: "Operator social timeline" })).toContainText("Snapchat · operator attested");
    await expect(card.getByRole("list", { name: "Operator social timeline" })).toContainText("https://www-example.carrd.co/");
    for (const tab of ["Connect the Dots", "Evidence Board"]) {
      await card.getByRole("tab", { name: tab }).click();
      await expect(card.getByRole("region", { name: "Cited operator link observations" })).toContainText("Snapchat · operator attested");
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    expect(external).toEqual([]);
    console.log(`V12-G2/G7 Chromium ${width}x${height}: Quick-Pin hub attestation, no third-party requests, ${Math.min(...gaps)}px clearance, solid ${ratio.toFixed(2)}:1.`);
  });
}

test("V12 explicit handoff rotates the header capability and a second tab stops the run", async ({ page, context, request }) => {
  const headers = { Origin: "http://127.0.0.1:4319" };
  await page.goto("/");
  const other = await context.newPage();
  await other.goto("/");
  const plan = await request.post("/api/research-plan", { headers, data: { query: "Research Alex in Boynton" } });
  expect(plan.ok()).toBeTruthy();
  const { id, owner_token } = await plan.json();
  const start = await page.evaluate(async ({ id, owner_token }) => (await fetch("/api/search-stream", {
    method: "POST", headers: { "Content-Type": "application/json", "X-PublicScope-Run-Capability": owner_token },
    body: JSON.stringify({ run_id: id }),
  })).status, { id, owner_token });
  expect(start).toBe(200);
  const offer = await request.post("/api/discovery-transfer", {
    headers: { ...headers, "X-PublicScope-Run-Capability": owner_token }, data: { run_id: id },
  });
  expect(offer.ok()).toBeTruthy();
  const { code } = await offer.json();
  let commits = 0;
  let destination = "";
  await other.route("**/api/discovery-transfer", async route => {
    if (route.request().postDataJSON().phase === "commit") {
      commits++;
      destination = route.request().headers()["x-publicscope-run-capability"];
      if (commits === 1) {
        const receipt = await route.fetch();
        expect(receipt.ok()).toBeTruthy();
        await route.abort("connectionreset");
        return;
      }
    }
    await route.continue();
  });
  await other.getByText("Take over a search from another tab").click();
  await other.getByLabel("One-use transfer code").fill(code);
  await other.getByRole("button", { name: "Take over search" }).click();
  const stop = other.getByRole("button", { name: "Stop discovery" });
  await expect(stop).toBeVisible();
  expect(commits).toBe(2);
  const replay = await request.post("/api/discovery-transfer", { headers, data: { run_id: id, code } });
  expect(replay.status()).toBe(403);
  const old = await request.post("/api/discovery-stop", {
    headers: { ...headers, "X-PublicScope-Run-Capability": owner_token }, data: { run_id: id },
  });
  expect(old.status()).toBe(403);
  const oldReset = await request.post("/api/discovery-reset", {
    headers: { ...headers, "X-PublicScope-Run-Capability": owner_token },
    data: { run_id: id, owner_epoch: 0 },
  });
  expect(oldReset.status()).toBe(403);
  await stop.click();
  await expect(other.getByText(/Partial snapshot \(cancelled\)/)).toBeVisible();
  const resetHeaders = { ...headers, "X-PublicScope-Run-Capability": destination };
  const resetBody = { run_id: id, owner_epoch: 1 };
  const challenge = await request.post("/api/discovery-reset", { headers: resetHeaders, data: resetBody });
  expect(challenge.ok()).toBeTruthy();
  const { nonce } = await challenge.json();
  const reset = await request.post("/api/discovery-reset", { headers: resetHeaders, data: { ...resetBody, nonce } });
  expect(reset.ok()).toBeTruthy();
  expect((await request.post("/api/discovery-read", { headers, data: { run_id: id } })).status()).toBe(404);
  console.log("V12-G7 Chromium: lost transfer acknowledgment recovered, old Stop and reset returned 403, "
    + "destination received a terminal snapshot and reset it.");
});
