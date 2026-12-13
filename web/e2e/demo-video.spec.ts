import { writeFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

// Records the ~60-second demo video. Not part of the normal run:
//   DEMO_VIDEO=1 E2E_BASE_URL=https://… E2E_EMAIL=… E2E_PASSWORD=… npx playwright test demo-video
test.skip(!process.env.DEMO_VIDEO, "Set DEMO_VIDEO=1 to record the demo video");
const size = { width: 1280, height: 720 };
test.use({ viewport: size, video: { mode: "on", size } });

/** A small two-page PDF; page 2 holds `phrase`. */
function makePdf(title: string, phrase: string): Buffer {
  const page = (text: string) => `BT /F1 16 Tf 72 700 Td (${text}) Tj ET`;
  const streams = [page(title), page(`Decision: ${phrase} approved by the board.`)];
  const objs: string[] = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [4 0 R 6 0 R] /Count 2 >>",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
  ];
  streams.forEach((s, i) => {
    objs.push(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents ${5 + i * 2} 0 R /Resources << /Font << /F1 3 0 R >> >> >>`,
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

/** A caption bar at the bottom of the page (re-added after full navigations). */
async function caption(page: Page, text: string) {
  await page.evaluate((t) => {
    let el = document.getElementById("demo-caption");
    if (!el) {
      el = document.createElement("div");
      el.id = "demo-caption";
      Object.assign(el.style, {
        position: "fixed", left: "50%", bottom: "28px", transform: "translateX(-50%)",
        background: "rgba(17,17,17,0.9)", color: "#fff", font: "600 19px system-ui, sans-serif",
        padding: "12px 22px", borderRadius: "12px", zIndex: "99999", pointerEvents: "none",
        boxShadow: "0 6px 24px rgba(0,0,0,.25)", maxWidth: "80%", textAlign: "center",
      });
      document.body.appendChild(el);
    }
    el.textContent = t;
  }, text);
}

const pause = (page: Page, ms: number) => page.waitForTimeout(ms);

test("demo video", async ({ page }) => {
  test.setTimeout(240_000);
  writeFileSync("test-results/demo-video-t0.txt", String(Date.now()));
  // 1. Sign in
  await page.goto("/login");
  await page.waitForLoadState("networkidle");
  const start = Date.now(); // the video is cut to start here
  await caption(page, "Search Platform: upload files, then search inside them");
  await pause(page, 2500);
  await page.getByLabel("Email").pressSequentially(process.env.E2E_EMAIL!, { delay: 35 });
  await page.getByLabel("Password").fill(process.env.E2E_PASSWORD!);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Your files" })).toBeVisible();
  await caption(page, "1,200+ files: PDFs, Word, text, video and audio");
  await pause(page, 2500);

  // 2. Upload straight to storage, processed in the background
  const name = "Board Minutes March.pdf";
  await caption(page, "Upload: files go straight to storage, then get processed");
  await page.locator('input[type="file"]').setInputFiles({
    name,
    mimeType: "application/pdf",
    buffer: makePdf("Board Minutes - March", "solar rooftop programme"),
  });
  const row = page.locator('section[aria-label="Your files"] li', { hasText: name });
  await expect(row).toContainText("Ready", { timeout: 120_000 });
  await caption(page, "Ready: every word is now searchable");
  await pause(page, 2000);

  // 3. Search across everything
  await page.keyboard.press("/");
  await expect(page).toHaveURL(/\/search/);
  await expect(page.locator("#search-input")).toBeVisible();
  await caption(page, "Search across all files, with highlighted snippets");
  await page.locator("#search-input").pressSequentially("quarterly revenue", { delay: 70 });
  await expect(page.locator("ol mark").first()).toBeVisible({ timeout: 20_000 });
  await pause(page, 3000);

  // 4. Open at the exact passage
  await caption(page, "Each result opens the file at the exact page and passage");
  await page.locator("ol a[href*='/files/']").first().click();
  await expect(page.locator(".react-pdf__Page__textContent mark").first()).toBeVisible({ timeout: 30_000 });
  await caption(page, "Words marked, passage tinted, Next jumps to the next match");
  await pause(page, 3000);
  await page.getByRole("button", { name: /Next/ }).click();
  await pause(page, 2500);

  // 5. Typo correction
  await page.goto("/search");
  await expect(page.locator("#search-input")).toBeVisible();
  await caption(page, "Typos are corrected automatically");
  await page.locator("#search-input").pressSequentially("quartrly revenu", { delay: 80 });
  await expect(page.getByText(/showing results for/i)).toBeVisible({ timeout: 20_000 });
  await caption(page, "“quartrly revenu” → showing results for “quarterly revenue”");
  await pause(page, 3000);

  // 6. The new upload is searchable too
  await page.locator("#search-input").fill("");
  await page.locator("#search-input").pressSequentially("solar rooftop", { delay: 70 });
  await expect(page.locator("ol").getByText(name).first()).toBeVisible({ timeout: 20_000 });
  await caption(page, "The file uploaded a minute ago is already found, on page 2");
  await pause(page, 3000);

  // 7. Video at the exact second
  await page.locator("#search-input").fill("");
  await caption(page, "Search inside videos: speech is transcribed with timestamps");
  await page.locator("#search-input").pressSequentially("submarine museum", { delay: 70 });
  await expect(page.locator("ol").getByText("planning-meeting.mp4").first()).toBeVisible({ timeout: 20_000 });
  await pause(page, 1500);
  await page.locator("ol a[href*='t=']").first().click();
  await expect(page.locator("video")).toBeVisible({ timeout: 30_000 });
  await caption(page, "The video starts at the second the words are spoken (0:26)");
  await pause(page, 6000);

  // End card (the clean-up after it is cut from the video)
  await page.setContent(`
    <body style="margin:0;height:100vh;display:grid;place-items:center;background:#111;color:#fff;font-family:system-ui,sans-serif">
      <div style="text-align:center">
        <div style="font-size:44px;font-weight:700">Search Platform</div>
        <div style="font-size:22px;margin-top:14px;color:#bbb">Next.js · FastAPI · Postgres full-text search · Cloudflare R2 · Whisper</div>
        <div style="font-size:20px;margin-top:26px;color:#ddd">search p95 56 ms over 1,216 files</div>
      </div>
    </body>`);
  await pause(page, 3500);
  writeFileSync("test-results/demo-video-length.txt", String((Date.now() - start) / 1000));
  writeFileSync("test-results/demo-video-start.txt", String(start));

  // Clean up: remove the uploaded file again
  await page.goto("/");
  await page.waitForLoadState("networkidle"); // a hidden copy of the page exists while it streams
  page.once("dialog", (d) => d.accept());
  const deleted = page.waitForResponse(
    (r) => r.request().method() === "DELETE" && r.url().includes("/files/") && r.ok(),
  );
  await page.getByRole("button", { name: `Delete ${name}` }).click();
  await expect(row).toHaveCount(0);
  await deleted; // the row disappears at once; make sure the server really deleted it
});
