import Link from "next/link";
import { redirect } from "next/navigation";

import { Badge, Card, EmptyState, PageTitle, Table } from "@/components/common/ui";
import { ApiError } from "@/lib/api";
import { inventoryReasonKey, pricingReasonKey, riskTone } from "@/lib/ai";
import { formatMoney, formatNumber } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";
import type { ForecastResponse, InventoryAlert, PricingSuggestion, SellerAnalytics } from "@/lib/types";

interface SearchParams {
  days?: string;
}

const PERIODS = [7, 14, 30];

function serverDate(value: string, locale: "ar" | "en"): string {
  const date = new Date(`${value}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(locale === "ar" ? "ar-EG" : "en-GB", {
    day: "numeric",
    month: "short",
    weekday: "short",
    timeZone: "UTC",
  }).format(date);
}

export default async function SellerInsightsPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  await requireCapability("seller.analytics.read");
  const days = PERIODS.includes(Number(query.days)) ? Number(query.days) : 14;

  let forecast: ForecastResponse;
  let alerts: InventoryAlert[];
  let suggestions: PricingSuggestion[];
  let currency = "EGP";
  try {
    const [forecastResult, alertResult, suggestionResult, analytics] = await Promise.all([
      authedFetch<ForecastResponse>(`/api/v1/seller/forecast?days=${days}`),
      authedFetch<InventoryAlert[]>("/api/v1/seller/inventory-alerts"),
      authedFetch<PricingSuggestion[]>("/api/v1/seller/pricing-suggestions"),
      authedFetch<SellerAnalytics>("/api/v1/seller/analytics?days=7"),
    ]);
    forecast = forecastResult;
    alerts = alertResult;
    suggestions = suggestionResult;
    currency = analytics.currency;
  } catch (error) {
    if (error instanceof ApiError && error.code === "store_required") redirect("/seller");
    throw error;
  }

  const maxDaily = Math.max(1, ...forecast.store_daily_forecast.map((point) => point.units));
  const actionable = suggestions.filter((item) => item.action !== "keep").slice(0, 20);
  const kept = suggestions.length - actionable.length;

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center gap-3">
        <PageTitle>{t(locale, "insights.title")}</PageTitle>
        <nav className="ms-auto flex gap-2 text-sm">
          {PERIODS.map((period) => (
            <Link
              key={period}
              href={`/seller/insights?days=${period}`}
              className={`rounded-lg border px-2 py-1 ${
                period === days ? "border-brand bg-brand/10 text-brand" : "border-line hover:bg-surface"
              }`}
            >
              {t(locale, "seller.lastDays", { count: period })}
            </Link>
          ))}
        </nav>
      </div>

      <p className="text-sm text-muted">{t(locale, "insights.readOnlyNote")}</p>

      <Card>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <h2 className="font-semibold">{t(locale, "insights.forecastTitle")}</h2>
          <Badge tone="brand">{forecast.method}</Badge>
          <span className="text-xs text-muted">
            {t(locale, "insights.baseline", { baseline: forecast.baseline })}
          </span>
        </div>
        {forecast.items.length === 0 ? (
          <EmptyState>{t(locale, "seller.none")}</EmptyState>
        ) : (
          <>
            <div className="mb-4 flex flex-wrap gap-1" aria-label={t(locale, "insights.storeForecast")}>
              {forecast.store_daily_forecast.map((point) => (
                <div key={point.date} className="flex w-10 flex-col items-center gap-1">
                  <div className="flex h-24 items-end">
                    <span
                      aria-hidden="true"
                      className="w-4 rounded-t bg-brand/60"
                      style={{ height: `${Math.max(4, Math.round((point.units / maxDaily) * 96))}px` }}
                    />
                  </div>
                  <span className="text-[10px] text-muted" title={point.date}>
                    {serverDate(point.date, locale)}
                  </span>
                </div>
              ))}
            </div>
            <Table
              head={[
                t(locale, "admin.productName"),
                t(locale, "insights.currentStock"),
                t(locale, "insights.avgDaily"),
                t(locale, "insights.daysOfCover"),
                t(locale, "insights.expectedLead"),
                t(locale, "insights.stockoutRisk"),
              ]}
            >
              {forecast.items.slice(0, 20).map((item) => (
                <tr key={item.product_id} className="border-b border-line">
                  <td className="px-2 py-2">{locale === "ar" ? item.name_ar : item.name_en}</td>
                  <td className="px-2 py-2">{formatNumber(item.current_stock, locale)}</td>
                  <td className="px-2 py-2">{formatNumber(item.avg_daily_units, locale)}</td>
                  <td className="px-2 py-2">{item.days_of_cover ?? "—"}</td>
                  <td className="px-2 py-2">{formatNumber(item.expected_units_lead_time, locale)}</td>
                  <td className="px-2 py-2">
                    <Badge tone={riskTone(item.stockout_risk)}>
                      {t(locale, `insights.risk.${item.stockout_risk}`)}
                    </Badge>
                  </td>
                </tr>
              ))}
            </Table>
          </>
        )}
      </Card>

      <Card>
        <h2 className="mb-3 font-semibold">{t(locale, "insights.inventoryTitle")}</h2>
        {alerts.length === 0 ? (
          <EmptyState>{t(locale, "insights.noAlerts")}</EmptyState>
        ) : (
          <Table
            head={[
              t(locale, "admin.productName"),
              t(locale, "insights.currentStock"),
              t(locale, "insights.units30"),
              t(locale, "insights.daysOfCover"),
              t(locale, "insights.alertReason"),
              t(locale, "insights.severity"),
              t(locale, "insights.suggestedReorder"),
            ]}
          >
            {alerts.slice(0, 30).map((alert) => (
              <tr key={alert.product_id} className="border-b border-line">
                <td className="px-2 py-2">{locale === "ar" ? alert.name_ar : alert.name_en}</td>
                <td className="px-2 py-2">{formatNumber(alert.stock_quantity, locale)}</td>
                <td className="px-2 py-2">{formatNumber(alert.units_last_30_days, locale)}</td>
                <td className="px-2 py-2">{alert.days_of_cover ?? "—"}</td>
                <td className="px-2 py-2">{t(locale, inventoryReasonKey(alert.reason))}</td>
                <td className="px-2 py-2">
                  <Badge tone={riskTone(alert.severity)}>{t(locale, `insights.risk.${alert.severity}`)}</Badge>
                </td>
                <td className="px-2 py-2 font-medium">{formatNumber(alert.suggested_reorder_units, locale)}</td>
              </tr>
            ))}
          </Table>
        )}
        <p className="mt-2 text-xs text-muted">{t(locale, "insights.inventoryHint")}</p>
      </Card>

      <Card>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <h2 className="font-semibold">{t(locale, "insights.pricingTitle")}</h2>
          <span className="text-xs text-muted">{t(locale, "insights.keptCount", { count: kept })}</span>
        </div>
        {actionable.length === 0 ? (
          <EmptyState>{t(locale, "insights.noPricingChanges")}</EmptyState>
        ) : (
          <Table
            head={[
              t(locale, "admin.productName"),
              t(locale, "insights.currentPrice"),
              t(locale, "insights.suggestedPrice"),
              t(locale, "insights.action"),
              t(locale, "insights.alertReason"),
            ]}
          >
            {actionable.map((item) => (
              <tr key={item.product_id} className="border-b border-line">
                <td className="px-2 py-2">{locale === "ar" ? item.name_ar : item.name_en}</td>
                <td className="px-2 py-2 whitespace-nowrap">
                  {formatMoney(item.current_price_cents, currency, locale)}
                </td>
                <td className="px-2 py-2 whitespace-nowrap font-medium">
                  {formatMoney(item.suggested_price_cents, currency, locale)}
                </td>
                <td className="px-2 py-2">
                  <Badge tone={item.action === "lower" ? "danger" : "success"}>
                    {t(locale, `insights.priceAction.${item.action}`)}
                  </Badge>
                </td>
                <td className="px-2 py-2">{t(locale, pricingReasonKey(item.reason))}</td>
              </tr>
            ))}
          </Table>
        )}
        <p className="mt-2 text-xs text-muted">{t(locale, "insights.pricingHint")}</p>
      </Card>
    </div>
  );
}
