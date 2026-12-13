import { randomBytes } from "node:crypto";
import { writeFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

// Creates a real account, so it is opt-in (sign-ups are limited to 3 per IP per hour):
//   E2E_SIGNUP=1 E2E_BASE_URL=https://… npx playwright test signup
// The account it creates is written to test-results/signup-email.txt for clean-up.
test.skip(!process.env.E2E_SIGNUP, "Set E2E_SIGNUP=1 to create a test account");

function makePdf(phrase: string): Buffer {
  const page = (text: string) => `BT /F1 14 Tf 72 700 Td (${text}) Tj ET`;
  const streams = [page("New account test"), page(`The keyword is ${phrase} here.`)];
  const objs = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [4 0 R 6 0 R] /Count 2 >>",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
  ];
  streams.forEach((s, i) =>
    objs.push(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents ${5 + i * 2} 0 R /Resources << /Font << /F1 3 0 R >> >> >>`,
      `<< /Length ${s.length} >>\nstream\n${s}\nendstream`,
    ),
  );
  let out = "%PDF-1.4\n";
  const offsets: number[] = [];
  objs.forEach((o, i) => {
    offsets.push(out.length);
    out += `${i + 1} 0 obj\n${o}\nendobj\n`;
  });
  const xref = out.length;
  out += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n`;
  out += offsets.map((o) => `${String(o).padStart(10, "0")} 00000 n \n`).join("");
  out += `trailer\n<< /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(out, "latin1");
}

test("create an account → it starts empty → upload → search", async ({ page }) => {
  test.setTimeout(180_000);
  const id = randomBytes(4).toString("hex");
  const email = `signup-test-${id}@example.com`;
  const password = `Pw-${randomBytes(9).toString("base64url")}`;
  const word = `quillwort${id}`;
  writeFileSync("test-results/signup-email.txt", email);

  // From the sign-in page to the sign-up page
  await page.goto("/login");
  await page.waitForLoadState("networkidle");
  await page.getByRole("link", { name: "Create an account" }).click();
  await expect(page).toHaveURL(/\/signup/);
  // Next keeps the previous page (sign-in) as a hidden copy, so work inside this form only.
  const form = page.locator("form").filter({ has: page.getByRole("button", { name: "Create account" }) });

  // Mismatched passwords are caught before anything is created
  await form.getByLabel("Email").fill(email);
  await form.getByRole("textbox", { name: "Password", exact: true }).fill(password);
  await form.getByLabel("Confirm password").fill(password + "x");
  await form.getByRole("button", { name: "Create account" }).click();
  await expect(form.getByRole("alert")).toHaveText("The two passwords don't match.");

  // Create it: signed straight in, with an empty file list
  await form.getByRole("textbox", { name: "Password", exact: true }).fill(password);
  await form.getByLabel("Confirm password").fill(password);
  await form.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Your files" })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText(email)).toBeVisible();
  await expect(page.locator('section[aria-label="Your files"] li')).toHaveCount(0);

  // The new account works like any other
  const name = `first-file-${id}.pdf`;
  await page.locator('input[type="file"]').setInputFiles({ name, mimeType: "application/pdf", buffer: makePdf(word) });
  const row = page.locator('section[aria-label="Your files"] li', { hasText: name });
  await expect(row).toContainText("Ready", { timeout: 120_000 });
  await page.keyboard.press("/");
  await expect(page.locator("#search-input")).toBeVisible();
  await page.locator("#search-input").fill(word);
  await expect(page.getByRole("link", { name: /Page 2/ }).first()).toBeVisible({ timeout: 20_000 });
  // It sees only its own file, not the demo data
  await page.locator("#search-input").fill("quarterly revenue");
  await expect(page.getByText(/No matches for/)).toBeVisible({ timeout: 20_000 });

  // Clean up the file (the account itself is removed afterwards)
  await page.getByRole("link", { name: "Files" }).click();
  page.once("dialog", (d) => d.accept());
  const deleted = page.waitForResponse((r) => r.request().method() === "DELETE" && r.ok());
  await page.getByRole("button", { name: `Delete ${name}` }).click();
  await deleted;
});
