import Link from "next/link";
import { notFound } from "next/navigation";

import { replyTicketAction } from "@/app/support-actions";
import { Badge, Button, Card, ErrorBanner, PageTitle } from "@/components/common/ui";
import { ApiError } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireSession } from "@/lib/session";
import type { TicketDetail } from "@/lib/types";

interface Params {
  id: string;
}

interface SearchParams {
  error?: string;
}

export default async function CustomerTicketPage({
  params,
  searchParams,
}: {
  params: Promise<Params>;
  searchParams: Promise<SearchParams>;
}) {
  const locale = await getLocale();
  const { id } = await params;
  const query = await searchParams;
  await requireSession();

  let ticket: TicketDetail;
  try {
    ticket = await authedFetch<TicketDetail>(`/api/v1/support/tickets/${id}`);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) notFound();
    throw error;
  }

  return (
    <div className="flex flex-col gap-4">
      <Link href="/customer/support" className="text-sm text-muted underline">
        {t(locale, "support.title")}
      </Link>
      <PageTitle>{ticket.subject}</PageTitle>
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      <div className="flex flex-col gap-3">
        {ticket.messages.map((message) => (
          <Card key={message.id}>
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
              <Badge tone="brand">{t(locale, `status.${ticket.status}`)}</Badge>
              <span>{message.author_role}</span>
              <span>{formatDate(message.created_at, locale)}</span>
            </div>
            <p className="mt-2 whitespace-pre-line text-sm">{message.body}</p>
          </Card>
        ))}
      </div>

      {ticket.status !== "closed" ? (
        <Card>
          <form action={replyTicketAction} className="flex flex-col gap-2">
            <input type="hidden" name="ticket_id" value={ticket.id} />
            <input type="hidden" name="next" value={`/customer/support/${ticket.id}`} />
            <label htmlFor="reply-body" className="text-sm font-medium">
              {t(locale, "support.reply")}
            </label>
            <textarea
              id="reply-body"
              name="body"
              required
              rows={3}
              className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
            />
            <Button type="submit">{t(locale, "support.send")}</Button>
          </form>
        </Card>
      ) : null}
    </div>
  );
}
