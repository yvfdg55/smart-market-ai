"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { authedFetch } from "@/lib/session";

export async function createStoreAction(formData: FormData): Promise<void> {
  const body = {
    name: String(formData.get("name") ?? "").trim(),
    slug: String(formData.get("slug") ?? "").trim().toLowerCase(),
    description: String(formData.get("description") ?? "").trim(),
  };
  try {
    await authedFetch("/api/v1/seller/store", { method: "POST", body });
  } catch {
    redirect("/seller?error=1");
  }
  revalidatePath("/seller");
}

export async function createProductAction(formData: FormData): Promise<void> {
  const body = {
    slug: String(formData.get("slug") ?? "").trim().toLowerCase(),
    name_ar: String(formData.get("name_ar") ?? "").trim(),
    name_en: String(formData.get("name_en") ?? "").trim(),
    price_cents: Number(formData.get("price_cents") ?? 0),
    stock_quantity: Number(formData.get("stock_quantity") ?? 0),
    status: String(formData.get("status") ?? "draft"),
  };
  try {
    await authedFetch("/api/v1/seller/products", { method: "POST", body });
  } catch {
    redirect("/seller/products?error=1");
  }
  revalidatePath("/seller/products");
}

export async function setProductStatusAction(formData: FormData): Promise<void> {
  const productId = String(formData.get("product_id") ?? "");
  const status = String(formData.get("status") ?? "draft");
  try {
    await authedFetch(`/api/v1/seller/products/${productId}`, { method: "PATCH", body: { status } });
  } catch {
    redirect("/seller/products?error=1");
  }
  revalidatePath("/seller/products");
}

export async function shipSuborderAction(formData: FormData): Promise<void> {
  const suborderId = String(formData.get("suborder_id") ?? "");
  const trackingCode = String(formData.get("tracking_code") ?? "").trim();
  try {
    await authedFetch(`/api/v1/seller/suborders/${suborderId}/ship`, {
      method: "PATCH",
      body: { tracking_code: trackingCode },
    });
  } catch {
    redirect("/seller/orders?error=1");
  }
  revalidatePath("/seller/orders");
}

export async function decideReturnAction(formData: FormData): Promise<void> {
  const returnId = String(formData.get("return_id") ?? "");
  const decision = String(formData.get("decision") ?? "reject");
  try {
    await authedFetch(`/api/v1/seller/returns/${returnId}`, { method: "PATCH", body: { decision } });
  } catch {
    redirect("/seller/orders?error=1");
  }
  revalidatePath("/seller/orders");
}


export async function updateStoreAction(formData: FormData): Promise<void> {
  const body = {
    name: String(formData.get("name") ?? "").trim(),
    description: String(formData.get("description") ?? "").trim(),
  };
  try {
    await authedFetch("/api/v1/seller/store", { method: "PATCH", body });
  } catch {
    redirect("/seller/store?error=1");
  }
  revalidatePath("/seller/store");
  redirect("/seller/store?saved=1");
}

export async function answerQuestionAction(formData: FormData): Promise<void> {
  const questionId = String(formData.get("question_id") ?? "");
  const body = String(formData.get("body") ?? "").trim();
  try {
    await authedFetch(`/api/v1/seller/questions/${questionId}/answer`, {
      method: "POST",
      body: { body },
    });
  } catch {
    redirect("/seller/questions?error=1");
  }
  revalidatePath("/seller/questions");
}


export async function updateStockAction(formData: FormData): Promise<void> {
  const productId = String(formData.get("product_id") ?? "");
  const stock = Number(formData.get("stock_quantity") ?? NaN);
  if (!Number.isInteger(stock) || stock < 0) {
    redirect("/seller/inventory?error=1");
  }
  try {
    await authedFetch(`/api/v1/seller/products/${productId}`, {
      method: "PATCH",
      body: { stock_quantity: stock },
    });
  } catch {
    redirect("/seller/inventory?error=1");
  }
  revalidatePath("/seller/inventory");
  redirect("/seller/inventory?saved=1");
}

export async function markSellerNotificationReadAction(formData: FormData): Promise<void> {
  const notificationId = String(formData.get("notification_id") ?? "");
  try {
    await authedFetch(`/api/v1/notifications/${notificationId}/read`, { method: "POST" });
  } catch {
    redirect("/seller/notifications?error=1");
  }
  revalidatePath("/seller/notifications");
}
