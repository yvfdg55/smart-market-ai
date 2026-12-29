import { Card, EmptyState, PageTitle, Table } from "@/components/common/ui";
import { formatDate, formatMoney } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";
import type { LedgerEntry } from "@/lib/types";

export default async function SellerTransactionsPage() {
  const locale = await getLocale();
  const session = await requireCapability("seller.analytics.read");
  if (!session.me.store_id) {
    return <EmptyState>{t(locale, "seller.storeRequired")}</EmptyState>;
  }
  const entries = await authedFetch<LedgerEntry[]>("/api/v1/seller/transactions");
  const net = entries.reduce((sum, entry) => sum + entry.amount_cents, 0);

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "seller.transactions")}</PageTitle>
      <Card>
        <p className="mb-3 text-sm">
          {t(locale, "orders.sellerNet")}: <strong>{formatMoney(net, "EGP", locale)}</strong>
        </p>
        {entries.length === 0 ? (
          <EmptyState>{t(locale, "seller.none")}</EmptyState>
        ) : (
          <Table head={[t(locale, "common.date"), t(locale, "seller.entries"), t(locale, "common.total")]}>
            {entries.map((entry) => (
              <tr key={entry.id} className="border-b border-line">
                <td className="px-2 py-2">{formatDate(entry.created_at, locale)}</td>
                <td className="px-2 py-2">{entry.entry_type}</td>
                <td className="px-2 py-2">{formatMoney(entry.amount_cents, entry.currency, locale)}</td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </div>
  );
}
