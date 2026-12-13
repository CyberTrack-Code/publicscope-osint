import { expect, test } from "@playwright/test";

const platforms = ["Instagram", "TikTok", "X", "Facebook", "LinkedIn", "YouTube", "Reddit"];

function luminance(channels: number[]) {
  const linear = channels.map(value => value / 255).map(value =>
    value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4);
  return linear[0] * 0.2126 + linear[1] * 0.7152 + linear[2] * 0.0722;
}

for (const width of [320, 1440]) {
  test(`social search nodes and citation locked pins at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 320 ? 800 : 900 });
    const external: string[] = [];
    page.on("request", request => {
      if (!request.url().startsWith("http://127.0.0.1:4319/")) external.push(request.url());
    });
    await page.goto("/");
    await page.getByRole("radio", { name: "Offline fixtures" }).check();
    await page.getByText("Official Florida public records").click();
    const county = page.getByLabel("County directory");
    await expect(county.locator("option")).toHaveCount(68);
    await county.selectOption("12099");
    await expect(page.getByRole("link", { name: "Palm Beach Clerk Official Records" }))
      .toHaveAttribute("href", "https://www.mypalmbeachclerk.com/");
    await page.getByText("Official Florida public records").click();
    const command = page.getByRole("textbox", { name: "Ask or Search Anything" });
    await command.fill("Alex in Boynton");
    await command.press("Enter");
    const card = page.getByRole("article").first();
    await card.getByRole("tab", { name: "Connect the Dots" }).click();
    await card.getByText("Social search nodes").click();
    for (const platform of platforms) {
      const link = card.getByRole("link", { name: `${platform} search shortcut`, exact: true });
      await expect(link).toBeVisible();
      await expect(link).toHaveAttribute("rel", "noopener noreferrer");
    }
    const [foreground, background] = await card.getByRole("link", { name: "Instagram search shortcut" }).evaluate(link => [
      getComputedStyle(link).color, getComputedStyle(link.closest("li")!).backgroundColor,
    ].map(color => (color.match(/\d+/g) || []).slice(0, 3).map(Number)));
    const pair = [luminance(foreground), luminance(background)].sort((a, b) => a - b);
    const contrast = (pair[1] + 0.05) / (pair[0] + 0.05);
    expect(contrast).toBeGreaterThanOrEqual(7);
    await card.getByText("Pin Verified Public Social URL").click();
    await card.getByLabel("Public profile URL", { exact: true }).fill("https://www.instagram.com/SyntheticProfile?tracking=1");
    await card.getByRole("button", { name: "Preview canonical profile URL" }).click();
    await expect(card.getByRole("link", { name: "https://www.instagram.com/SyntheticProfile" })).toBeVisible();
    const save = card.getByRole("button", { name: "Pin public profile observation" });
    await expect(save).toBeDisabled();
    await card.getByRole("checkbox", { name: /directly observed/ }).check();
    await save.click();
    const notice = card.getByRole("status").filter({ hasText: "Public profile observation saved locally." });
    await expect(notice).toBeVisible();
    await card.getByRole("tab", { name: "Evidence Board" }).click();
    await expect(card.getByRole("link", { name: "Instagram observed profile" })).toHaveAttribute("href", "https://www.instagram.com/SyntheticProfile");
    await card.getByText("Social search nodes").click();
    for (const platform of platforms) {
      await expect(card.getByRole("link", { name: `${platform} search shortcut`, exact: true })).toBeVisible();
    }
    const gap = await card.locator(".social-investigation .social-matrix").first().evaluate(list => {
      const rows = [...list.children].map(row => row.getBoundingClientRect());
      return Math.min(...rows.slice(1).map((row, index) => row.top - rows[index].bottom));
    });
    expect(gap).toBeGreaterThanOrEqual(8);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    await card.getByRole("button", { name: "Revoke Instagram observation" }).click();
    await expect(card.getByRole("link", { name: "Instagram observed profile" })).toHaveCount(0);
    expect(external).toEqual([]);
    console.log(`V7-G2/G5 Chromium ${width}px seven search nodes in both tabs, canonical pin/revoke, zero third-party requests, ${gap}px gap and ${contrast.toFixed(2)}:1 link contrast`);
  });
}
