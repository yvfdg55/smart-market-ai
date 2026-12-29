"use server";

import { cookies } from "next/headers";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { API_BASE } from "@/lib/api";
import { SESSION_COOKIE, authedFetch, getSession } from "@/lib/session";

export async function addWishlistAction(formData: FormData): Promise<void> {
  const productId = String(formData.get("product_id") ?? "");
  try {
    await authedFetch(`/api/v1/wishlist/${productId}`, { method: "POST" });
  } catch {
    redirect(`/customer/products/${productId}?error=1`);
  }
  revalidatePath(`/customer/products/${productId}`);
  redirect(`/customer/products/${productId}?wishlisted=1`);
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


export async function updateProfileAction(formData: FormData): Promise<void> {
  const fullName = String(formData.get("full_name") ?? "").trim();
  const phone = String(formData.get("phone") ?? "").trim();
  try {
    await authedFetch("/api/v1/auth/me", {
      method: "PATCH",
      body: { full_name: fullName, phone: phone || null },
    });
  } catch {
    redirect("/customer/profile?error=1");
  }
  revalidatePath("/customer/profile");
  redirect("/customer/profile?saved=1");
}

export async function askQuestionAction(formData: FormData): Promise<void> {
  const productId = String(formData.get("product_id") ?? "");
  const body = String(formData.get("body") ?? "").trim();
  try {
    await authedFetch(`/api/v1/catalog/products/${productId}/questions`, {
      method: "POST",
      body: { body },
    });
  } catch (error) {
    const code = (error as { code?: string } | null)?.code ?? "";
    redirect(`/customer/products/${productId}?error=${code || "1"}`);
  }
  revalidatePath(`/customer/products/${productId}`);
  redirect(`/customer/products/${productId}?asked=1`);
}

export async function changePasswordAction(formData: FormData): Promise<void> {
  const session = await getSession();
  if (!session) redirect("/login");
  const currentPassword = String(formData.get("current_password") ?? "");
  const newPassword = String(formData.get("new_password") ?? "");
  if (newPassword.length < 12) {
    redirect("/customer/settings?error=weak_password");
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE}/api/v1/auth/password`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Cookie: session.cookie,
        "X-CSRF-Token": session.me.csrf_token,
      },
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      cache: "no-store",
    });
  } catch {
    redirect("/customer/settings?error=network_error");
  }

  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    redirect(`/customer/settings?error=${payload?.error?.code ?? "invalid_password"}`);
  }

  // The API revokes every old session and returns a fresh one: forward its cookie.
  const store = await cookies();
  for (const raw of response.headers.getSetCookie?.() ?? []) {
    const pair = raw.split(";")[0];
    const index = pair.indexOf("=");
    if (index < 0) continue;
    const name = pair.slice(0, index).trim();
    const value = pair.slice(index + 1);
    if (name === SESSION_COOKIE && value) {
      store.set({
        name,
        value,
        httpOnly: true,
        sameSite: "lax",
        secure: process.env.NODE_ENV === "production",
        path: "/",
        maxAge: 12 * 3600,
      });
    }
  }
  revalidatePath("/customer/settings");
  redirect("/customer/settings?changed=1");
}

export async function revokeSessionAction(formData: FormData): Promise<void> {
  const sessionId = String(formData.get("session_id") ?? "");
  try {
    await authedFetch(`/api/v1/auth/sessions/${sessionId}`, { method: "DELETE" });
  } catch {
    redirect("/customer/settings?error=1");
  }
  revalidatePath("/customer/settings");
}
