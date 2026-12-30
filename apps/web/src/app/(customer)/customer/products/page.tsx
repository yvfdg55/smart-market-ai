import Link from "next/link";

import { ProductCard } from "@/components/customer/ProductCard";
import { VisualSearchForm } from "@/components/customer/VisualSearchForm";
import { Card, EmptyState, PageTitle } from "@/components/common/ui";
import { apiFetch } from "@/lib/api";
import { SEARCH_MODES, SEARCH_SORTS, buildSearchQuery, isSearchMode, isSearchSort } from "@/lib/ai";
import { t, type Locale } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import type { Category, ProductPage, SearchResponse } from "@/lib/types";

interface SearchParams {
  q?: string;
  category_id?: string;
  mode?: string;
  sort?: string;
}

export default async function ProductsPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const params = await searchParams;
  const query = (params.q ?? "").trim();
  const mode = isSearchMode(params.mode) ? params.mode : "hybrid";
  const sort = isSearchSort(params.sort) ? params.sort : "relevance";

  const categoriesPromise = apiFetch<Category[]>("/api/v1/catalog/categories");

  if (query) {
    const searchQuery = buildSearchQuery({
      q: query,
      mode,
      sort,
      category_id: params.category_id,
      limit: 24,
    });
    const [categories, results] = await Promise.all([
      categoriesPromise,
      apiFetch<SearchResponse>(`/api/v1/search/products?${searchQuery}`),
    ]);
    return (
      <div className="flex flex-col gap-4">
        <PageTitle>{t(locale, "catalog.title")}</PageTitle>
        <SearchForm categories={categories} query={query} categoryId={params.category_id} mode={mode} sort={sort} locale={locale} />
        <p className="text-xs text-muted">
          {t(locale, "ai.searchSummary", { count: results.items.length, mode: t(locale, `ai.mode.${mode}`) })}
        </p>
        {results.items.length === 0 ? (
          <EmptyState>{t(locale, "catalog.noResults")}</EmptyState>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {results.items.map((product) => (
              <ProductCard key={product.id} product={product} locale={locale} />
            ))}
          </div>
        )}
        <VisualSearchCard locale={locale} />
      </div>
    );
  }

  const catalogQuery = new URLSearchParams({ limit: "24" });
  if (params.category_id) catalogQuery.set("category_id", params.category_id);
  const [categories, page] = await Promise.all([
    categoriesPromise,
    apiFetch<ProductPage>(`/api/v1/catalog/products?${catalogQuery.toString()}`),
  ]);

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "catalog.title")}</PageTitle>
      <SearchForm categories={categories} query="" categoryId={params.category_id} mode={mode} sort={sort} locale={locale} />

      {page.items.length === 0 ? (
        <EmptyState>{t(locale, "catalog.noResults")}</EmptyState>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {page.items.map((product) => (
            <ProductCard key={product.id} product={product} locale={locale} />
          ))}
        </div>
      )}

      <VisualSearchCard locale={locale} />

      <p className="text-xs text-muted">
        <Link href="/customer" className="underline">
          {t(locale, "nav.home")}
        </Link>
      </p>
    </div>
  );
}

function VisualSearchCard({ locale }: { locale: Locale }) {
  return (
    <Card>
      <h2 className="mb-1 font-semibold">{t(locale, "ai.visualTitle")}</h2>
      <p className="mb-3 text-sm text-muted">{t(locale, "ai.visualHint")}</p>
      <VisualSearchForm locale={locale} />
    </Card>
  );
}

function SearchForm({
  categories,
  query,
  categoryId,
  mode,
  sort,
  locale,
}: {
  categories: Category[];
  query: string;
  categoryId?: string;
  mode: string;
  sort: string;
  locale: Locale;
}) {
  return (
    <form method="get" className="flex flex-wrap items-end gap-2">
      <div className="flex flex-col gap-1">
        <label htmlFor="q" className="text-sm font-medium">
          {t(locale, "common.search")}
        </label>
        <input
          id="q"
          name="q"
          defaultValue={query}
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
          defaultValue={categoryId ?? ""}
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
      <div className="flex flex-col gap-1">
        <label htmlFor="mode" className="text-sm font-medium">
          {t(locale, "ai.searchMode")}
        </label>
        <select
          id="mode"
          name="mode"
          defaultValue={mode}
          className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
        >
          {SEARCH_MODES.map((value) => (
            <option key={value} value={value}>
              {t(locale, `ai.mode.${value}`)}
            </option>
          ))}
        </select>
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor="sort" className="text-sm font-medium">
          {t(locale, "ai.searchSort")}
        </label>
        <select
          id="sort"
          name="sort"
          defaultValue={sort}
          className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
        >
          {SEARCH_SORTS.map((value) => (
            <option key={value} value={value}>
              {t(locale, `ai.sort.${value}`)}
            </option>
          ))}
        </select>
      </div>
      <button type="submit" className="rounded-lg bg-brand px-4 py-2 text-sm text-white">
        {t(locale, "common.search")}
      </button>
    </form>
  );
}
