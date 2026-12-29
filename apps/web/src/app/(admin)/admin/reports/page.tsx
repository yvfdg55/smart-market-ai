import Link from "next/link";

import { Card, ErrorBanner, PageTitle, Table } from "@/components/common/ui";
import { adminFetch } from "@/lib/admin-guard";
import { formatMoney, formatNumber } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { requireCapability } from "@/lib/session";
import type { AdminReport } from "@/lib/types";

interface SearchParams {
  days?: string;
}

const PERIODS = [7, 30, 90];

export default async function AdminReportsPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  await requireCapability("admin.analytics.read");
  const days = PERIODS.includes(Number(query.days)) ? Number(query.days) : 30;
  const report = await adminFetch<AdminReport>(`/api/v1/admin/reports?days=${days}`);
  if (!report) {
    return <ErrorBanner>{t(locale, "admin.mfaRequired")}</ErrorBanner>;
  }

  const maxGross = Math.max(1, ...report.series.map((point) => point.gross_cents));
  const rows = [...report.series].reverse();

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <PageTitle>{t(locale, "admin.reports")}</PageTitle>
        <nav className="ms-auto flex gap-2 text-sm">
          {PERIODS.map((period) => (
            <Link
              key={period}
              href={`/admin/reports?days=${period}`}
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
          <div className="mt-1 text-xl font-bold">{formatNumber(report.orders_count, locale)}</div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "seller.grossSales")}</div>
          <div className="mt-1 text-xl font-bold">
            {formatMoney(report.gross_sales_cents, report.currency, locale)}
          </div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "admin.platformRevenue")}</div>
          <div className="mt-1 text-xl font-bold text-brand">
            {formatMoney(report.platform_revenue_cents, report.currency, locale)}
          </div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "seller.refunds")}</div>
          <div className="mt-1 text-xl font-bold">
            {formatMoney(report.refunds_cents, report.currency, locale)}
          </div>
        </Card>
      </div>

      <div className="grid gap-3 sm:grid-cols-3">
        <Card>
          <div className="text-xs text-muted">{t(locale, "admin.users")}</div>
          <div className="mt-1 text-lg font-bold">{formatNumber(report.users_count, locale)}</div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "admin.stores")}</div>
          <div className="mt-1 text-lg font-bold">{formatNumber(report.stores_count, locale)}</div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "admin.publishedProducts")}</div>
          <div className="mt-1 text-lg font-bold">{formatNumber(report.products_count, locale)}</div>
        </Card>
      </div>

      <Card>
        <h2 className="mb-2 font-semibold">{t(locale, "seller.dailySales")}</h2>
        <Table
          head={[
            t(locale, "common.date"),
            t(locale, "seller.ordersCount"),
            t(locale, "seller.grossSales"),
            t(locale, "admin.commission"),
          ]}
        >
          {rows.map((point) => (
            <tr key={point.date} className="border-b border-line">
              <td className="px-2 py-2 whitespace-nowrap">{point.date}</td>
              <td className="px-2 py-2">{formatNumber(point.orders, locale)}</td>
              <td className="px-2 py-2">
                <div className="flex items-center gap-2">
                  <span className="whitespace-nowrap">
                    {formatMoney(point.gross_cents, report.currency, locale)}
                  </span>
                  <span
                    aria-hidden="true"
                    className="inline-block h-2 rounded-full bg-brand/60"
                    style={{ width: `${Math.round((point.gross_cents / maxGross) * 120)}px` }}
                  />
                </div>
              </td>
              <td className="px-2 py-2">
                {formatMoney(point.commission_cents, report.currency, locale)}
              </td>
            </tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}
