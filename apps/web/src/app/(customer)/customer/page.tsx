import Link from "next/link";

import { ProductCard } from "@/components/customer/ProductCard";
import { EmptyState, PageTitle } from "@/components/common/ui";
import { apiFetch } from "@/lib/api";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import type { Category, ProductPage } from "@/lib/types";

export default async function CustomerHomePage() {
  const locale = await getLocale();
  const [categories, products] = await Promise.all([
    apiFetch<Category[]>("/api/v1/catalog/categories"),
    apiFetch<ProductPage>("/api/v1/catalog/products?limit=8"),
  ]);

  return (
    <div className="flex flex-col gap-8">
      <section className="rounded-2xl bg-brand/10 p-6">
        <PageTitle>{t(locale, "app.name")}</PageTitle>
        <p className="text-muted">{t(locale, "customer.homeSubtitle")}</p>
        <Link href="/customer/products" className="mt-4 inline-block rounded-lg bg-brand px-4 py-2 text-sm text-white">
          {t(locale, "customer.browseAll")}
        </Link>
      </section>

      <section>
        <h2 className="mb-3 text-lg font-semibold">{t(locale, "customer.categories")}</h2>
        {categories.length === 0 ? (
          <EmptyState>{t(locale, "common.empty")}</EmptyState>
        ) : (
          <ul className="flex flex-wrap gap-2">
            {categories.map((category) => (
              <li key={category.id}>
                <Link
                  href={`/customer/products?category_id=${category.id}`}
                  className="inline-block rounded-full border border-line px-3 py-1 text-sm hover:bg-surface"
                >
                  {locale === "ar" ? category.name_ar : category.name_en}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <h2 className="mb-3 text-lg font-semibold">{t(locale, "customer.newArrivals")}</h2>
        {products.items.length === 0 ? (
          <EmptyState>{t(locale, "catalog.noResults")}</EmptyState>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {products.items.map((product) => (
              <ProductCard key={product.id} product={product} locale={locale} />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
