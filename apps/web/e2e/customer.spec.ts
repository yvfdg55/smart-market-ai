import { expect, test } from "@playwright/test";

import {
  PASSWORD,
  RED_PNG_BASE64,
  registerViaUi,
  seedProduct,
  seedProductWithImage,
  uniqueEmail,
  useEnglish,
} from "./helpers";

test.describe("customer journey", () => {
  test.beforeEach(async ({ page }) => {
    await useEnglish(page);
  });

  test("registers, buys, reviews, asks a question and edits the profile", async ({ page, request }) => {
    const product = await seedProduct(request, "cust");
    const email = uniqueEmail("cust");

    await registerViaUi(page, { name: "E2E Customer", email, role: "CUSTOMER" });
    await expect(page.getByRole("heading", { name: "Smart Market AI" })).toBeVisible();

    // Wishlist
    await page.goto(`/customer/products/${product.id}`);
    await expect(page.getByRole("heading", { name: product.name })).toBeVisible();
    await page.getByRole("button", { name: "Add to wishlist" }).click();
    await page.waitForURL(/wishlisted=1/);
    await expect(page.getByText("Added to your wishlist")).toBeVisible();
    await page.goto("/customer/wishlist");
    await expect(page.locator("body")).toContainText(product.name);

    // Question (answered by the seller later; the customer sees the confirmation).
    await page.goto(`/customer/products/${product.id}`);
    await page.fill("#question-body", "Is this available in blue?");
    await page.getByRole("button", { name: "Send question" }).click();
    await page.waitForURL(/asked=1/);
    await expect(page.getByText("Your question was sent")).toBeVisible();

    // Cart, checkout, payment
    await page.goto(`/customer/products/${product.id}`);
    await page.getByRole("button", { name: "Add to cart" }).click();
    await page.waitForURL("**/customer/cart");
    await expect(page.locator("body")).toContainText(product.name);
    await page.getByRole("link", { name: "Checkout" }).click();
    await page.waitForURL("**/customer/checkout");
    await page.fill('input[name="name"]', "E2E Customer");
    await page.fill('input[name="phone"]', "+201000000000");
    await page.fill('input[name="address"]', "12 Example Street");
    await page.fill('input[name="city"]', "Cairo");
    await page.getByRole("button", { name: "Place order" }).click();
    await page.waitForURL(/\/customer\/orders\/[0-9a-f-]+$/);
    await expect(page.getByRole("heading", { name: "Order details" })).toBeVisible();
    await page.getByRole("button", { name: "Pay now" }).click();
    await expect(page.getByRole("button", { name: "Pay now" })).toHaveCount(0);
    await expect(page.locator("body")).toContainText("Paid");

    // Review after purchase
    await page.goto(`/customer/products/${product.id}`);
    await page.selectOption("#review-rating", "5");
    await page.fill("#review-comment", "Excellent quality");
    await page.getByRole("button", { name: "Submit review" }).click();
    await expect(page.locator("body")).toContainText("Excellent quality");
    await page.goto("/customer/reviews");
    await expect(page.locator("body")).toContainText(product.name);
    await expect(page.locator("body")).toContainText("Excellent quality");

    // Profile
    await page.goto("/customer/profile");
    await page.fill('input[name="full_name"]', "E2E Customer Updated");
    await page.fill('input[name="phone"]', "+201115550101");
    await page.getByRole("button", { name: "Save" }).click();
    await page.waitForURL(/saved=1/);
    await expect(page.getByText("Your details were saved")).toBeVisible();
  });

  test("searches semantically, sees recommendations and uses visual search", async ({ page, request }) => {
    const product = await seedProductWithImage(request, "vis");
    const email = uniqueEmail("cust-ai");
    await registerViaUi(page, { name: "AI Customer", email, role: "CUSTOMER" });

    await page.goto("/customer");
    await expect(page.getByRole("heading", { name: "Recommended for you" })).toBeVisible();

    const query = encodeURIComponent(product.name);
    await page.goto(`/customer/products?q=${query}&mode=hybrid&sort=price_asc`);
    await expect(page.locator("body")).toContainText("results");
    await expect(page.locator("body")).toContainText(product.name);
    await expect(page.locator("#mode")).toHaveValue("hybrid");
    await expect(page.locator("#sort")).toHaveValue("price_asc");

    await page.goto("/customer/products");
    await page.setInputFiles("#visual-query", {
      name: "query.png",
      mimeType: "image/png",
      buffer: Buffer.from(RED_PNG_BASE64, "base64"),
    });
    await page.getByRole("button", { name: "Search by photo" }).click();
    await expect(page.locator("body")).toContainText(product.name);
    await expect(page.locator("body")).toContainText("similar");
  });

  test("cannot open seller or admin pages", async ({ page }) => {
    const email = uniqueEmail("cust-guard");
    await registerViaUi(page, { name: "Guard Customer", email, role: "CUSTOMER" });
    await page.goto("/seller");
    await page.waitForURL("**/forbidden");
    await expect(page.getByRole("heading", { name: "Forbidden" })).toBeVisible();
    await page.goto("/admin");
    await page.waitForURL("**/forbidden");
    await expect(page.getByRole("heading", { name: "Forbidden" })).toBeVisible();
  });

  test("anonymous visitors are redirected to login from private pages", async ({ page }) => {
    await page.goto("/customer/orders");
    await page.waitForURL("**/login");
    expect(page.url()).toContain("/login");
    await page.goto("/seller/analytics");
    await page.waitForURL("**/login");
  });

  test("package password constant is exposed for the helpers", () => {
    expect(PASSWORD).toBe("Str0ngPassw0rd!");
  });
});
