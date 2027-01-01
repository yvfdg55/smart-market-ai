import Link from "next/link";

import { decideReturnAction, shipSuborderAction } from "@/app/seller-actions";
import { Badge, Button, Card, EmptyState, ErrorBanner, PageTitle, Table } from "@/components/common/ui";
import { formatDate, formatMoney } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";
import type { ReturnItem, Suborder } from "@/lib/types";

interface SearchParams {
  error?: string;
}

export default async function SellerOrdersPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  const session = await requireCapability("seller.order.read");

  if (!session.me.store_id) {
    return <EmptyState>{t(locale, "seller.storeRequired")}</EmptyState>;
  }

  const [suborders, returns] = await Promise.all([
    authedFetch<Suborder[]>("/api/v1/seller/suborders"),
    authedFetch<ReturnItem[]>("/api/v1/seller/returns"),
  ]);

  return (
    <div className="flex flex-col gap-6">
      <PageTitle>{t(locale, "seller.orders")}</PageTitle>
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      {suborders.length === 0 ? (
        <EmptyState>{t(locale, "seller.none")}</EmptyState>
      ) : (
        <div className="flex flex-col gap-3">
          {suborders.map((suborder) => (
            <Card key={suborder.id}>
              <div className="flex flex-wrap items-center gap-3 text-sm">
                <Badge tone="brand">{t(locale, `status.${suborder.status}`)}</Badge>
                <Link href={`/seller/orders/${suborder.id}`} className="text-brand underline">
                  {suborder.id.slice(0, 8)}
                </Link>
                <span>
                  {t(locale, "common.total")}: {formatMoney(suborder.total_cents, "EGP", locale)}
                </span>
                <span>
                  {t(locale, "orders.commission")}: {formatMoney(suborder.commission_cents, "EGP", locale)}
                </span>
                <span>
                  {t(locale, "orders.sellerNet")}: {formatMoney(suborder.seller_net_cents, "EGP", locale)}
                </span>
              </div>
              <ul className="mt-2 text-sm text-muted">
                {suborder.items.map((item) => (
                  <li key={item.id}>
                    {locale === "ar" ? item.name_ar : item.name_en} × {item.quantity}
                  </li>
                ))}
              </ul>
              {suborder.status === "paid" ? (
                <form action={shipSuborderAction} className="mt-3 flex flex-wrap items-end gap-2">
                  <input type="hidden" name="suborder_id" value={suborder.id} />
                  <div className="flex flex-col gap-1">
                    <label htmlFor={`track-${suborder.id}`} className="text-xs">
                      {t(locale, "orders.tracking")}
                    </label>
                    <input
                      id={`track-${suborder.id}`}
                      name="tracking_code"
                      className="rounded-lg border border-line bg-canvas px-2 py-1 text-sm"
                    />
                  </div>
                  <Button type="submit">{t(locale, "seller.ship")}</Button>
                </form>
              ) : null}
            </Card>
          ))}
        </div>
      )}

      <Card>
        <h2 className="mb-3 font-semibold">{t(locale, "orders.requestReturn")}</h2>
        {returns.length === 0 ? (
          <EmptyState>{t(locale, "seller.none")}</EmptyState>
        ) : (
          <Table
            head={[
              t(locale, "common.date"),
              t(locale, "orders.returnReason"),
              t(locale, "common.quantity"),
              t(locale, "common.total"),
              t(locale, "common.status"),
              t(locale, "common.actions"),
            ]}
          >
            {returns.map((item) => (
              <tr key={item.id} className="border-b border-line">
                <td className="px-2 py-2">{formatDate(item.created_at, locale)}</td>
                <td className="px-2 py-2">{item.reason}</td>
                <td className="px-2 py-2">{item.quantity}</td>
                <td className="px-2 py-2 whitespace-nowrap">
                  {formatMoney(item.refund_amount_cents, "EGP", locale)}
                </td>
                <td className="px-2 py-2">
                  <Badge tone="brand">{t(locale, `status.${item.status}`)}</Badge>
                </td>
                <td className="px-2 py-2">
                  {item.status === "refund_failed" ? (
                    <form action={decideReturnAction}>
                      <input type="hidden" name="return_id" value={item.id} />
                      <input type="hidden" name="decision" value="approve" />
                      <Button type="submit" variant="ghost">
                        {t(locale, "status.refund_failed")}
                      </Button>
                    </form>
                  ) : item.status === "requested" ? (
                    <div className="flex gap-2">
                      <form action={decideReturnAction}>
                        <input type="hidden" name="return_id" value={item.id} />
                        <input type="hidden" name="decision" value="approve" />
                        <Button type="submit" variant="ghost">
                          {t(locale, "status.approved")}
                        </Button>
                      </form>
                      <form action={decideReturnAction}>
                        <input type="hidden" name="return_id" value={item.id} />
                        <input type="hidden" name="decision" value="reject" />
                        <Button type="submit" variant="danger">
                          {t(locale, "status.rejected")}
                        </Button>
                      </form>
                    </div>
                  ) : null}
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </div>
  );
}
