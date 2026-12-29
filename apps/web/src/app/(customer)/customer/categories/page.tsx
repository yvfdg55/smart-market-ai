import Link from "next/link";

import { Card, EmptyState, PageTitle } from "@/components/common/ui";
import { apiFetch } from "@/lib/api";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import type { Category } from "@/lib/types";

export default async function CategoriesPage() {
  const locale = await getLocale();
  const categories = await apiFetch<Category[]>("/api/v1/catalog/categories");
  const active = categories.filter((category) => category.is_active);

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "customer.categories")}</PageTitle>
      {active.length === 0 ? (
        <EmptyState>{t(locale, "common.empty")}</EmptyState>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {active.map((category) => (
            <Link key={category.id} href={`/customer/products?category_id=${category.id}`}>
              <Card className="h-full transition hover:border-brand">
                <div className="font-semibold">{locale === "ar" ? category.name_ar : category.name_en}</div>
                <div className="mt-1 text-xs text-muted">{category.slug}</div>
              </Card>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
