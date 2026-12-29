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
