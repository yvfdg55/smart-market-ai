import { Badge, Card, ErrorBanner, PageTitle, Table } from "@/components/common/ui";
import { adminFetch } from "@/lib/admin-guard";
import { formatDate, formatNumber } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { requireCapability } from "@/lib/session";
import type { SecuritySummary } from "@/lib/types";

export default async function AdminSecurityPage() {
  const locale = await getLocale();
  await requireCapability("admin.audit.read");
  const summary = await adminFetch<SecuritySummary>("/api/v1/admin/security");
  if (!summary) {
    return <ErrorBanner>{t(locale, "admin.mfaRequired")}</ErrorBanner>;
  }

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "admin.security")}</PageTitle>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <div className="text-xs text-muted">{t(locale, "admin.activeSessions")}</div>
          <div className="mt-1 text-xl font-bold">{formatNumber(summary.active_sessions, locale)}</div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "admin.failedLogins24h")}</div>
          <div className="mt-1 text-xl font-bold">{formatNumber(summary.failed_logins_24h, locale)}</div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "admin.privilegedAccounts")}</div>
          <div className="mt-1 text-xl font-bold">{formatNumber(summary.privileged_accounts, locale)}</div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "admin.privilegedWithMfa")}</div>
          <div className="mt-1 text-xl font-bold">
            {formatNumber(summary.privileged_mfa_enabled, locale)}
          </div>
        </Card>
      </div>

      <Card>
        <h2 className="mb-2 font-semibold">{t(locale, "admin.recentSecurityEvents")}</h2>
        <Table
          head={[
            t(locale, "common.date"),
            t(locale, "admin.action"),
            t(locale, "admin.actorRole"),
            t(locale, "admin.resource"),
          ]}
        >
          {summary.recent_events.map((event) => (
            <tr key={event.id} className="border-b border-line">
              <td className="px-2 py-2 whitespace-nowrap">{formatDate(event.occurred_at, locale)}</td>
              <td className="px-2 py-2">
                <Badge tone="brand">{event.action}</Badge>
              </td>
              <td className="px-2 py-2 text-muted">{event.actor_role ?? "—"}</td>
              <td className="px-2 py-2 text-muted">
                {event.resource_type ?? "—"}
                {event.resource_id ? ` · ${event.resource_id.slice(0, 8)}` : ""}
              </td>
            </tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}
