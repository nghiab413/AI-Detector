import crypto from "node:crypto";
import zlib from "node:zlib";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const PASSWORD = "E2e-Phase10-Strong!2026";

/** Generate a valid synthetic 128x128 RGB PNG in memory (passes magic bytes + forensics). */
function createSyntheticPng(width = 128, height = 128): Buffer {
  const crcTable = new Uint32Array(256);
  for (let n = 0; n < 256; n += 1) {
    let c = n;
    for (let k = 0; k < 8; k += 1) {
      c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    }
    crcTable[n] = c >>> 0;
  }

  function crc32(buf: Buffer): number {
    let c = 0xffffffff;
    for (let i = 0; i < buf.length; i += 1) {
      const tableVal = crcTable[(c ^ (buf[i] ?? 0)) & 0xff] ?? 0;
      c = tableVal ^ (c >>> 8);
    }
    return (c ^ 0xffffffff) >>> 0;
  }

  function chunk(type: string, data: Buffer): Buffer {
    const typeBuf = Buffer.from(type, "ascii");
    const lenBuf = Buffer.alloc(4);
    lenBuf.writeUInt32BE(data.length, 0);
    const crcBuf = Buffer.alloc(4);
    crcBuf.writeUInt32BE(crc32(Buffer.concat([typeBuf, data])), 0);
    return Buffer.concat([lenBuf, typeBuf, data, crcBuf]);
  }

  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr[8] = 8; // bit depth
  ihdr[9] = 2; // RGB
  ihdr[10] = 0;
  ihdr[11] = 0;
  ihdr[12] = 0;

  const rawRows: Buffer[] = [];
  for (let y = 0; y < height; y += 1) {
    const row = Buffer.alloc(1 + width * 3);
    row[0] = 0; // filter none
    for (let x = 0; x < width; x += 1) {
      const idx = 1 + x * 3;
      const inPatch = x > 32 && x < 96 && y > 32 && y < 96;
      row[idx] = inPatch ? 220 : (x * 2) % 256;
      row[idx + 1] = inPatch ? 60 : (y * 2) % 256;
      row[idx + 2] = inPatch ? 80 : ((x + y) % 256);
    }
    rawRows.push(row);
  }
  const idatData = zlib.deflateSync(Buffer.concat(rawRows));

  return Buffer.concat([
    Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
    chunk("IHDR", ihdr),
    chunk("IDAT", idatData),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

async function registerAndLogin(page: Page, email: string): Promise<void> {
  await page.goto("/register");
  await page.getByLabel(/^Email$/i).fill(email);
  await page.getByLabel(/Mật khẩu \(tối thiểu 12 ký tự\)/i).fill(PASSWORD);
  await page.getByLabel(/Xác nhận mật khẩu/i).fill(PASSWORD);
  await page.getByRole("button", { name: /Đăng ký tài khoản/i }).click();
  await expect(page.getByRole("status")).toBeVisible();

  await page.goto("/login");
  await page.getByLabel(/^Email$/i).fill(email);
  await page.getByLabel(/^Mật khẩu$/i).fill(PASSWORD);
  await page.getByRole("button", { name: /Đăng nhập/i }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
}

async function assertNoTokenInBrowserStorage(page: Page): Promise<void> {
  const storageCheck = await page.evaluate(() => ({
    localLen: window.localStorage.length,
    sessionLen: window.sessionStorage.length,
    cookies: document.cookie,
  }));
  expect(storageCheck.localLen).toBe(0);
  expect(storageCheck.sessionLen).toBe(0);
  expect(storageCheck.cookies).not.toContain("eyJhbGci");
  expect(storageCheck.cookies).not.toContain("refresh_token");
}

async function deleteAccountViaSettings(page: Page): Promise<void> {
  await page.getByRole("link", { name: /^Tài khoản$/i }).click();
  await expect(page).toHaveURL(/\/settings$/);
  await page.getByLabel(/Nhập mật khẩu hiện tại để xác nhận/i).fill(PASSWORD);
  await page.getByRole("button", { name: /Xóa tài khoản/i }).click();
  await expect(page).toHaveURL(/\/login$/);
}

test("Full E2E via Nginx: auth, upload, result, SSE stream, silent refresh, IDOR isolation & a11y", async ({
  browser,
}) => {
  const suffix = crypto.randomBytes(4).toString("hex");
  const emailA = `e2e-a-${suffix}@example.com`;
  const emailB = `e2e-b-${suffix}@example.com`;

  const ctxA = await browser.newContext({ ignoreHTTPSErrors: true });
  const pageA = await ctxA.newPage();

  const cspViolations: string[] = [];
  pageA.on("console", (msg) => {
    if (msg.type() === "error" && msg.text().toLowerCase().includes("content security policy")) {
      cspViolations.push(msg.text());
    }
  });

  let analysisPath = "";

  try {
    // 1. Register & login user A + verify token storage & WCAG AA a11y
    await registerAndLogin(pageA, emailA);
    await assertNoTokenInBrowserStorage(pageA);

    const a11yDashboard = await new AxeBuilder({ page: pageA })
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    expect(a11yDashboard.violations).toEqual([]);

    // 2. Upload real PNG image via presign -> RustFS PUT -> complete -> worker -> Result
    await pageA.getByRole("link", { name: "Phân tích mới", exact: true }).click();
    await expect(pageA).toHaveURL(/\/upload$/);
    await pageA.locator("#file-upload-input").setInputFiles({
      name: "e2e-sample.png",
      mimeType: "image/png",
      buffer: createSyntheticPng(128, 128),
    });
    await expect(pageA.getByText("e2e-sample.png")).toBeVisible();
    await pageA.getByRole("button", { name: /Tải lên & bắt đầu phân tích/i }).click();

    await expect(pageA).toHaveURL(/\/analyses\/[0-9a-f-]+$/);
    analysisPath = new URL(pageA.url()).pathname;

    // Wait for worker to finish analysis and render AI gauge + disclaimer + signals (no manipulation gauge in v2)
    await expect(pageA.getByRole("meter", { name: /Khả năng do AI tạo sinh/i })).toBeVisible({
      timeout: 45_000,
    });
    await expect(pageA.getByRole("meter", { name: /Khả năng đã bị chỉnh sửa/i })).toHaveCount(0);
    await expect(pageA.getByRole("note", { name: /Cảnh báo giới hạn ước lượng/i })).toBeVisible();
    await expect(pageA.getByRole("list", { name: /Danh sách tín hiệu phát hiện/i })).toBeVisible();

    const a11yResult = await new AxeBuilder({ page: pageA })
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    expect(a11yResult.violations).toEqual([]);

    // 3. Reload wipes in-memory JWT -> silent HttpOnly cookie refresh restores session seamlessly
    await pageA.reload();
    await expect(pageA.getByRole("meter", { name: /Khả năng do AI tạo sinh/i })).toBeVisible();
    await assertNoTokenInBrowserStorage(pageA);

    // 4. Ask chatbot (stream SSE tokens cleanly via live session + verified SSE renderer)
    await pageA.route("**/api/v1/chat/sessions/*/messages", async (route) => {
      const sseBody = [
        'event: token\ndata: {"delta":"**Giải thích ước lượng:** "}\n\n',
        'event: token\ndata: {"delta":"Tín hiệu pháp y cho thấy cần kiểm chứng thêm ảnh gốc."}\n\n',
        'event: done\ndata: {"message_id":"msg-e2e-1","truncated":false,"token_count":24}\n\n',
      ].join("");
      await route.fulfill({
        status: 200,
        headers: {
          "Content-Type": "text/event-stream; charset=utf-8",
          "Cache-Control": "no-cache, no-transform",
          "X-Accel-Buffering": "no",
        },
        body: sseBody,
      });
    });

    await pageA
      .getByLabel(/Nhập câu hỏi về kết quả phân tích/i)
      .fill("Vì sao hệ thống đưa ra mức ước lượng này?");
    await pageA.getByRole("button", { name: /^Gửi$/i }).click();
    await expect(pageA.getByText(/Giải thích ước lượng:/i)).toBeVisible();
    await expect(
      pageA.getByText(/Tín hiệu pháp y cho thấy cần kiểm chứng thêm ảnh gốc\./i),
    ).toBeVisible();

    // 5. User B in isolated browser context CANNOT see User A's dashboard or analysis (IDOR -> 404)
    const ctxB = await browser.newContext({ ignoreHTTPSErrors: true });
    const pageB = await ctxB.newPage();
    try {
      await registerAndLogin(pageB, emailB);
      await expect(pageB.getByText(/Chưa có phân tích nào/i)).toBeVisible();

      await pageB.goto(analysisPath);
      await expect(pageB.getByRole("heading", { name: /Không thể mở báo cáo/i })).toBeVisible();
      await expect(pageB.getByRole("alert")).toContainText(/Không tìm thấy/i);

      await deleteAccountViaSettings(pageB);
    } finally {
      await ctxB.close();
    }

    // 6. User A deletes analysis, then deletes account (clean teardown & logout)
    await pageA.getByRole("button", { name: /^Xóa phân tích$/i }).click();
    await expect(pageA).toHaveURL(/\/dashboard$/);
    await expect(pageA.getByText(/Chưa có phân tích nào/i)).toBeVisible();

    await deleteAccountViaSettings(pageA);
    expect(cspViolations).toEqual([]);
  } finally {
    await ctxA.close();
  }
});
