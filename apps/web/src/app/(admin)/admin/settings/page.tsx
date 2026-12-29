import { updateSettingsAction } from "@/app/admin-actions";
import { Button, Card, ErrorBanner, Field, PageTitle } from "@/components/common/ui";
import { adminFetch } from "@/lib/admin-guard";
import { formatDate } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { requireCapability } from "@/lib/session";
import type { PlatformSettings } from "@/lib/types";

interface SearchParams {
  saved?: string;
  error?: string;
}

export default async function AdminSettingsPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  const session = await requireCapability("admin.commission.read");
  const settings = await adminFetch<PlatformSettings>("/api/v1/admin/settings");
  if (!settings) {
    return <ErrorBanner>{t(locale, "admin.mfaRequired")}</ErrorBanner>;
  }
  const canEdit = session.me.capabilities.includes("admin.settings.manage");
  const percent = (settings.commission_rate_bps / 100).toFixed(2);

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "admin.settings")}</PageTitle>
      {query.saved ? (
        <p role="status" className="rounded-lg border border-success/40 bg-success/10 p-3 text-sm text-success">
          {t(locale, "admin.settingsSaved")}
        </p>
      ) : null}
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      <Card className="max-w-lg">
        <div className="mb-3 text-sm">
          <p>
            <span className="text-muted">{t(locale, "admin.commissionPercent")}: </span>
            <strong>{percent}%</strong>
          </p>
          {settings.updated_at ? (
            <p className="text-xs text-muted">
              {t(locale, "admin.lastUpdated")}: {formatDate(settings.updated_at, locale)}
            </p>
          ) : null}
        </div>
        {canEdit ? (
          <form action={updateSettingsAction} className="flex flex-col gap-3">
            <Field
              label={t(locale, "admin.commissionPercent")}
              name="commission_percent"
              type="number"
              min={0}
              max={50}
              step="0.01"
              required
              defaultValue={percent}
            />
            <p className="text-xs text-muted">{t(locale, "admin.settingsHint")}</p>
            <Button type="submit">{t(locale, "common.save")}</Button>
          </form>
        ) : (
          <p className="text-sm text-muted">{t(locale, "admin.settingsReadOnly")}</p>
        )}
      </Card>
    </div>
  );
}
