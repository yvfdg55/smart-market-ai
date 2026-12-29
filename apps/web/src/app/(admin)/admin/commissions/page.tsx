import { Badge, Card, EmptyState, ErrorBanner, PageTitle, Table } from "@/components/common/ui";
import { adminFetch } from "@/lib/admin-guard";
import { formatDate, formatMoney } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { requireCapability } from "@/lib/session";
import type { LedgerEntry } from "@/lib/types";

export default async function AdminCommissionsPage() {
  const locale = await getLocale();
  await requireCapability("admin.commission.read");
  const entries = await adminFetch<LedgerEntry[]>("/api/v1/admin/commissions?limit=300");
  if (!entries) {
    return <ErrorBanner>{t(locale, "admin.mfaRequired")}</ErrorBanner>;
  }

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "admin.commissions")}</PageTitle>
      {entries.length === 0 ? (
        <EmptyState>{t(locale, "admin.noCommissions")}</EmptyState>
      ) : (
        <Card>
          <Table
            head={[
              t(locale, "common.date"),
              t(locale, "admin.entryType"),
              t(locale, "admin.description"),
              t(locale, "common.total"),
            ]}
          >
            {entries.map((entry) => (
              <tr key={entry.id} className="border-b border-line">
                <td className="px-2 py-2 whitespace-nowrap">{formatDate(entry.created_at, locale)}</td>
                <td className="px-2 py-2">
                  <Badge tone={entry.amount_cents >= 0 ? "brand" : "neutral"}>
                    {t(locale, `ledger.${entry.entry_type}`)}
                  </Badge>
                </td>
                <td className="px-2 py-2 text-muted">{entry.description || "—"}</td>
                <td className="px-2 py-2 whitespace-nowrap">
                  {entry.amount_cents > 0 ? "+" : ""}
                  {formatMoney(entry.amount_cents, entry.currency, locale)}
                </td>
              </tr>
            ))}
          </Table>
        </Card>
      )}
    </div>
  );
}
