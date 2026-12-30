import { expect, request as playwrightRequest, test } from "@playwright/test";

import { API_URL, PASSWORD, browserLogin, enableMfaViaApi, useEnglish } from "./helpers";

const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL;
const ADMIN_TOTP_SECRET = process.env.E2E_ADMIN_TOTP_SECRET;
const SUPPORT_EMAIL = process.env.E2E_SUPPORT_EMAIL;

async function prepareStaffLogin(email: string, configuredSecret?: string): Promise<string> {
  const api = await playwrightRequest.newContext({ baseURL: API_URL });
  const login = await api.post("/api/v1/auth/login", { data: { email, password: PASSWORD } });
  expect(login.status()).toBe(200);
  const body = await login.json();
  if (body.mfa_required) {
    if (!configuredSecret) {
      test.skip(true, `${email} already has MFA enabled; set its TOTP secret env variable`);
    }
    await api.dispose();
    return configuredSecret as string;
  }
  const secret = await enableMfaViaApi(api, body.csrf_token);
  await api.dispose();
  return secret;
}

test.describe("admin and support journeys", () => {
  test.beforeEach(async ({ page }) => {
    await useEnglish(page);
  });

  test("administrator signs in with MFA and opens moderation, settings and oversight pages", async ({
    page,
  }) => {
    test.skip(!ADMIN_EMAIL, "Set E2E_ADMIN_EMAIL to an ADMIN account (without MFA yet) to run this test");
    const secret = await prepareStaffLogin(ADMIN_EMAIL as string, ADMIN_TOTP_SECRET);

    await browserLogin(page, ADMIN_EMAIL as string, PASSWORD, secret);
    await page.waitForURL("**/admin");
    await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();

    for (const [path, heading] of [
      ["/admin/reports", "Reports & analytics"],
      ["/admin/products", "Product moderation"],
      ["/admin/settings", "System settings"],
      ["/admin/security", "Security monitoring"],
      ["/admin/fraud", "Fraud signals"],
      ["/admin/models", "Local models"],
      ["/admin/commissions", "Commissions"],
      ["/admin/refunds", "Refunds"],
      ["/admin/audit", "Audit log"],
    ] as const) {
      await page.goto(path);
      await expect(page.getByRole("heading", { name: heading }).first()).toBeVisible();
    }
  });

  test("support agent signs in with MFA and opens the support dashboard", async ({ page }) => {
    test.skip(!SUPPORT_EMAIL, "Set E2E_SUPPORT_EMAIL to a SUPPORT account (without MFA yet) to run this test");
    const secret = await prepareStaffLogin(SUPPORT_EMAIL as string, process.env.E2E_SUPPORT_TOTP_SECRET);

    await browserLogin(page, SUPPORT_EMAIL as string, PASSWORD, secret);
    await page.waitForURL(/\/support/);
    await expect(page.getByRole("heading", { name: "Tickets" })).toBeVisible();
  });
});
