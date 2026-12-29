import { changePasswordAction, revokeSessionAction } from "@/app/customer-actions";
import { Badge, Button, Card, ErrorBanner, EmptyState, Field, PageTitle, Table } from "@/components/common/ui";
import { formatDate } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireSession } from "@/lib/session";
import type { SessionInfo } from "@/lib/types";

interface SearchParams {
  changed?: string;
  error?: string;
}

const PASSWORD_ERRORS: Record<string, string> = {
  weak_password: "auth.weakPassword",
  invalid_credentials: "settings.wrongPassword",
  password_reused: "settings.passwordReused",
};

export default async function SettingsPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  await requireSession();
  const sessions = await authedFetch<SessionInfo[]>("/api/v1/auth/sessions");
  const errorKey = query.error ? (PASSWORD_ERRORS[query.error] ?? "common.error") : null;

  return (
    <div className="flex flex-col gap-6">
      <PageTitle>{t(locale, "settings.title")}</PageTitle>
      {query.changed ? (
        <p role="status" className="rounded-lg border border-success/40 bg-success/10 p-3 text-sm text-success">
          {t(locale, "settings.passwordChanged")}
        </p>
      ) : null}
      {errorKey ? <ErrorBanner>{t(locale, errorKey)}</ErrorBanner> : null}

      <Card className="max-w-lg">
        <h2 className="mb-3 font-semibold">{t(locale, "settings.changePassword")}</h2>
        <form action={changePasswordAction} className="flex flex-col gap-3">
          <Field
            label={t(locale, "settings.currentPassword")}
            name="current_password"
            type="password"
            required
            autoComplete="current-password"
          />
          <Field
            label={t(locale, "settings.newPassword")}
            name="new_password"
            type="password"
            required
            minLength={12}
            autoComplete="new-password"
          />
          <Button type="submit">{t(locale, "settings.changePassword")}</Button>
        </form>
      </Card>

      <section className="flex flex-col gap-3">
        <h2 className="text-lg font-semibold">{t(locale, "settings.sessions")}</h2>
        {sessions.length === 0 ? (
          <EmptyState>{t(locale, "common.empty")}</EmptyState>
        ) : (
          <Card>
            <Table
              head={[
                t(locale, "settings.created"),
                t(locale, "settings.lastSeen"),
                t(locale, "settings.ip"),
                t(locale, "common.actions"),
              ]}
            >
              {sessions.map((item) => (
                <tr key={item.id} className="border-b border-line">
                  <td className="px-2 py-2">{formatDate(item.created_at, locale)}</td>
                  <td className="px-2 py-2">{formatDate(item.last_seen_at, locale)}</td>
                  <td className="px-2 py-2 text-muted">{item.ip_address ?? "—"}</td>
                  <td className="px-2 py-2">
                    {item.current ? (
                      <Badge tone="success">{t(locale, "settings.current")}</Badge>
                    ) : (
                      <form action={revokeSessionAction}>
                        <input type="hidden" name="session_id" value={item.id} />
                        <Button type="submit" variant="danger">
                          {t(locale, "settings.revoke")}
                        </Button>
                      </form>
                    )}
                  </td>
                </tr>
              ))}
            </Table>
          </Card>
        )}
      </section>
    </div>
  );
}
