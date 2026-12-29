import { redirect } from "next/navigation";

import { updateStoreAction } from "@/app/seller-actions";
import { Badge, Button, Card, ErrorBanner, Field, PageTitle } from "@/components/common/ui";
import { ApiError } from "@/lib/api";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";
import type { StoreSummary } from "@/lib/types";

interface SearchParams {
  saved?: string;
  error?: string;
}

export default async function SellerStorePage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  await requireCapability("seller.store.read");

  let store: StoreSummary;
  try {
    store = await authedFetch<StoreSummary>("/api/v1/seller/store");
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) redirect("/seller");
    throw error;
  }

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "seller.storeProfile")}</PageTitle>
      {query.saved ? (
        <p role="status" className="rounded-lg border border-success/40 bg-success/10 p-3 text-sm text-success">
          {t(locale, "seller.storeSaved")}
        </p>
      ) : null}
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      <Card className="max-w-lg">
        <div className="mb-3 flex flex-wrap items-center gap-2 text-sm">
          <span className="text-muted">/{store.slug}</span>
          <Badge tone="success">{t(locale, `status.${store.status}`)}</Badge>
        </div>
        <form action={updateStoreAction} className="flex flex-col gap-3">
          <Field
            label={t(locale, "seller.storeName")}
            name="name"
            required
            minLength={2}
            maxLength={120}
            defaultValue={store.name}
          />
          <div className="flex flex-col gap-1">
            <label htmlFor="store-description" className="text-sm font-medium">
              {t(locale, "seller.storeDescription")}
            </label>
            <textarea
              id="store-description"
              name="description"
              rows={4}
              maxLength={2000}
              defaultValue={store.description ?? ""}
              className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
            />
          </div>
          <Button type="submit">{t(locale, "common.save")}</Button>
        </form>
      </Card>
    </div>
  );
}
