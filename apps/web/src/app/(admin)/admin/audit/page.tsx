import { ErrorBanner, Card, EmptyState, PageTitle, Table } from "@/components/common/ui";
import { formatDate } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { requireCapability } from "@/lib/session";
import { adminFetch } from "@/lib/admin-guard";
import type { AuditEvent } from "@/lib/types";

export default async function AdminAuditPage() {
  const locale = await getLocale();
  await requireCapability("admin.user.read");
  const events = await adminFetch<AuditEvent[]>("/api/v1/admin/audit?limit=200");
  if (events === null) {
    return <ErrorBanner>{t(locale, "admin.mfaRequired")}</ErrorBanner>;
  }

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "admin.audit")}</PageTitle>
      {events.length === 0 ? (
        <EmptyState>{t(locale, "common.empty")}</EmptyState>
      ) : (
        <Card>
          <Table head={[t(locale, "common.date"), t(locale, "common.actions"), t(locale, "common.role")]}>
            {events.map((event) => (
              <tr key={event.id} className="border-b border-line">
                <td className="px-2 py-2">{formatDate(event.occurred_at, locale)}</td>
                <td className="px-2 py-2">{event.action}</td>
                <td className="px-2 py-2">{event.actor_role ?? "—"}</td>
              </tr>
            ))}
          </Table>
        </Card>
      )}
    </div>
  );
}
