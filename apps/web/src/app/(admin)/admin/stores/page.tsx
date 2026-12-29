import { ErrorBanner, Card, PageTitle, Table } from "@/components/common/ui";
import { formatDate } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { requireCapability } from "@/lib/session";
import { adminFetch } from "@/lib/admin-guard";
import type { StoreSummary } from "@/lib/types";

export default async function AdminStoresPage() {
  const locale = await getLocale();
  await requireCapability("admin.user.read");
  const stores = await adminFetch<StoreSummary[]>("/api/v1/admin/stores?limit=200");
  if (stores === null) {
    return <ErrorBanner>{t(locale, "admin.mfaRequired")}</ErrorBanner>;
  }

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "admin.stores")}</PageTitle>
      <Card>
        <Table head={[t(locale, "seller.storeName"), t(locale, "seller.storeSlug"), t(locale, "common.date")]}>
          {stores.map((store) => (
            <tr key={store.id} className="border-b border-line">
              <td className="px-2 py-2">{store.name}</td>
              <td className="px-2 py-2">/{store.slug}</td>
              <td className="px-2 py-2">{formatDate(store.created_at, locale)}</td>
            </tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}
