import { expect, test } from "@playwright/test";

const origin = { Origin: "http://127.0.0.1:4319" };
function localDate(value: Date) {
  return new Date(value.getTime() - value.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

test("the West Boca ZIP shortcut resolves to the Palm Beach scope", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("radio", { name: "Offline fixtures" }).check();
  await page.getByRole("button", { name: "33498 West Boca" }).click();
  const input = page.getByRole("textbox", { name: "Ask or Search Anything" });
  await expect(input).toHaveValue("33498 West Boca");
  await input.press("Enter");
  const interpretation = page.getByRole("region", { name: "AI query interpretation" });
  await expect(interpretation).toContainText("Palm Beach County");
  await expect(interpretation).toContainText("County FIPS 12099");
  await expect(interpretation).toContainText("ZIP 33498");
});

test("Tavily upgrades organization approval in place and dispatches automatically with live discovery", async ({ page, request }) => {
  const endpoint = "/api/licensed-provider";
  const provider = "tavily";
  const owner_token = "3".repeat(64);
  const verified = new Date(Date.now() - 120000);
  const expiry = new Date(Date.now() + 3_600_000);
  const approval = {
    account: "Fixture project", plan: "Free", agreement: "Fixture authorization", terms_version: "Fixture terms",
    approval_url: "https://example.org/authorization", jurisdiction: "Florida", fields: "title-url",
    expires_at: expiry.toISOString(), balance_verified_at: verified.toISOString(), free_remaining: 20,
    written_organization_scope: true, downstream_and_retention_reviewed: true, zero_charge_no_topup: true,
    upstream_rights: true,
  };
  const post = (data: object) => request.post(endpoint, { headers: origin, data: { provider, ...data } });
  try {
    expect((await post({ operation: "connect", key: "fixture-tavily-2026", approval })).ok()).toBeTruthy();
    const preview = await (await post({ operation: "preview", owner_token })).json();
    expect(preview.control).toBe(true);
    expect((await post({ operation: "search", owner_token, preview_token: preview.preview_token, consent: true })).ok()).toBeTruthy();
    await page.goto("/");
    const toggle = page.getByRole("checkbox", { name: "Include live web leads from Tavily" });
    await expect(toggle).toBeDisabled();
    await page.getByRole("button", { name: "Review Tavily setup" }).click();
    const dialog = page.getByRole("dialog", { name: "Connect provider" });
    await expect(dialog.getByText(/Organization search is ready/)).toBeVisible();
    await dialog.getByText("Enter provider credentials and authorization", { exact: true }).click();
    await dialog.getByLabel("Provider account").fill(approval.account);
    await dialog.getByLabel("Free plan").fill(approval.plan);
    await dialog.getByLabel("Written permission reference").fill(approval.agreement);
    await dialog.getByLabel("Reviewed terms version").fill(approval.terms_version);
    await dialog.getByLabel("Approval jurisdiction").fill(approval.jurisdiction);
    await dialog.getByLabel("Authorization URL").fill(approval.approval_url);
    await dialog.getByLabel("Display rights").selectOption("title-url");
    await dialog.getByLabel("Approval expires (local time)").fill(localDate(expiry));
    await dialog.getByLabel("Credit verified (local time)").fill(localDate(verified));
    await dialog.getByLabel("Verified free credit remaining").fill("20");
    await dialog.getByRole("checkbox", { name: /verified written scope/ }).check();
    await dialog.getByRole("checkbox", { name: /permission to send names/ }).check();
    await dialog.getByRole("button", { name: "Save provider authorization" }).click();
    await expect(dialog.getByRole("status").filter({ hasText: "Authorization saved." })).toBeVisible();
    await dialog.getByRole("button", { name: "Close provider setup" }).click();
    await page.reload();
    await expect(toggle).toBeEnabled();
    await expect(toggle).toBeChecked();
    await toggle.uncheck();
    await page.reload();
    await expect(toggle).toBeEnabled();
    await expect(toggle).not.toBeChecked();
    await toggle.check();
    await page.getByRole("textbox", { name: "Ask or Search Anything" }).fill("Browser Fixture in Boynton Beach");
    await page.getByRole("checkbox", { name: /confirm a lawful purpose/ }).check();
    await page.getByRole("button", { name: "Preview live search" }).click();
    const live = page.getByRole("region", { name: "Live query preview" });
    await expect(live.getByText("Browser Fixture Boynton Beach", { exact: true })).toBeVisible();
    await live.getByRole("button", { name: "Start live discovery" }).click();
    const tavily = page.getByRole("region", { name: "Tavily live web leads" });
    await expect(tavily.getByRole("link", { name: "Licensed publisher fixture" })).toBeVisible();
    await expect(tavily.getByRole("link", { name: "Licensed news fixture" })).toBeVisible();
    await tavily.getByRole("listitem").filter({ hasText: "Licensed publisher fixture" })
      .getByRole("button", { name: "Pin to Evidence Board" }).click();
    await expect(page.getByRole("region", { name: "Evidence Board web leads" })).toContainText("Licensed publisher fixture");
    await expect(page.getByRole("article").first()).toBeVisible();
  } finally {
    await post({ operation: "disconnect" });
  }
});

test("Terra activation survives reload and Automatic honors separate per-run consent", async ({ page, request }) => {
  const pill = page.locator(".strategist-status");
  try {
    await page.goto("/");
    await expect(pill).toHaveText("Analyst: $0 Built-In Strategist");
    await page.getByRole("button", { name: "Connect provider" }).click();
    const dialog = page.getByRole("dialog", { name: "Connect provider" });
    await dialog.getByLabel("OpenAI project API key").fill("fixture-terra-2026");
    await dialog.getByRole("button", { name: "Test & Activate Terra" }).click();
    await expect(dialog.getByRole("status").filter({ hasText: "Ready · gpt-6.1-terra" })).toBeVisible();
    await expect(dialog.getByLabel("OpenAI project API key")).toHaveValue("");
    await page.reload();
    await expect(pill).toHaveText("Analyst: gpt-6.1-terra Live");
    await page.getByRole("radio", { name: "Offline fixtures" }).check();
    const consent = page.getByRole("checkbox", { name: /Allow one optional OpenAI advisory/ });
    await consent.check();
    const command = page.getByRole("textbox", { name: "Ask or Search Anything" });
    await command.fill("Alex in Boynton Beach");
    await command.press("Enter");
    await expect(page.getByRole("region", { name: "AI Executive Intelligence Briefing" }))
      .toContainText("Advisory model gpt-6.1-terra");
    await expect(consent).not.toBeChecked();
    await expect(pill).toHaveText("Analyst: gpt-6.1-terra Live");
    await page.getByRole("button", { name: "Connect provider" }).click();
    await page.getByRole("button", { name: "Disconnect Terra" }).click();
    await expect(pill).toHaveText("Analyst: $0 Built-In Strategist");
  } finally {
    await request.post("/api/terra-provider", { headers: origin, data: { operation: "disconnect" } });
  }
});
