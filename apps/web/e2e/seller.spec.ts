import { expect, test } from "@playwright/test";

import { registerViaUi, uniqueEmail, useEnglish } from "./helpers";

test.describe("seller journey", () => {
  test.beforeEach(async ({ page }) => {
    await useEnglish(page);
  });

  test("creates a store, publishes a product, edits the store and views analytics", async ({ page }) => {
    const email = uniqueEmail("sell");
    await registerViaUi(page, { name: "E2E Seller", email, role: "SELLER" });

    const slug = `e2e-shop-${Date.now()}`;
    await page.getByRole("heading", { name: "Create store" }).first().waitFor();
    await page.fill('input[name="name"]', "E2E Shop");
    await page.fill('input[name="slug"]', slug);
    await page.fill('input[name="description"]', "An end-to-end test store");
    await page.getByRole("button", { name: "Create store" }).click();
    await expect(page.locator("body")).toContainText("E2E Shop");

    // Publish a product
    await page.goto("/seller/products");
    await page.fill('input[name="name_ar"]', "منتج اختبار");
    await page.fill('input[name="name_en"]', "E2E Product");
    await page.fill('input[name="slug"]', `e2e-item-${Date.now()}`);
    await page.fill('input[name="price_cents"]', "4500");
    await page.fill('input[name="stock_quantity"]', "6");
    await page.selectOption('select[name="status"]', "published");
    await page.getByRole("button", { name: "New product" }).click();
    await expect(page.locator("body")).toContainText("E2E Product");

    // Store profile edit
    await page.goto("/seller/store");
    await page.fill('input[name="name"]', "E2E Shop Renamed");
    await page.getByRole("button", { name: "Save" }).click();
    await page.waitForURL(/saved=1/);
    await expect(page.getByText("Store details saved")).toBeVisible();

    // Analytics, inventory and questions pages load for the seller
    await page.goto("/seller/analytics");
    await expect(page.getByRole("heading", { name: "Sales analytics" })).toBeVisible();
    await expect(page.locator("body")).toContainText("Gross sales");

    await page.goto("/seller/inventory");
    await expect(page.getByRole("heading", { name: "Inventory" })).toBeVisible();
    await expect(page.locator("body")).toContainText("E2E Product");

    await page.goto("/seller/questions");
    await expect(page.getByRole("heading", { name: "Customer questions" })).toBeVisible();

    await page.goto("/seller/reviews");
    await expect(page.getByRole("heading", { name: "Store reviews" })).toBeVisible();

    await page.goto("/seller/notifications");
    await expect(page.getByRole("heading", { name: "Notifications" })).toBeVisible();
  });

  test("cannot open admin pages", async ({ page }) => {
    const email = uniqueEmail("sell-guard");
    await registerViaUi(page, { name: "Guard Seller", email, role: "SELLER" });
    await page.goto("/admin");
    await page.waitForURL("**/forbidden");
    await expect(page.getByRole("heading", { name: "Forbidden" })).toBeVisible();
  });
});
