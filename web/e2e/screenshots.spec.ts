import { expect, test } from "@playwright/test";

// Captures the README screenshots. Not part of the normal run:
//   SCREENSHOTS=1 E2E_BASE_URL=https://… npx playwright test screenshots
test.skip(!process.env.SCREENSHOTS, "Set SCREENSHOTS=1 to capture README screenshots");
test.use({ viewport: { width: 1280, height: 800 } });

const out = (name: string) => `../docs/screenshots/${name}.png`;

// Keep the account's real address out of published images.
async function shot(page: import("@playwright/test").Page, name: string) {
  await page.waitForLoadState("networkidle");
  await page.evaluate(() => {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (/\S+@\S+\.\w+/.test(n.textContent ?? "")) {
        n.textContent = n.textContent!.replace(/\S+@\S+\.\w+/g, "demo@example.com");
      }
    }
  });
  await page.screenshot({ path: out(name) });
}

test("README screenshots", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto("/login");
  await page.waitForLoadState("networkidle"); // a hidden copy of the page exists while it streams
  await shot(page, "1-sign-in");
  await page.getByLabel("Email").fill(process.env.E2E_EMAIL!);
  await page.getByLabel("Password").fill(process.env.E2E_PASSWORD!);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Your files" })).toBeVisible();
  await page.waitForTimeout(1500);
  await shot(page, "2-files");

  await page.goto("/search?q=quarterly%20revenue");
  await expect(page.locator("ol mark").first()).toBeVisible({ timeout: 20_000 });
  await shot(page, "3-search");

  await page.locator("ol a[href*='/files/']").first().click();
  await expect(page.locator(".react-pdf__Page__textContent mark").first()).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(1000);
  await shot(page, "4-document-at-passage");

  await page.goto("/search?q=submarine%20museum&type=video");
  await expect(page.locator("ol mark").first()).toBeVisible({ timeout: 20_000 });
  await page.locator("ol a[href*='t=']").first().click();
  await expect(page.locator("video")).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(3000);
  await shot(page, "5-video-at-second");
});
