"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { authedFetch } from "@/lib/session";

export async function addWishlistAction(formData: FormData): Promise<void> {
  const productId = String(formData.get("product_id") ?? "");
  try {
    await authedFetch(`/api/v1/wishlist/${productId}`, { method: "POST" });
  } catch {
    redirect(`/customer/products/${productId}?error=1`);
  }
  revalidatePath(`/customer/products/${productId}`);
}

export async function removeWishlistAction(formData: FormData): Promise<void> {
  const productId = String(formData.get("product_id") ?? "");
  try {
    await authedFetch(`/api/v1/wishlist/${productId}`, { method: "DELETE" });
  } catch {
    redirect("/customer/wishlist?error=1");
  }
  revalidatePath("/customer/wishlist");
}

export async function createReviewAction(formData: FormData): Promise<void> {
  const productId = String(formData.get("product_id") ?? "");
  const rating = Number(formData.get("rating") ?? 5);
  const comment = String(formData.get("comment") ?? "").trim();
  try {
    await authedFetch(`/api/v1/catalog/products/${productId}/reviews`, {
      method: "POST",
      body: { rating, comment },
    });
  } catch {
    redirect(`/customer/products/${productId}?error=1`);
  }
  revalidatePath(`/customer/products/${productId}`);
}

export async function createAddressAction(formData: FormData): Promise<void> {
  const body = {
    label: String(formData.get("label") ?? "home").trim() || "home",
    name: String(formData.get("name") ?? "").trim(),
    phone: String(formData.get("phone") ?? "").trim(),
    line1: String(formData.get("line1") ?? "").trim(),
    city: String(formData.get("city") ?? "").trim(),
    country: "EG",
    is_default: String(formData.get("is_default") ?? "") === "1",
  };
  try {
    await authedFetch("/api/v1/addresses", { method: "POST", body });
  } catch {
    redirect("/customer/addresses?error=1");
  }
  revalidatePath("/customer/addresses");
}

export async function deleteAddressAction(formData: FormData): Promise<void> {
  const addressId = String(formData.get("address_id") ?? "");
  try {
    await authedFetch(`/api/v1/addresses/${addressId}`, { method: "DELETE" });
  } catch {
    redirect("/customer/addresses?error=1");
  }
  revalidatePath("/customer/addresses");
}
