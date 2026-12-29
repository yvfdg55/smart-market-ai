import { markNotificationReadAction } from "@/app/order-actions";
import { Badge, Button, Card, EmptyState, PageTitle } from "@/components/common/ui";
import { formatDate } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireSession } from "@/lib/session";
import type { NotificationItem } from "@/lib/types";

export default async function NotificationsPage() {
  const locale = await getLocale();
  await requireSession();
  const items = await authedFetch<NotificationItem[]>("/api/v1/notifications");

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "notifications.title")}</PageTitle>
      {items.length === 0 ? (
        <EmptyState>{t(locale, "notifications.empty")}</EmptyState>
      ) : (
        <div className="flex flex-col gap-3">
          {items.map((item) => (
            <Card key={item.id}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <strong>{locale === "ar" ? item.title_ar : item.title_en}</strong>
                {item.is_read ? null : <Badge tone="brand">•</Badge>}
                <span className="text-xs text-muted">{formatDate(item.created_at, locale)}</span>
              </div>
              <p className="mt-1 text-sm text-muted">{locale === "ar" ? item.body_ar : item.body_en}</p>
              {item.is_read ? null : (
                <form action={markNotificationReadAction} className="mt-2">
                  <input type="hidden" name="notification_id" value={item.id} />
                  <Button type="submit" variant="ghost">
                    {t(locale, "notifications.markRead")}
                  </Button>
                </form>
              )}
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
