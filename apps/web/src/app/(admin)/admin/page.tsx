import { Card, ErrorBanner, PageTitle } from "@/components/common/ui";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { requireCapability } from "@/lib/session";
import { adminFetch } from "@/lib/admin-guard";
import type { AdminUser, Order, StoreSummary } from "@/lib/types";

export default async function AdminOverviewPage() {
  const locale = await getLocale();
  await requireCapability("admin.user.read");
  const [users, stores, orders] = await Promise.all([
    adminFetch<AdminUser[]>("/api/v1/admin/users?limit=200"),
    adminFetch<StoreSummary[]>("/api/v1/admin/stores?limit=200"),
    adminFetch<Order[]>("/api/v1/admin/orders?limit=200"),
  ]);
  if (!users || !stores || !orders) {
    return <ErrorBanner>{t(locale, "admin.mfaRequired")}</ErrorBanner>;
  }

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "admin.overview")}</PageTitle>
      <div className="grid gap-3 sm:grid-cols-3">
        <Card>
          <p className="text-sm text-muted">{t(locale, "admin.users")}</p>
          <p className="text-2xl font-bold">{users.length}</p>
        </Card>
        <Card>
          <p className="text-sm text-muted">{t(locale, "admin.stores")}</p>
          <p className="text-2xl font-bold">{stores.length}</p>
        </Card>
        <Card>
          <p className="text-sm text-muted">{t(locale, "admin.orders")}</p>
          <p className="text-2xl font-bold">{orders.length}</p>
        </Card>
      </div>
    </div>
  );
}
