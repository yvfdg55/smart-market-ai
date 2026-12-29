import { ErrorBanner, Badge, Card, PageTitle, Table } from "@/components/common/ui";
import { formatDate } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { requireCapability } from "@/lib/session";
import { adminFetch } from "@/lib/admin-guard";
import type { AdminUser } from "@/lib/types";

export default async function AdminUsersPage() {
  const locale = await getLocale();
  await requireCapability("admin.user.read");
  const users = await adminFetch<AdminUser[]>("/api/v1/admin/users?limit=200");
  if (users === null) {
    return <ErrorBanner>{t(locale, "admin.mfaRequired")}</ErrorBanner>;
  }

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "admin.users")}</PageTitle>
      <Card>
        <Table head={[t(locale, "common.email"), t(locale, "common.fullName"), t(locale, "common.role"), t(locale, "common.date")]}>
          {users.map((user) => (
            <tr key={user.id} className="border-b border-line">
              <td className="px-2 py-2">{user.email}</td>
              <td className="px-2 py-2">{user.full_name}</td>
              <td className="px-2 py-2">
                <Badge tone={user.role === "CUSTOMER" ? "neutral" : "brand"}>{user.role}</Badge>
                {user.mfa_enabled ? <span className="ms-1 text-xs text-success">MFA</span> : null}
              </td>
              <td className="px-2 py-2">{formatDate(user.created_at, locale)}</td>
            </tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}
