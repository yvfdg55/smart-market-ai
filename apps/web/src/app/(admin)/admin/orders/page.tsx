import { ErrorBanner, Badge, Card, EmptyState, PageTitle, Table } from "@/components/common/ui";
import { formatDate, formatMoney } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { requireCapability } from "@/lib/session";
import { adminFetch } from "@/lib/admin-guard";
import type { Order } from "@/lib/types";

export default async function AdminOrdersPage() {
  const locale = await getLocale();
  await requireCapability("admin.user.read");
  const orders = await adminFetch<Order[]>("/api/v1/admin/orders?limit=200");
  if (orders === null) {
    return <ErrorBanner>{t(locale, "admin.mfaRequired")}</ErrorBanner>;
  }

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "admin.orders")}</PageTitle>
      {orders.length === 0 ? (
        <EmptyState>{t(locale, "orders.empty")}</EmptyState>
      ) : (
        <Card>
          <Table head={[t(locale, "common.date"), t(locale, "common.status"), t(locale, "common.total")]}>
            {orders.map((order) => (
              <tr key={order.id} className="border-b border-line">
                <td className="px-2 py-2">{formatDate(order.placed_at, locale)}</td>
                <td className="px-2 py-2">
                  <Badge tone="brand">{t(locale, `status.${order.status}`)}</Badge>
                </td>
                <td className="px-2 py-2">{formatMoney(order.total_cents, order.currency, locale)}</td>
              </tr>
            ))}
          </Table>
        </Card>
      )}
    </div>
  );
}
