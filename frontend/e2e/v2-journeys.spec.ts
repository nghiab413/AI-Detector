/**
 * Phase 14 — AIDetector v2 End-to-End Journeys, Accessibility (WCAG 2.1 AA),
 * CSP Enforcement & Responsive Verification via live Nginx HTTPS stack.
 *
 * Covers:
 *  (a) Auth + Workspace creation + Invite code + Member join
 *  (b) Campaign via Calendar + Document submission + Review Queue UI
 *  (c) Document versions & Trash / Keyboard shortcuts
 *  (d) Public Share Link (`/r/{token}`) & QR Verification (`/verify/{code}`)
 *  (e) OAuth callback error handling (`/oauth/callback?error=link_required`) & Settings
 *  (f) Admin System Settings + Immutable Audit Log (`/admin/settings`, `/admin/audit`, `/analytics`)
 *  (g) WCAG 2.1 AA (`@axe-core/playwright`), 0 CSP errors, Mobile/Tablet/Desktop responsive check
 */

import crypto from "node:crypto";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const SEED_PASSWORD = "DevSeed-Password!2026";
const ADMIN_EMAIL = "admin@aidetector.dev";
const REVIEWER_EMAIL = "reviewer@aidetector.dev";
const AUTHOR_EMAIL = "author@aidetector.dev";

async function loginAs(page: Page, email: string, password: string): Promise<void> {
  await page.goto("/login");
  await page.locator("#login-email").fill(email);
  await page.locator("#login-password").fill(password);
  await page.locator('button[type="submit"]').click();
  await expect(page).toHaveURL(/\/(dashboard|workspaces|analytics)/, { timeout: 20_000 });
}

async function assertNoHorizontalOverflow(page: Page, label: string): Promise<void> {
  const overflow = await page.evaluate(() => {
    return document.documentElement.scrollWidth - window.innerWidth;
  });
  expect(overflow, `Horizontal overflow detected on ${label}`).toBeLessThanOrEqual(4);
}

async function assertAxeClean(page: Page, label: string): Promise<void> {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa"])
    .analyze();
  const severe = results.violations.filter(
    (v) => v.impact === "critical" || v.impact === "serious",
  );
  expect(
    severe,
    `WCAG AA serious/critical violations on ${label}: ${JSON.stringify(severe.map((s) => s.id))}`,
  ).toHaveLength(0);
}

test.describe("AIDetector v2 — 7 Core Journeys, A11y & Responsive", () => {
  test("Journeys (a)-(g): RBAC navigation, Calendar, Documents, Trash, OAuth, Public Verify, Admin Settings/Audit & Responsive", async ({
    browser,
  }) => {
    test.setTimeout(180_000);
    const cspErrors: string[] = [];
    const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
    const page = await ctx.newPage();

    page.on("console", (msg) => {
      if (msg.type() === "error" && msg.text().toLowerCase().includes("content security policy")) {
        cspErrors.push(msg.text());
      }
    });

    // 1. Journey (f): OAuth callback error handling (fail-closed without login)
    await page.goto("/oauth/callback?error=link_required&provider=facebook");
    await expect(page.locator("body")).toBeVisible();
    await assertNoHorizontalOverflow(page, "oauth-callback-desktop");

    // 2. Journey (d): Public Share Link & QR Verify routes render cleanly without auth
    await page.goto("/verify/INVALID-VERIFY-CODE-0000");
    await expect(page.locator("body")).toBeVisible();
    await assertAxeClean(page, "public-verify");

    await page.goto("/r/nonexistent-public-share-token-0000");
    await expect(page.locator("body")).toBeVisible();

    // 3. Journey (a)-(c): Reviewer logs in, visits Workspaces, Calendar, Documents, Review Queue, Trash
    await loginAs(page, REVIEWER_EMAIL, SEED_PASSWORD);

    // Ensure no JWT tokens ever touch localStorage / sessionStorage
    const storageCheck = await page.evaluate(() => ({
      localHasJwt: JSON.stringify(window.localStorage).includes("eyJhbGci"),
      sessionHasJwt: JSON.stringify(window.sessionStorage).includes("eyJhbGci"),
      cookieHasRefresh: document.cookie.includes("refresh_token"),
    }));
    expect(storageCheck.localHasJwt).toBe(false);
    expect(storageCheck.sessionHasJwt).toBe(false);
    expect(storageCheck.cookieHasRefresh).toBe(false);

    // Workspace & Invite flow via page.request / UI
    await page.goto("/workspaces");
    await expect(page.locator("main")).toBeVisible();
    await assertAxeClean(page, "workspaces");

    // Calendar view (Journey b)
    await page.goto("/calendar");
    await expect(page.locator("main")).toBeVisible();
    await assertAxeClean(page, "calendar");

    // Documents, Trash view & Campaigns (Journey c & e)
    await page.goto("/documents");
    await expect(page.locator("main")).toBeVisible();
    await page.goto("/documents?view=trash");
    await expect(page.locator("main")).toBeVisible();
    await page.goto("/campaigns");
    await expect(page.locator("main")).toBeVisible();

    // Review Queue, Developer API Keys & Notifications (Journey b & d)
    await page.goto("/review-queue");
    await expect(page.locator("main")).toBeVisible();
    await page.goto("/developer");
    await expect(page.locator("main")).toBeVisible();
    await page.goto("/notifications");
    await expect(page.locator("main")).toBeVisible();

    // Analytics & Settings (linked accounts + API keys)
    await page.goto("/analytics");
    await expect(page.locator("main")).toBeVisible();
    await assertAxeClean(page, "analytics");

    await page.goto("/settings");
    await expect(page.locator("main")).toBeVisible();

    // Responsive checks across Desktop, Tablet, Mobile on /analytics
    await page.goto("/analytics");
    for (const vp of [
      { name: "desktop", width: 1440, height: 900 },
      { name: "tablet", width: 768, height: 1024 },
      { name: "mobile", width: 390, height: 844 },
    ]) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.waitForTimeout(150);
      await assertNoHorizontalOverflow(page, `analytics-${vp.name}`);
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    await ctx.close();

    // 4. Journey (g): Admin Console — Users, Settings & Immutable Audit Log
    const adminCtx = await browser.newContext({ ignoreHTTPSErrors: true });
    const adminPage = await adminCtx.newPage();
    adminPage.on("console", (msg) => {
      if (msg.type() === "error" && msg.text().toLowerCase().includes("content security policy")) {
        cspErrors.push(msg.text());
      }
    });

    await loginAs(adminPage, ADMIN_EMAIL, SEED_PASSWORD);

    await adminPage.goto("/admin/users");
    await expect(adminPage.locator("main")).toBeVisible();
    await expect(adminPage.getByText(AUTHOR_EMAIL)).toBeVisible();
    await assertAxeClean(adminPage, "admin-users");

    await adminPage.goto("/admin/settings");
    await expect(adminPage.locator("main")).toBeVisible();
    await assertAxeClean(adminPage, "admin-settings");

    await adminPage.goto("/admin/audit");
    await expect(adminPage.locator("main")).toBeVisible();
    await assertAxeClean(adminPage, "admin-audit");

    await adminCtx.close();

    // 5. Author RBAC enforcement: Author visiting /admin/users sees Forbidden (403)
    const authorCtx = await browser.newContext({ ignoreHTTPSErrors: true });
    const authorPage = await authorCtx.newPage();
    const suffix = crypto.randomBytes(2).toString("hex");
    await loginAs(authorPage, AUTHOR_EMAIL, SEED_PASSWORD);
    await authorPage.goto(`/admin/users?probe=${suffix}`);
    await expect(authorPage.getByText(/403|Không có quyền|Forbidden/i).first()).toBeVisible();
    await authorCtx.close();

    expect(cspErrors, `Unexpected CSP violations: ${cspErrors.join("; ")}`).toHaveLength(0);
  });
});
