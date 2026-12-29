import Link from "next/link";

import { ProductCard } from "@/components/customer/ProductCard";
import { EmptyState, PageTitle } from "@/components/common/ui";
import { apiFetch } from "@/lib/api";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import type { Category, ProductPage } from "@/lib/types";

interface SearchParams {
  q?: string;
  category_id?: string;
}

export default async function ProductsPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const params = await searchParams;
  const query = new URLSearchParams({ limit: "24" });
  if (params.q) query.set("q", params.q);
  if (params.category_id) query.set("category_id", params.category_id);

  const [categories, page] = await Promise.all([
    apiFetch<Category[]>("/api/v1/catalog/categories"),
    apiFetch<ProductPage>(`/api/v1/catalog/products?${query.toString()}`),
  ]);

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "catalog.title")}</PageTitle>

      <form method="get" className="flex flex-wrap items-end gap-2">
        <div className="flex flex-col gap-1">
          <label htmlFor="q" className="text-sm font-medium">
            {t(locale, "common.search")}
          </label>
          <input
            id="q"
            name="q"
            defaultValue={params.q ?? ""}
            placeholder={t(locale, "catalog.searchPlaceholder")}
            className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="category_id" className="text-sm font-medium">
            {t(locale, "catalog.category")}
          </label>
          <select
            id="category_id"
            name="category_id"
            defaultValue={params.category_id ?? ""}
            className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
          >
            <option value="">{t(locale, "common.allCategories")}</option>
            {categories.map((category) => (
              <option key={category.id} value={category.id}>
                {locale === "ar" ? category.name_ar : category.name_en}
              </option>
            ))}
          </select>
        </div>
        <button type="submit" className="rounded-lg bg-brand px-4 py-2 text-sm text-white">
          {t(locale, "common.search")}
        </button>
      </form>

      {page.items.length === 0 ? (
        <EmptyState>{t(locale, "catalog.noResults")}</EmptyState>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {page.items.map((product) => (
            <ProductCard key={product.id} product={product} locale={locale} />
          ))}
        </div>
      )}

      <p className="text-xs text-muted">
        <Link href="/customer" className="underline">
          {t(locale, "nav.home")}
        </Link>
      </p>
    </div>
  );
}
