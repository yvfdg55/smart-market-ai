import Link from "next/link";

import { Badge, Card, EmptyState, PageTitle } from "@/components/common/ui";
import { formatDate, formatMoney } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireSession } from "@/lib/session";
import type { Order } from "@/lib/types";

export default async function OrdersPage() {
  const locale = await getLocale();
  await requireSession();
  const orders = await authedFetch<Order[]>("/api/v1/orders");

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "orders.title")}</PageTitle>
      {orders.length === 0 ? (
        <EmptyState>{t(locale, "orders.empty")}</EmptyState>
      ) : (
        <div className="flex flex-col gap-3">
          {orders.map((order) => (
            <Card key={order.id}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Link href={`/customer/orders/${order.id}`} className="font-medium text-brand underline">
                  {order.id.slice(0, 8)}
                </Link>
                <Badge tone="brand">{t(locale, `status.${order.status}`)}</Badge>
                <span className="text-sm text-muted">{formatDate(order.placed_at, locale)}</span>
                <span className="font-semibold">{formatMoney(order.total_cents, order.currency, locale)}</span>
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
