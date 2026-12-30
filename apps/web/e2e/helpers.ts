import crypto from "node:crypto";

import { expect, type APIRequestContext, type Page } from "@playwright/test";

export const API_URL = process.env.E2E_API_URL ?? "http://127.0.0.1:8001";
export const WEB_URL = process.env.E2E_BASE_URL ?? "http://127.0.0.1:3000";
export const PASSWORD = "Str0ngPassw0rd!";

export function uniqueEmail(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@example.com`;
}

/** Switch the browser to the English dictionary so labels are stable. */
export async function useEnglish(page: Page): Promise<void> {
  await page.context().addCookies([{ name: "sma_locale", value: "en", url: WEB_URL }]);
}

/** Parse and verify the browser sign-in form for an already created account. */
export async function browserLogin(
  page: Page,
  email: string,
  password: string,
  totpSecret?: string,
): Promise<void> {
  await page.goto("/login");
  await page.fill('input[name="email"]', email);
  await page.fill('input[name="password"]', password);
  await page.click('button[type="submit"]');
  if (totpSecret) {
    await page.waitForSelector('input[name="code"]');
    await page.fill('input[name="code"]', totp(totpSecret));
    await page.click('button[type="submit"]');
  }
}

/** Register through the UI and wait for the role home page. */
export async function registerViaUi(
  page: Page,
  opts: { name: string; email: string; role: "CUSTOMER" | "SELLER" },
): Promise<void> {
  await page.goto("/register");
  await page.fill('input[name="full_name"]', opts.name);
  await page.fill('input[name="email"]', opts.email);
  await page.fill('input[name="password"]', PASSWORD);
  await page.selectOption('select[name="role"]', opts.role);
  await page.click('button[type="submit"]');
  await page.waitForURL(opts.role === "SELLER" ? "**/seller" : "**/customer");
}

/** Register + sign in through the JSON API; the request context keeps the session cookie. */
export async function apiRegisterAndLogin(
  request: APIRequestContext,
  email: string,
  role: "CUSTOMER" | "SELLER" = "CUSTOMER",
): Promise<string> {
  const created = await request.post(`${API_URL}/api/v1/auth/register`, {
    data: { email, password: PASSWORD, full_name: "E2E User", role },
  });
  expect(created.status()).toBe(201);
  const login = await request.post(`${API_URL}/api/v1/auth/login`, {
    data: { email, password: PASSWORD },
  });
  expect(login.status()).toBe(200);
  const payload = await login.json();
  return payload.csrf_token as string;
}

export interface SeededProduct {
  id: string;
  name: string;
  slug: string;
  sellerEmail: string;
}

/** Create a seller with a store and one published product over the API. */
export async function seedProduct(
  request: APIRequestContext,
  prefix: string,
  priceCents = 5000,
): Promise<SeededProduct> {
  const sellerEmail = uniqueEmail(`${prefix}-seller`);
  const csrfToken = await apiRegisterAndLogin(request, sellerEmail, "SELLER");
  const slug = `${prefix}-shop-${Date.now()}`;
  const store = await request.post(`${API_URL}/api/v1/seller/store`, {
    data: { name: `Shop ${prefix}`, slug },
    headers: { "X-CSRF-Token": csrfToken },
  });
  expect(store.status()).toBe(201);
  const name = `E2E product ${prefix} ${Date.now()}`;
  const product = await request.post(`${API_URL}/api/v1/seller/products`, {
    data: {
      slug: `${prefix}-item-${Date.now()}`,
      name_ar: name,
      name_en: name,
      price_cents: priceCents,
      stock_quantity: 7,
      status: "published",
    },
    headers: { "X-CSRF-Token": csrfToken },
  });
  expect(product.status()).toBe(201);
  const body = await product.json();
  return { id: body.id, name, slug: body.slug, sellerEmail };
}

/** RFC 6238 TOTP (SHA-1, 6 digits, 30s) compatible with the API's MFA codes. */
export function totp(secret: string, now = Date.now()): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  const cleaned = secret.replace(/=+$/, "").toUpperCase().replace(/\s+/g, "");
  let bits = "";
  for (const char of cleaned) {
    const index = alphabet.indexOf(char);
    if (index >= 0) bits += index.toString(2).padStart(5, "0");
  }
  const bytes: number[] = [];
  for (let i = 0; i + 8 <= bits.length; i += 8) bytes.push(parseInt(bits.slice(i, i + 8), 2));
  const counter = Math.floor(now / 1000 / 30);
  const buffer = Buffer.alloc(8);
  buffer.writeUInt32BE(Math.floor(counter / 2 ** 32), 0);
  buffer.writeUInt32BE(counter >>> 0, 4);
  const digest = crypto.createHmac("sha1", Buffer.from(bytes)).update(buffer).digest();
  const offset = digest[digest.length - 1] & 0x0f;
  const code = ((digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).toString().padStart(6, "0");
  return code;
}

/** Enroll and activate MFA for the API session in the given request context. */
export async function enableMfaViaApi(request: APIRequestContext, csrfToken: string): Promise<string> {
  const enroll = await request.post(`${API_URL}/api/v1/auth/mfa/enroll`, {
    headers: { "X-CSRF-Token": csrfToken },
  });
  expect(enroll.status()).toBe(200);
  const { secret } = await enroll.json();
  const activate = await request.post(`${API_URL}/api/v1/auth/mfa/activate`, {
    data: { code: totp(secret) },
    headers: { "X-CSRF-Token": csrfToken },
  });
  expect(activate.status()).toBe(200);
  return secret as string;
}

export const RED_PNG_BASE64 =
  "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAGUlEQVR4nGO8IyLCQApgIkn1qIZRDUNKAwBPPQEk9Gy6AQAAAABJRU5ErkJggg==";

/** Create a seller, store and published product that carries one product image. */
export async function seedProductWithImage(
  request: APIRequestContext,
  prefix: string,
  priceCents = 5000,
): Promise<SeededProduct> {
  const sellerEmail = uniqueEmail(`${prefix}-seller`);
  const csrfToken = await apiRegisterAndLogin(request, sellerEmail, "SELLER");
  const slug = `${prefix}-shop-${Date.now()}`;
  const store = await request.post(`${API_URL}/api/v1/seller/store`, {
    data: { name: `Shop ${prefix}`, slug },
    headers: { "X-CSRF-Token": csrfToken },
  });
  expect(store.status()).toBe(201);
  const upload = await request.post(`${API_URL}/api/v1/media`, {
    multipart: {
      file: {
        name: "product.png",
        mimeType: "image/png",
        buffer: Buffer.from(RED_PNG_BASE64, "base64"),
      },
    },
    headers: { "X-CSRF-Token": csrfToken },
  });
  expect(upload.status()).toBe(201);
  const media = await upload.json();
  const name = `E2E product ${prefix} ${Date.now()}`;
  const product = await request.post(`${API_URL}/api/v1/seller/products`, {
    data: {
      slug: `${prefix}-item-${Date.now()}`,
      name_ar: name,
      name_en: name,
      price_cents: priceCents,
      stock_quantity: 7,
      status: "published",
      image_media_ids: [media.id],
    },
    headers: { "X-CSRF-Token": csrfToken },
  });
  expect(product.status()).toBe(201);
  const body = await product.json();
  return { id: body.id, name, slug: body.slug, sellerEmail };
}
