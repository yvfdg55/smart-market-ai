"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { authedFetch } from "@/lib/session";

export async function payOrderAction(formData: FormData): Promise<void> {
  const orderId = String(formData.get("order_id") ?? "");
  const idempotencyKey = String(formData.get("idempotency_key") ?? "");
  try {
    await authedFetch(`/api/v1/orders/${orderId}/pay`, {
      method: "POST",
      headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
    });
  } catch {
    redirect(`/customer/orders/${orderId}?error=1`);
  }
  revalidatePath(`/customer/orders/${orderId}`);
  revalidatePath("/customer/orders");
}

export async function cancelOrderAction(formData: FormData): Promise<void> {
  const orderId = String(formData.get("order_id") ?? "");
  try {
    await authedFetch(`/api/v1/orders/${orderId}/cancel`, { method: "POST" });
  } catch {
    redirect(`/customer/orders/${orderId}?error=1`);
  }
  revalidatePath(`/customer/orders/${orderId}`);
  revalidatePath("/customer/orders");
}

export async function confirmDeliveryAction(formData: FormData): Promise<void> {
  const suborderId = String(formData.get("suborder_id") ?? "");
  const orderId = String(formData.get("order_id") ?? "");
  try {
    await authedFetch(`/api/v1/orders/suborders/${suborderId}/confirm-delivery`, { method: "POST" });
  } catch {
    redirect(`/customer/orders/${orderId}?error=1`);
  }
  revalidatePath(`/customer/orders/${orderId}`);
}

export async function requestReturnAction(formData: FormData): Promise<void> {
  const itemId = String(formData.get("item_id") ?? "");
  const orderId = String(formData.get("order_id") ?? "");
  const reason = String(formData.get("reason") ?? "").trim();
  const quantityRaw = String(formData.get("quantity") ?? "").trim();
  const quantity = quantityRaw ? Number.parseInt(quantityRaw, 10) : undefined;
  try {
    await authedFetch(`/api/v1/orders/items/${itemId}/returns`, {
      method: "POST",
      body: { reason, ...(quantity !== undefined && Number.isFinite(quantity) ? { quantity } : {}) },
    });
  } catch {
    redirect(`/customer/orders/${orderId}?error=1`);
  }
  revalidatePath(`/customer/orders/${orderId}`);
}

export async function markNotificationReadAction(formData: FormData): Promise<void> {
  const notificationId = String(formData.get("notification_id") ?? "");
  try {
    await authedFetch(`/api/v1/notifications/${notificationId}/read`, { method: "POST" });
  } catch {
    redirect("/customer/notifications?error=1");
  }
  revalidatePath("/customer/notifications");
}
