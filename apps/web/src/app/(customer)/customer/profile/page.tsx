import { updateProfileAction } from "@/app/customer-actions";
import { Badge, Button, Card, ErrorBanner, Field, PageTitle } from "@/components/common/ui";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { requireSession } from "@/lib/session";

interface SearchParams {
  saved?: string;
  error?: string;
}

export default async function ProfilePage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  const session = await requireSession();
  const user = session.me.user;

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "profile.title")}</PageTitle>
      {query.saved ? (
        <p role="status" className="rounded-lg border border-success/40 bg-success/10 p-3 text-sm text-success">
          {t(locale, "profile.saved")}
        </p>
      ) : null}
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      <Card className="max-w-lg">
        <div className="mb-3 flex flex-wrap items-center gap-2 text-sm">
          <span className="text-muted">{t(locale, "common.email")}:</span>
          <span>{user.email}</span>
          <Badge tone="brand">{t(locale, `role.${user.role}`)}</Badge>
        </div>
        <form action={updateProfileAction} className="flex flex-col gap-3">
          <Field
            label={t(locale, "common.fullName")}
            name="full_name"
            required
            minLength={2}
            maxLength={200}
            defaultValue={user.full_name}
          />
          <Field
            label={t(locale, "profile.phone")}
            name="phone"
            type="tel"
            maxLength={32}
            defaultValue={user.phone ?? ""}
          />
          <Button type="submit">{t(locale, "common.save")}</Button>
        </form>
      </Card>
    </div>
  );
}
