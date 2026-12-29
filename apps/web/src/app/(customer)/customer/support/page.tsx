import Link from "next/link";

import { createTicketAction } from "@/app/support-actions";
import { Badge, Button, Card, EmptyState, ErrorBanner, Field, PageTitle, Table } from "@/components/common/ui";
import { formatDate } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireSession } from "@/lib/session";
import type { Ticket } from "@/lib/types";

interface SearchParams {
  error?: string;
}

export default async function CustomerSupportPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  await requireSession();
  const tickets = await authedFetch<Ticket[]>("/api/v1/support/tickets");

  return (
    <div className="flex flex-col gap-6">
      <PageTitle>{t(locale, "support.title")}</PageTitle>
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      {tickets.length === 0 ? (
        <EmptyState>{t(locale, "support.none")}</EmptyState>
      ) : (
        <Card>
          <Table head={[t(locale, "support.subject"), t(locale, "common.status"), t(locale, "common.date")]}>
            {tickets.map((ticket) => (
              <tr key={ticket.id} className="border-b border-line">
                <td className="px-2 py-2">
                  <Link href={`/customer/support/${ticket.id}`} className="text-brand underline">
                    {ticket.subject}
                  </Link>
                </td>
                <td className="px-2 py-2">
                  <Badge tone="brand">{t(locale, `status.${ticket.status}`)}</Badge>
                </td>
                <td className="px-2 py-2">{formatDate(ticket.updated_at, locale)}</td>
              </tr>
            ))}
          </Table>
        </Card>
      )}

      <Card className="max-w-xl">
        <h2 className="mb-3 font-semibold">{t(locale, "support.new")}</h2>
        <form action={createTicketAction} className="flex flex-col gap-3">
          <Field label={t(locale, "support.subject")} name="subject" required minLength={3} />
          <div className="flex flex-col gap-1">
            <label htmlFor="ticket-body" className="text-sm font-medium">
              {t(locale, "support.body")}
            </label>
            <textarea
              id="ticket-body"
              name="body"
              required
              minLength={5}
              rows={4}
              className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
            />
          </div>
          <Button type="submit">{t(locale, "support.new")}</Button>
        </form>
      </Card>
    </div>
  );
}
