import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { registerViaUi, seedProduct, uniqueEmail, useEnglish } from "./helpers";

async function expectNoSeriousViolations(page: Page, url: string): Promise<void> {
  await page.goto(url);
  await page.waitForLoadState("networkidle");
  const results = await new AxeBuilder({ page }).analyze();
  const serious = results.violations.filter(
    (violation) => violation.impact === "serious" || violation.impact === "critical",
  );
  expect(
    serious.map((violation) => ({ id: violation.id, nodes: violation.nodes.length, help: violation.help })),
  ).toEqual([]);
}

test.describe("accessibility smoke (axe)", () => {
  test("public pages", async ({ page }) => {
    await useEnglish(page);
    await expectNoSeriousViolations(page, "/login");
    await expectNoSeriousViolations(page, "/register");
    await expectNoSeriousViolations(page, "/customer");
    await expectNoSeriousViolations(page, "/customer/products");
    await expectNoSeriousViolations(page, "/customer/categories");
  });

  test("customer pages behind the session", async ({ page, request }) => {
    await useEnglish(page);
    const product = await seedProduct(request, "axe");
    await registerViaUi(page, { name: "Axe Customer", email: uniqueEmail("axe-cust"), role: "CUSTOMER" });
    await expectNoSeriousViolations(page, `/customer/products/${product.id}`);
    await expectNoSeriousViolations(page, "/customer/cart");
    await expectNoSeriousViolations(page, "/customer/profile");
    await expectNoSeriousViolations(page, "/customer/settings");
    await expectNoSeriousViolations(page, "/customer/wishlist");
  });

  test("seller pages behind the session", async ({ page }) => {
    await useEnglish(page);
    await registerViaUi(page, { name: "Axe Seller", email: uniqueEmail("axe-sell"), role: "SELLER" });
    const slug = `axe-shop-${Date.now()}`;
    await page.fill('input[name="name"]', "Axe Shop");
    await page.fill('input[name="slug"]', slug);
    await page.getByRole("button", { name: "Create store" }).click();
    await expect(page.locator("body")).toContainText("Axe Shop");
    await expectNoSeriousViolations(page, "/seller/products");
    await expectNoSeriousViolations(page, "/seller/analytics");
    await expectNoSeriousViolations(page, "/seller/questions");
  });

  test("direction follows the chosen locale", async ({ page }) => {
    await page.goto("/customer");
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    await expect(page.locator("html")).toHaveAttribute("lang", "ar");
    await useEnglish(page);
    await page.goto("/customer");
    await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
  });
});
