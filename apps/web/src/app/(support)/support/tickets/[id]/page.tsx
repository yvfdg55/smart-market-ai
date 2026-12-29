import Link from "next/link";
import { notFound } from "next/navigation";

import { replyTicketAction, updateTicketAction } from "@/app/support-actions";
import { Badge, Button, Card, ErrorBanner, PageTitle } from "@/components/common/ui";
import { ApiError } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";
import type { TicketDetail } from "@/lib/types";

interface Params {
  id: string;
}

interface SearchParams {
  error?: string;
}

export default async function SupportTicketPage({
  params,
  searchParams,
}: {
  params: Promise<Params>;
  searchParams: Promise<SearchParams>;
}) {
  const locale = await getLocale();
  await requireCapability("support.ticket.manage");
  const { id } = await params;
  const query = await searchParams;

  let ticket: TicketDetail;
  try {
    ticket = await authedFetch<TicketDetail>(`/api/v1/support/tickets/${id}`);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) notFound();
    throw error;
  }
  const next = `/support/tickets/${id}`;

  return (
    <div className="flex flex-col gap-4">
      <Link href="/support" className="text-sm text-muted underline">
        {t(locale, "support.tickets")}
      </Link>
      <PageTitle>{ticket.subject}</PageTitle>
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      <Card>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <Badge tone="brand">{t(locale, `status.${ticket.status}`)}</Badge>
          <span className="text-muted">{formatDate(ticket.created_at, locale)}</span>
          <span className="text-muted">{ticket.customer_id.slice(0, 8)}</span>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          <form action={updateTicketAction}>
            <input type="hidden" name="ticket_id" value={ticket.id} />
            <input type="hidden" name="next" value={next} />
            <input type="hidden" name="status" value="escalated" />
            <Button type="submit" variant="ghost">
              {t(locale, "support.escalate")}
            </Button>
          </form>
          <form action={updateTicketAction}>
            <input type="hidden" name="ticket_id" value={ticket.id} />
            <input type="hidden" name="next" value={next} />
            <input type="hidden" name="status" value="pending" />
            <Button type="submit" variant="ghost">
              {t(locale, "support.pending")}
            </Button>
          </form>
          <form action={updateTicketAction}>
            <input type="hidden" name="ticket_id" value={ticket.id} />
            <input type="hidden" name="next" value={next} />
            <input type="hidden" name="status" value="closed" />
            <Button type="submit" variant="ghost">
              {t(locale, "support.close")}
            </Button>
          </form>
          <form action={updateTicketAction}>
            <input type="hidden" name="ticket_id" value={ticket.id} />
            <input type="hidden" name="next" value={next} />
            <input type="hidden" name="assign_to_me" value="1" />
            <Button type="submit" variant="ghost">
              {t(locale, "support.reply")}
            </Button>
          </form>
        </div>
      </Card>

      <div className="flex flex-col gap-3">
        {ticket.messages.map((message) => (
          <Card key={message.id} className={message.is_internal ? "border-accent/50" : ""}>
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
              <span>{message.author_role}</span>
              <span>{formatDate(message.created_at, locale)}</span>
              {message.is_internal ? <Badge tone="danger">{t(locale, "support.internalBadge")}</Badge> : null}
            </div>
            <p className="mt-2 whitespace-pre-line text-sm">{message.body}</p>
          </Card>
        ))}
      </div>

      <Card>
        <form action={replyTicketAction} className="flex flex-col gap-2">
          <input type="hidden" name="ticket_id" value={ticket.id} />
          <input type="hidden" name="next" value={next} />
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
          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit">{t(locale, "support.send")}</Button>
            <label className="flex items-center gap-1 text-sm">
              <input type="checkbox" name="is_internal" value="1" />
              {t(locale, "support.internalNote")}
            </label>
          </div>
        </form>
      </Card>
    </div>
  );
}
