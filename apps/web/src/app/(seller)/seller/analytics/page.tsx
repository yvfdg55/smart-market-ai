import Link from "next/link";
import { redirect } from "next/navigation";

import { Card, EmptyState, PageTitle, Table } from "@/components/common/ui";
import { ApiError } from "@/lib/api";
import { formatMoney, formatNumber } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";
import type { SellerAnalytics } from "@/lib/types";

interface SearchParams {
  days?: string;
}

const PERIODS = [7, 30, 90];

export default async function SellerAnalyticsPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  await requireCapability("seller.store.read");
  const days = PERIODS.includes(Number(query.days)) ? Number(query.days) : 30;

  let analytics: SellerAnalytics;
  try {
    analytics = await authedFetch<SellerAnalytics>(`/api/v1/seller/analytics?days=${days}`);
  } catch (error) {
    if (error instanceof ApiError && error.code === "store_required") redirect("/seller");
    throw error;
  }

  const maxGross = Math.max(1, ...analytics.series.map((point) => point.gross_cents));
  const rows = [...analytics.series].reverse();

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <PageTitle>{t(locale, "seller.analytics")}</PageTitle>
        <nav className="ms-auto flex gap-2 text-sm">
          {PERIODS.map((period) => (
            <Link
              key={period}
              href={`/seller/analytics?days=${period}`}
              className={`rounded-lg border px-2 py-1 ${
                period === days ? "border-brand bg-brand/10 text-brand" : "border-line hover:bg-surface"
              }`}
            >
              {t(locale, "seller.lastDays", { count: period })}
            </Link>
          ))}
        </nav>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <div className="text-xs text-muted">{t(locale, "seller.ordersCount")}</div>
          <div className="mt-1 text-xl font-bold">{formatNumber(analytics.orders_count, locale)}</div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "seller.grossSales")}</div>
          <div className="mt-1 text-xl font-bold">
            {formatMoney(analytics.gross_sales_cents, analytics.currency, locale)}
          </div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "seller.commissionPaid")}</div>
          <div className="mt-1 text-xl font-bold">
            {formatMoney(analytics.commission_cents, analytics.currency, locale)}
          </div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "seller.netRevenue")}</div>
          <div className="mt-1 text-xl font-bold text-brand">
            {formatMoney(analytics.net_revenue_cents, analytics.currency, locale)}
          </div>
        </Card>
      </div>
      {analytics.refunds_cents > 0 ? (
        <p className="text-sm text-muted">
          {t(locale, "seller.refunds")}: {formatMoney(analytics.refunds_cents, analytics.currency, locale)}
        </p>
      ) : null}

      <Card>
        <h2 className="mb-2 font-semibold">{t(locale, "seller.topProducts")}</h2>
        {analytics.top_products.length === 0 ? (
          <EmptyState>{t(locale, "seller.none")}</EmptyState>
        ) : (
          <Table
            head={[
              t(locale, "catalog.products"),
              t(locale, "seller.quantity"),
              t(locale, "seller.revenue"),
            ]}
          >
            {analytics.top_products.map((item, index) => (
              <tr key={`${item.product_id ?? item.name_en}-${index}`} className="border-b border-line">
                <td className="px-2 py-2">{locale === "ar" ? item.name_ar : item.name_en}</td>
                <td className="px-2 py-2">{formatNumber(item.quantity, locale)}</td>
                <td className="px-2 py-2">{formatMoney(item.revenue_cents, analytics.currency, locale)}</td>
              </tr>
            ))}
          </Table>
        )}
      </Card>

      <Card>
        <h2 className="mb-2 font-semibold">{t(locale, "seller.dailySales")}</h2>
        <Table
          head={[
            t(locale, "common.date"),
            t(locale, "seller.ordersCount"),
            t(locale, "seller.grossSales"),
          ]}
        >
          {rows.map((point) => (
            <tr key={point.date} className="border-b border-line">
              <td className="px-2 py-2 whitespace-nowrap">{point.date}</td>
              <td className="px-2 py-2">{formatNumber(point.orders, locale)}</td>
              <td className="px-2 py-2">
                <div className="flex items-center gap-2">
                  <span className="whitespace-nowrap">
                    {formatMoney(point.gross_cents, analytics.currency, locale)}
                  </span>
                  <span
                    aria-hidden="true"
                    className="inline-block h-2 rounded-full bg-brand/60"
                    style={{ width: `${Math.round((point.gross_cents / maxGross) * 120)}px` }}
                  />
                </div>
              </td>
            </tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}
