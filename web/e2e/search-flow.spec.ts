import { expect, test } from "@playwright/test";

/** A small valid PDF with two pages; the second contains `phrase`. */
function makePdf(phrase: string): Buffer {
  const page = (text: string) => `BT /F1 14 Tf 72 700 Td (${text}) Tj ET`;
  const streams = [page("Cover page of the end to end test document."), page(`The secret word is ${phrase} today.`)];
  const objs: string[] = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [4 0 R 6 0 R] /Count 2 >>",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
  ];
  streams.forEach((s, i) => {
    const content = 5 + i * 2;
    objs.push(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents ${content} 0 R /Resources << /Font << /F1 3 0 R >> >> >>`,
      `<< /Length ${s.length} >>\nstream\n${s}\nendstream`,
    );
  });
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

test("sign in → upload → search → open at the passage → delete", async ({ page }) => {
  const email = process.env.E2E_EMAIL;
  const password = process.env.E2E_PASSWORD;
  test.skip(!email || !password, "Set E2E_EMAIL and E2E_PASSWORD for the demo account");

  const word = `zephyrine${Date.now().toString(36)}`;
  const name = `e2e-${word}.pdf`;

  // Sign in
  await page.goto("/");
  await page.waitForLoadState("networkidle"); // a hidden copy of the page exists while it streams
  await expect(page).toHaveURL(/\/login/);
  await page.getByLabel("Email").fill(email!);
  await page.getByLabel("Password").fill(password!);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Your files" })).toBeVisible();

  // Upload and wait until processed
  await page.locator('input[type="file"]').setInputFiles({
    name,
    mimeType: "application/pdf",
    buffer: makePdf(word),
  });
  const row = page.locator('section[aria-label="Your files"] li', { hasText: name });
  await expect(row).toContainText("Ready", { timeout: 120_000 });

  // Search with the "/" shortcut
  await page.keyboard.press("/");
  await expect(page).toHaveURL(/\/search/);
  await expect(page.locator("#search-input")).toBeVisible();
  await page.locator("#search-input").fill(word);
  const result = page.getByRole("link", { name: /Page 2/ }).first();
  await expect(result).toBeVisible();
  await expect(page.locator("ol mark").first()).toHaveText(word);

  // Open: lands on page 2 with the word marked in the PDF
  await result.click();
  await expect(page).toHaveURL(/\/files\/.+page=2/);
  await expect(page.getByText("Page 2 of 2")).toBeVisible();
  await expect(page.locator(".react-pdf__Page__textContent mark").first()).toHaveText(word);

  // Clean up
  await page.getByRole("link", { name: "Files" }).click();
  page.once("dialog", (d) => d.accept());
  const deleted = page.waitForResponse(
    (r) => r.request().method() === "DELETE" && r.url().includes("/files/") && r.ok(),
  );
  await page.getByRole("button", { name: `Delete ${name}` }).click();
  await expect(row).toHaveCount(0);
  await deleted; // the row disappears at once; make sure the server really deleted it
});

test("signed-out visitors are sent to the login page and the API refuses them", async ({ page, request }) => {
  await page.goto("/search?q=anything");
  await expect(page).toHaveURL(/\/login\?next=%2Fsearch/);
  const api = process.env.E2E_API_URL ?? "http://localhost:8000";
  expect((await request.get(`${api}/search?q=anything`)).status()).toBe(401);
  expect((await request.get(`${api}/files`)).status()).toBe(401);
});
