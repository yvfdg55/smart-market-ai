import Link from "next/link";

import { createStoreAction } from "@/app/seller-actions";
import { Badge, Button, Card, EmptyState, ErrorBanner, Field, PageTitle, Table } from "@/components/common/ui";
import { formatDate } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";
import type { Product, StoreSummary, Suborder } from "@/lib/types";

interface SearchParams {
  error?: string;
}

export default async function SellerOverviewPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  const session = await requireCapability("seller.store.read");

  if (query.error) {
    return <ErrorBanner>{t(locale, "common.error")}</ErrorBanner>;
  }

  if (!session.me.store_id) {
    return (
      <div className="mx-auto max-w-md">
        <PageTitle>{t(locale, "seller.createStore")}</PageTitle>
        <p className="mb-4 text-sm text-muted">{t(locale, "seller.storeRequired")}</p>
        <Card>
          <form action={createStoreAction} className="flex flex-col gap-3">
            <Field label={t(locale, "seller.storeName")} name="name" required minLength={2} />
            <Field label={t(locale, "seller.storeSlug")} name="slug" required pattern="[a-z0-9]+(?:-[a-z0-9]+)*" />
            <Field label={t(locale, "seller.storeDescription")} name="description" />
            <Button type="submit">{t(locale, "seller.createStore")}</Button>
          </form>
        </Card>
      </div>
    );
  }

  const [store, products, suborders] = await Promise.all([
    authedFetch<StoreSummary>("/api/v1/seller/store"),
    authedFetch<Product[]>("/api/v1/seller/products"),
    authedFetch<Suborder[]>("/api/v1/seller/suborders"),
  ]);

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "seller.overview")}</PageTitle>
      <Card>
        <div className="flex flex-wrap items-center gap-3">
          <strong>{store.name}</strong>
          <span className="text-sm text-muted">/{store.slug}</span>
          <Badge tone="success">{t(locale, `status.${store.status}`)}</Badge>
        </div>
        <p className="mt-2 text-sm text-muted">
          {t(locale, "seller.products")}: {products.length} — {t(locale, "seller.orders")}: {suborders.length}
        </p>
      </Card>

      <Card>
        <h2 className="mb-2 font-semibold">{t(locale, "seller.orders")}</h2>
        {suborders.length === 0 ? (
          <EmptyState>{t(locale, "seller.none")}</EmptyState>
        ) : (
          <Table head={[t(locale, "common.date"), t(locale, "common.status"), t(locale, "common.total")]}>
            {suborders.slice(0, 5).map((suborder) => (
              <tr key={suborder.id} className="border-b border-line">
                <td className="px-2 py-2">{formatDate(suborder.shipped_at ?? new Date().toISOString(), locale)}</td>
                <td className="px-2 py-2">
                  <Badge tone="brand">{t(locale, `status.${suborder.status}`)}</Badge>
                </td>
                <td className="px-2 py-2">{suborder.total_cents}</td>
              </tr>
            ))}
          </Table>
        )}
        <Link href="/seller/orders" className="mt-3 inline-block text-sm text-brand underline">
          {t(locale, "seller.orders")}
        </Link>
      </Card>
    </div>
  );
}
