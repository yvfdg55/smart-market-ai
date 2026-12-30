"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { authedFetch } from "@/lib/session";

export async function createCategoryAction(formData: FormData): Promise<void> {
  const body = {
    slug: String(formData.get("slug") ?? "").trim().toLowerCase(),
    name_ar: String(formData.get("name_ar") ?? "").trim(),
    name_en: String(formData.get("name_en") ?? "").trim(),
  };
  try {
    await authedFetch("/api/v1/admin/categories", { method: "POST", body });
  } catch {
    redirect("/admin/categories?error=1");
  }
  revalidatePath("/admin/categories");
}


export async function moderateProductAction(formData: FormData): Promise<void> {
  const productId = String(formData.get("product_id") ?? "");
  const status = String(formData.get("status") ?? "");
  try {
    await authedFetch(`/api/v1/admin/products/${productId}/status`, {
      method: "PATCH",
      body: { status },
    });
  } catch {
    redirect("/admin/products?error=1");
  }
  revalidatePath("/admin/products");
}

export async function updateSettingsAction(formData: FormData): Promise<void> {
  const percent = Number(formData.get("commission_percent") ?? NaN);
  if (!Number.isFinite(percent) || percent < 0 || percent > 50) {
    redirect("/admin/settings?error=1");
  }
  const bps = Math.round(percent * 100);
  try {
    await authedFetch("/api/v1/admin/settings", {
      method: "PATCH",
      body: { commission_rate_bps: bps },
    });
  } catch {
    redirect("/admin/settings?error=1");
  }
  revalidatePath("/admin/settings");
  redirect("/admin/settings?saved=1");
}

export async function verifyModelAction(formData: FormData): Promise<void> {
  const modelId = String(formData.get("model_id") ?? "").trim();
  if (!/^[a-z0-9-]+$/.test(modelId)) {
    redirect("/admin/models?error=invalid");
  }
  try {
    await authedFetch(`/api/v1/admin/models/${modelId}/verify`, { method: "POST" });
  } catch {
    redirect(`/admin/models?error=verify&model=${modelId}`);
  }
  revalidatePath("/admin/models");
  redirect(`/admin/models?verified=${modelId}`);
}
