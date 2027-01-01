import { Badge, Card, EmptyState, PageTitle, Table } from "@/components/common/ui";
import { formatDate, formatMoney } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";
import type { AdminRefund } from "@/lib/types";

export default async function AdminRefundsPage() {
  const locale = await getLocale();
  await requireCapability("admin.order.read");
  const refunds = await authedFetch<AdminRefund[]>("/api/v1/admin/refunds");

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "admin.refunds")}</PageTitle>
      {refunds.length === 0 ? (
        <EmptyState>{t(locale, "admin.noRefunds")}</EmptyState>
      ) : (
        <Card>
          <Table
            head={[
              t(locale, "common.date"),
              t(locale, "admin.refundReason"),
              t(locale, "common.quantity"),
              t(locale, "common.total"),
              t(locale, "common.status"),
              t(locale, "common.actions"),
            ]}
          >
            {refunds.map((refund) => (
              <tr key={refund.id} className="border-b border-line">
                <td className="px-2 py-2 whitespace-nowrap">{formatDate(refund.created_at, locale)}</td>
                <td className="px-2 py-2">{refund.reason}</td>
                <td className="px-2 py-2">{refund.quantity}</td>
                <td className="px-2 py-2 whitespace-nowrap">
                  {formatMoney(refund.refund_amount_cents, refund.currency, locale)}
                </td>
                <td className="px-2 py-2">
                  <Badge tone="brand">{t(locale, `status.${refund.status}`)}</Badge>
                </td>
                <td className="px-2 py-2 text-xs text-muted">{refund.order_id.slice(0, 8)}</td>
              </tr>
            ))}
          </Table>
        </Card>
      )}
    </div>
  );
}
