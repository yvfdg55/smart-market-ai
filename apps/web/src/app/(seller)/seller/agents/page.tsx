import Link from "next/link";

import { decideProposalAction, runAgentAction } from "@/app/agent-actions";
import { Badge, Button, Card, EmptyState, ErrorBanner, PageTitle, Table } from "@/components/common/ui";
import { formatDate, formatNumber } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";
import type {
  AgentDirectory,
  AgentProposalsResponse,
  AgentRun,
  AgentRunsResponse,
} from "@/lib/types";

interface SearchParams {
  run?: string;
  error?: string;
  decided?: string;
}

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function statusTone(status: string): "neutral" | "brand" | "success" | "danger" {
  if (status === "completed" || status === "approved") return "success";
  if (status === "refused" || status === "rejected" || status === "failed") return "danger";
  if (status === "pending") return "brand";
  return "neutral";
}

export default async function SellerAgentsPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  await requireCapability("seller.analytics.read");

  const [directory, runs, proposals] = await Promise.all([
    authedFetch<AgentDirectory>("/api/v1/ai/agents"),
    authedFetch<AgentRunsResponse>("/api/v1/ai/agents/runs?limit=10"),
    authedFetch<AgentProposalsResponse>("/api/v1/ai/agents/proposals?limit=30"),
  ]);

  const sellerAgents = directory.agents.filter((entry) => entry.capability === "seller.analytics.read");
  const requestedRunId = query.run && UUID_PATTERN.test(query.run) ? query.run : null;
  const selectedRunId = requestedRunId ?? runs.runs[0]?.id ?? null;
  let selectedRun: AgentRun | null = null;
  if (selectedRunId) {
    try {
      selectedRun = await authedFetch<AgentRun>(`/api/v1/ai/agents/runs/${selectedRunId}`);
    } catch {
      selectedRun = null;
    }
  }

  const pending = proposals.proposals.filter((proposal) => proposal.status === "pending");
  const decided = proposals.proposals.filter((proposal) => proposal.status !== "pending").slice(0, 10);

  return (
    <div className="flex flex-col gap-6">
      <PageTitle>{t(locale, "agents.title")}</PageTitle>
      <p className="text-sm text-muted">{t(locale, "agents.intro")}</p>

      {query.decided ? (
        <p role="status" className="rounded-lg border border-success/40 bg-success/10 p-3 text-sm text-success">
          {t(locale, "agents.decisionSaved")}
        </p>
      ) : null}
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      <Card>
        <h2 className="mb-2 font-semibold">{t(locale, "agents.runTitle")}</h2>
        <form action={runAgentAction} className="flex flex-wrap items-end gap-3">
          <input type="hidden" name="redirect_to" value="/seller/agents" />
          <div className="flex flex-col gap-1">
            <label htmlFor="agent" className="text-sm font-medium">
              {t(locale, "agents.agentLabel")}
            </label>
            <select
              id="agent"
              name="agent"
              defaultValue="seller_intelligence"
              className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
            >
              {sellerAgents.map((entry) => (
                <option key={entry.agent} value={entry.agent}>
                  {locale === "ar" ? entry.title_ar : entry.title_en}
                </option>
              ))}
            </select>
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="task" className="text-sm font-medium">
              {t(locale, "agents.taskLabel")}
            </label>
            <input
              id="task"
              name="task"
              maxLength={2000}
              placeholder={t(locale, "agents.taskPlaceholder")}
              className="min-w-64 rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
            />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" name="propose" value="1" defaultChecked />
            {t(locale, "agents.proposeLabel")}
          </label>
          <Button type="submit">{t(locale, "agents.runSubmit")}</Button>
        </form>
        <p className="mt-2 text-xs text-muted">{t(locale, "agents.allowlistNote")}</p>
      </Card>

      {selectedRun ? (
        <Card>
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <h2 className="font-semibold">{t(locale, "agents.lastResult")}</h2>
            <Badge tone="brand">
              {t(locale, `agents.agent.${selectedRun.agent}`)}
            </Badge>
            <Badge tone={statusTone(selectedRun.status)}>
              {t(locale, `agents.status.${selectedRun.status}`)}
            </Badge>
            {selectedRun.flags?.injection_detected ? (
              <Badge tone="danger">{t(locale, "agents.injectionFlag")}</Badge>
            ) : null}
            <span className="text-xs text-muted">
              {t(locale, "agents.duration", { ms: formatNumber(selectedRun.duration_ms, locale) })} ·{" "}
              {formatDate(selectedRun.created_at ?? "", locale)}
            </span>
          </div>
          {selectedRun.task ? (
            <p className="mb-2 text-sm">
              <span className="text-muted">{t(locale, "agents.taskLabel")}: </span>
              {selectedRun.task}
            </p>
          ) : null}
          <div className="mb-3 flex flex-wrap gap-1 text-xs">
            {(Array.isArray(selectedRun.provenance?.tools_used) ? (selectedRun.provenance.tools_used as string[]) : []).map(
              (tool) => (
                <Badge key={tool}>{tool}</Badge>
              ),
            )}
          </div>
          <details>
            <summary className="cursor-pointer text-sm font-medium">{t(locale, "agents.resultData")}</summary>
            <pre dir="ltr" className="mt-2 max-h-72 overflow-auto rounded-lg border border-line bg-canvas p-3 text-xs">
              {JSON.stringify(selectedRun.result, null, 2)}
            </pre>
          </details>
          <h3 className="mb-2 mt-4 font-semibold">{t(locale, "agents.traceTitle")}</h3>
          <Table
            head={[
              "#",
              t(locale, "agents.node"),
              t(locale, "agents.tool"),
              t(locale, "agents.effect"),
              t(locale, "common.status"),
              t(locale, "agents.latency"),
            ]}
          >
            {selectedRun.steps.map((step) => (
              <tr key={step.index} className="border-b border-line">
                <td className="px-2 py-1">{step.index}</td>
                <td className="px-2 py-1">{step.node}</td>
                <td className="px-2 py-1 font-mono text-xs">{step.tool ?? "—"}</td>
                <td className="px-2 py-1 text-muted">{step.effect ?? "—"}</td>
                <td className="px-2 py-1">
                  <Badge tone={step.status === "ok" ? "success" : "danger"}>{step.status}</Badge>
                </td>
                <td className="px-2 py-1 whitespace-nowrap">{step.latency_ms}ms</td>
              </tr>
            ))}
          </Table>
        </Card>
      ) : (
        <Card>
          <EmptyState>{t(locale, "agents.noRuns")}</EmptyState>
        </Card>
      )}

      <Card>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <h2 className="font-semibold">{t(locale, "agents.proposalsTitle")}</h2>
          <span className="text-xs text-muted">{t(locale, "agents.approvalNote")}</span>
        </div>
        {pending.length === 0 ? (
          <EmptyState>{t(locale, "agents.noPendingProposals")}</EmptyState>
        ) : (
          <ul className="flex flex-col gap-2">
            {pending.map((proposal) => (
              <li key={proposal.id}>
                <Card className="bg-canvas">
                  <div className="flex flex-wrap items-center gap-2">
                    <strong className="text-sm">{proposal.title}</strong>
                    <Badge tone="brand">{t(locale, `agents.proposalKind.${proposal.kind}`)}</Badge>
                    <Badge>{t(locale, `agents.agent.${proposal.agent}`)}</Badge>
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
                      <input type="hidden" name="redirect_to" value="/seller/agents" />
                      <Button type="submit">{t(locale, "agents.approve")}</Button>
                    </form>
                    <form action={decideProposalAction}>
                      <input type="hidden" name="proposal_id" value={proposal.id} />
                      <input type="hidden" name="decision" value="reject" />
                      <input type="hidden" name="redirect_to" value="/seller/agents" />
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
        {decided.length > 0 ? (
          <div className="mt-4">
            <h3 className="mb-2 text-sm font-semibold">{t(locale, "agents.decidedTitle")}</h3>
            <Table head={[t(locale, "agents.proposal"), t(locale, "common.status"), t(locale, "agents.decidedAt")]}>
              {decided.map((proposal) => (
                <tr key={proposal.id} className="border-b border-line">
                  <td className="px-2 py-1">{proposal.title}</td>
                  <td className="px-2 py-1">
                    <Badge tone={statusTone(proposal.status)}>
                      {t(locale, `agents.status.${proposal.status}`)}
                    </Badge>
                  </td>
                  <td className="px-2 py-1 whitespace-nowrap">
                    {proposal.decided_at ? formatDate(proposal.decided_at, locale) : "—"}
                  </td>
                </tr>
              ))}
            </Table>
          </div>
        ) : null}
      </Card>

      <p className="text-xs text-muted">
        <Link href="/seller/insights" className="underline">
          {t(locale, "insights.title")}
        </Link>
      </p>
    </div>
  );
}
