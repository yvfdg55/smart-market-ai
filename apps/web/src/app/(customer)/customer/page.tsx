import Link from "next/link";

import { ProductCard } from "@/components/customer/ProductCard";
import { EmptyState, PageTitle } from "@/components/common/ui";
import { apiFetch } from "@/lib/api";
import { recommendationReasonKey } from "@/lib/ai";
import { formatMoney } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, getSession } from "@/lib/session";
import type { Category, ProductPage, RecommendationsResponse } from "@/lib/types";

export default async function CustomerHomePage() {
  const locale = await getLocale();
  const session = await getSession();
  const [categories, products] = await Promise.all([
    apiFetch<Category[]>("/api/v1/catalog/categories"),
    apiFetch<ProductPage>("/api/v1/catalog/products?limit=8"),
  ]);

  let recommendations: RecommendationsResponse | null = null;
  if (session && session.me.capabilities.includes("ai.recommend")) {
    try {
      recommendations = await authedFetch<RecommendationsResponse>(
        "/api/v1/ai/recommendations?limit=8&strategy=hybrid",
      );
    } catch {
      recommendations = null;
    }
  }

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

      {recommendations && recommendations.items.length > 0 ? (
        <section aria-labelledby="recommendations-title">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <h2 id="recommendations-title" className="text-lg font-semibold">
              {t(locale, "customer.recommendedForYou")}
            </h2>
            <span className="text-xs text-muted">{t(locale, "ai.recommendationHint")}</span>
          </div>
          <ul className="flex snap-x gap-3 overflow-x-auto pb-2">
            {recommendations.items.map((item) => (
              <li key={item.id} className="min-w-56 snap-start">
                <Link
                  href={`/customer/products/${item.id}`}
                  className="flex h-full flex-col gap-1 rounded-xl border border-line bg-surface p-4 hover:border-brand"
                >
                  <span className="font-medium">{locale === "ar" ? item.name_ar : item.name_en}</span>
                  <span className="text-sm text-muted">
                    {formatMoney(item.price_cents, item.currency, locale)}
                  </span>
                  <span className="mt-auto text-xs text-brand">
                    {t(locale, recommendationReasonKey(item.reason))}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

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
