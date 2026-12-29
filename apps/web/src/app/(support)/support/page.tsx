import Link from "next/link";

import { Badge, Card, EmptyState, PageTitle, Table } from "@/components/common/ui";
import { formatDate } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";
import type { Ticket } from "@/lib/types";

export default async function SupportTicketsPage() {
  const locale = await getLocale();
  await requireCapability("support.ticket.manage");
  const tickets = await authedFetch<Ticket[]>("/api/v1/support/tickets");

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "support.tickets")}</PageTitle>
      {tickets.length === 0 ? (
        <EmptyState>{t(locale, "support.none")}</EmptyState>
      ) : (
        <Card>
          <Table head={[t(locale, "support.subject"), t(locale, "common.status"), t(locale, "common.date")]}>
            {tickets.map((ticket) => (
              <tr key={ticket.id} className="border-b border-line">
                <td className="px-2 py-2">
                  <Link href={`/support/tickets/${ticket.id}`} className="text-brand underline">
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
    </div>
  );
}
