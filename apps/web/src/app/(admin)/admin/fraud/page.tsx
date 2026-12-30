import Link from "next/link";

import { decideProposalAction, runAgentAction } from "@/app/agent-actions";
import { Badge, Button, Card, EmptyState, ErrorBanner, PageTitle, Table } from "@/components/common/ui";
import { adminFetch } from "@/lib/admin-guard";
import { fraudReasonKey } from "@/lib/ai";
import { formatDate, formatMoney, formatNumber } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";
import type { AgentProposalsResponse, AgentRun, FraudSignalsResponse } from "@/lib/types";

interface SearchParams {
  lookback_days?: string;
  threshold?: string;
  run?: string;
  error?: string;
  decided?: string;
}

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const LOOKBACKS = [7, 30, 90];

export default async function AdminFraudPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  await requireCapability("admin.fraud.read");

  const lookback = LOOKBACKS.includes(Number(query.lookback_days)) ? Number(query.lookback_days) : 30;
  const threshold = Math.min(Math.max(Number(query.threshold ?? 50) || 50, 10), 100);

  const signals = await adminFetch<FraudSignalsResponse>(
    `/api/v1/admin/fraud-signals?lookback_days=${lookback}&threshold=${threshold}&limit=50`,
  );
  if (signals === null) {
    return <ErrorBanner>{t(locale, "admin.mfaRequired")}</ErrorBanner>;
  }

  const proposalsResponse = await authedFetch<AgentProposalsResponse>(
    "/api/v1/ai/agents/proposals?limit=30",
  );
  const fraudProposals = proposalsResponse.proposals.filter(
    (proposal) => proposal.agent === "fraud_detection",
  );
  const pendingProposals = fraudProposals.filter((proposal) => proposal.status === "pending");

  let agentRun: AgentRun | null = null;
  if (query.run && UUID_PATTERN.test(query.run)) {
    try {
      agentRun = await authedFetch<AgentRun>(`/api/v1/ai/agents/runs/${query.run}`);
    } catch {
      agentRun = null;
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <PageTitle>{t(locale, "fraud.title")}</PageTitle>
        <nav className="ms-auto flex gap-2 text-sm">
          {LOOKBACKS.map((days) => (
            <Link
              key={days}
              href={`/admin/fraud?lookback_days=${days}&threshold=${threshold}`}
              className={`rounded-lg border px-2 py-1 ${
                days === lookback ? "border-brand bg-brand/10 text-brand" : "border-line hover:bg-surface"
              }`}
            >
              {t(locale, "seller.lastDays", { count: days })}
            </Link>
          ))}
        </nav>
      </div>
      <p className="text-sm text-muted">{t(locale, "fraud.intro")}</p>

      {query.decided ? (
        <p role="status" className="rounded-lg border border-success/40 bg-success/10 p-3 text-sm text-success">
          {t(locale, "agents.decisionSaved")}
        </p>
      ) : null}
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <div className="text-xs text-muted">{t(locale, "fraud.scannedOrders")}</div>
          <div className="mt-1 text-xl font-bold">{formatNumber(signals.scanned_orders, locale)}</div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "fraud.flaggedOrders")}</div>
          <div className="mt-1 text-xl font-bold text-danger">{formatNumber(signals.flagged.length, locale)}</div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "fraud.threshold")}</div>
          <div className="mt-1 text-xl font-bold">{formatNumber(signals.threshold, locale)}</div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "fraud.method")}</div>
          <div className="mt-1 text-sm font-medium">{signals.method}</div>
        </Card>
      </div>

      <Card>
        <h2 className="mb-2 font-semibold">{t(locale, "fraud.flaggedTitle")}</h2>
        {signals.flagged.length === 0 ? (
          <EmptyState>{t(locale, "fraud.noFlags")}</EmptyState>
        ) : (
          <Table
            head={[
              t(locale, "fraud.order"),
              t(locale, "fraud.customer"),
              t(locale, "common.total"),
              t(locale, "common.date"),
              t(locale, "fraud.score"),
              t(locale, "agents.reasons"),
            ]}
          >
            {signals.flagged.map((flag) => (
              <tr key={flag.order_id} className="border-b border-line">
                <td className="px-2 py-2 font-mono text-xs">{flag.order_id.slice(0, 8)}</td>
                <td className="px-2 py-2 font-mono text-xs">{flag.customer_id.slice(0, 8)}</td>
                <td className="px-2 py-2 whitespace-nowrap">
                  {formatMoney(flag.order_total_cents, "EGP", locale)}
                </td>
                <td className="px-2 py-2 whitespace-nowrap">{formatDate(flag.order_created_at, locale)}</td>
                <td className="px-2 py-2">
                  <Badge tone={flag.score >= 70 ? "danger" : "brand"}>{formatNumber(flag.score, locale)}</Badge>
                </td>
                <td className="px-2 py-2">
                  <div className="flex flex-wrap gap-1">
                    {flag.reasons.map((reason) => (
                      <Badge key={reason}>{t(locale, fraudReasonKey(reason))}</Badge>
                    ))}
                  </div>
                </td>
              </tr>
            ))}
          </Table>
        )}
        <p className="mt-2 text-xs text-muted">{t(locale, "fraud.noAutoBlock")}</p>
      </Card>

      <Card>
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <h2 className="font-semibold">{t(locale, "fraud.agentTitle")}</h2>
          <span className="text-xs text-muted">{t(locale, "agents.approvalNote")}</span>
        </div>
        <form action={runAgentAction} className="flex flex-wrap items-end gap-3">
          <input type="hidden" name="agent" value="fraud_detection" />
          <input type="hidden" name="redirect_to" value="/admin/fraud" />
          <input type="hidden" name="propose" value="1" />
          <div className="flex flex-col gap-1">
            <label htmlFor="task" className="text-sm font-medium">
              {t(locale, "agents.taskLabel")}
            </label>
            <input
              id="task"
              name="task"
              maxLength={2000}
              defaultValue={t(locale, "fraud.agentTaskDefault")}
              className="min-w-64 rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
            />
          </div>
          <Button type="submit">{t(locale, "fraud.runAgent")}</Button>
        </form>

        {agentRun ? (
          <div className="mt-3 rounded-lg border border-line bg-canvas p-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={agentRun.status === "completed" ? "success" : "danger"}>
                {t(locale, `agents.status.${agentRun.status}`)}
              </Badge>
              <span className="text-xs text-muted">
                {t(locale, "agents.duration", { ms: formatNumber(agentRun.duration_ms, locale) })} ·{" "}
                {formatNumber(agentRun.steps_count, locale)} {t(locale, "agents.steps")}
              </span>
            </div>
            {agentRun.proposals.length > 0 ? (
              <p className="mt-2 text-xs text-muted">
                {t(locale, "fraud.runProposals", { count: agentRun.proposals.length })}
              </p>
            ) : null}
          </div>
        ) : null}

        {pendingProposals.length === 0 ? (
          <p className="mt-3 text-sm text-muted">{t(locale, "agents.noPendingProposals")}</p>
        ) : (
          <ul className="mt-3 flex flex-col gap-2">
            {pendingProposals.map((proposal) => (
              <li key={proposal.id}>
                <Card className="bg-canvas">
                  <div className="flex flex-wrap items-center gap-2">
                    <strong className="text-sm">{proposal.title}</strong>
                    <Badge tone="brand">{t(locale, `agents.proposalKind.${proposal.kind}`)}</Badge>
                  </div>
                  {proposal.reasons.length > 0 ? (
                    <p className="mt-1 text-xs text-muted">
                      {t(locale, "agents.reasons")}: {proposal.reasons.join(" · ")}
                    </p>
                  ) : null}
                  <pre dir="ltr" className="mt-2 max-h-40 overflow-auto rounded-lg border border-line bg-surface p-2 text-xs">
                    {JSON.stringify(proposal.payload, null, 2)}
                  </pre>
                  <div className="mt-2 flex gap-2">
                    <form action={decideProposalAction}>
                      <input type="hidden" name="proposal_id" value={proposal.id} />
                      <input type="hidden" name="decision" value="approve" />
                      <input type="hidden" name="redirect_to" value="/admin/fraud" />
                      <Button type="submit">{t(locale, "agents.approve")}</Button>
                    </form>
                    <form action={decideProposalAction}>
                      <input type="hidden" name="proposal_id" value={proposal.id} />
                      <input type="hidden" name="decision" value="reject" />
                      <input type="hidden" name="redirect_to" value="/admin/fraud" />
                      <Button type="submit" variant="ghost">
                        {t(locale, "agents.reject")}
                      </Button>
                    </form>
                  </div>
                </Card>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
