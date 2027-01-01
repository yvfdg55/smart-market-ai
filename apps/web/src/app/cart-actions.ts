"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { ApiError } from "@/lib/api";
import { authedFetch } from "@/lib/session";

export async function addToCartAction(formData: FormData): Promise<void> {
  const productId = String(formData.get("product_id") ?? "");
  const variantId = String(formData.get("variant_id") ?? "") || null;
  const quantity = Number(formData.get("quantity") ?? 1);
  try {
    await authedFetch("/api/v1/cart/items", {
      method: "POST",
      body: { product_id: productId, variant_id: variantId, quantity },
    });
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) redirect("/login");
    redirect(`/customer/products/${productId}?error=1`);
  }
  redirect("/customer/cart");
}

export async function updateCartItemAction(formData: FormData): Promise<void> {
  const itemId = String(formData.get("item_id") ?? "");
  const quantity = Number(formData.get("quantity") ?? 1);
  try {
    await authedFetch(`/api/v1/cart/items/${itemId}`, { method: "PATCH", body: { quantity } });
  } catch {
    redirect("/customer/cart?error=1");
  }
  revalidatePath("/customer/cart");
}

export async function removeCartItemAction(formData: FormData): Promise<void> {
  const itemId = String(formData.get("item_id") ?? "");
  try {
    await authedFetch(`/api/v1/cart/items/${itemId}`, { method: "DELETE" });
  } catch {
    redirect("/customer/cart?error=1");
  }
  revalidatePath("/customer/cart");
}

export async function checkoutAction(formData: FormData): Promise<void> {
  const idempotencyKey = String(formData.get("idempotency_key") ?? "");
  if (!/^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/i.test(idempotencyKey)) {
    redirect("/customer/checkout?error=1");
  }
  const shipping = {
    name: String(formData.get("name") ?? "").trim(),
    phone: String(formData.get("phone") ?? "").trim(),
    address: String(formData.get("address") ?? "").trim(),
    city: String(formData.get("city") ?? "").trim(),
    country: "EG",
    notes: String(formData.get("notes") ?? "").trim(),
  };
  let orderId = "";
  try {
    const order = await authedFetch<{ id: string }>("/api/v1/orders/checkout", {
      method: "POST",
      body: { shipping },
      headers: { "Idempotency-Key": idempotencyKey },
    });
    orderId = order.id;
  } catch {
    redirect(`/customer/checkout?error=1&key=${encodeURIComponent(idempotencyKey)}`);
  }
  redirect(`/customer/orders/${orderId}`);
}
