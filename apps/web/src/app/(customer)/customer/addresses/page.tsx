import { createAddressAction, deleteAddressAction } from "@/app/customer-actions";
import { Badge, Button, Card, EmptyState, ErrorBanner, Field, PageTitle } from "@/components/common/ui";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireSession } from "@/lib/session";
import type { AddressItem } from "@/lib/types";

interface SearchParams {
  error?: string;
}

export default async function AddressesPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  await requireSession();
  const addresses = await authedFetch<AddressItem[]>("/api/v1/addresses");

  return (
    <div className="flex flex-col gap-6">
      <PageTitle>{t(locale, "addresses.title")}</PageTitle>
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      {addresses.length === 0 ? (
        <EmptyState>{t(locale, "addresses.empty")}</EmptyState>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          {addresses.map((address) => (
            <Card key={address.id}>
              <div className="flex flex-wrap items-center gap-2">
                <strong>{address.label}</strong>
                {address.is_default ? <Badge tone="brand">{t(locale, "addresses.default")}</Badge> : null}
              </div>
              <p className="mt-1 text-sm">
                {address.name} — {address.phone}
              </p>
              <p className="text-sm text-muted">
                {address.line1}, {address.city}, {address.country}
              </p>
              <form action={deleteAddressAction} className="mt-2">
                <input type="hidden" name="address_id" value={address.id} />
                <Button type="submit" variant="danger">
                  {t(locale, "addresses.remove")}
                </Button>
              </form>
            </Card>
          ))}
        </div>
      )}

      <Card className="max-w-lg">
        <h2 className="mb-3 font-semibold">{t(locale, "addresses.add")}</h2>
        <form action={createAddressAction} className="flex flex-col gap-3">
          <Field label={t(locale, "addresses.label")} name="label" defaultValue="home" />
          <Field label={t(locale, "addresses.name")} name="name" required minLength={2} />
          <Field label={t(locale, "addresses.phone")} name="phone" required minLength={5} />
          <Field label={t(locale, "addresses.line")} name="line1" required minLength={5} />
          <Field label={t(locale, "addresses.city")} name="city" required minLength={2} />
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" name="is_default" value="1" />
            {t(locale, "addresses.default")}
          </label>
          <Button type="submit">{t(locale, "addresses.add")}</Button>
        </form>
      </Card>
    </div>
  );
}
