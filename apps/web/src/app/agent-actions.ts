"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { authedFetch } from "@/lib/session";
import type { AgentRun } from "@/lib/types";

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function safeRedirectPath(value: unknown, fallback: string): string {
  const text = String(value ?? "");
  if (text.startsWith("/") && !text.startsWith("//") && !text.includes("\\")) return text;
  return fallback;
}

/** Run one allowlisted agent; the result is shown on the page via ?run=<id>. */
export async function runAgentAction(formData: FormData): Promise<void> {
  const agent = String(formData.get("agent") ?? "").trim();
  const task = String(formData.get("task") ?? "").trim().slice(0, 2000);
  const propose = String(formData.get("propose") ?? "") === "1";
  const redirectTo = safeRedirectPath(formData.get("redirect_to"), "/seller/agents");
  if (!agent) redirect(`${redirectTo}?error=invalid`);

  let runId = "";
  try {
    const run = await authedFetch<AgentRun>("/api/v1/ai/agents/run", {
      method: "POST",
      body: { agent, task, params: propose ? { propose: true } : {} },
    });
    runId = run.id;
  } catch {
    redirect(`${redirectTo}?error=agent`);
  }
  revalidatePath(redirectTo);
  redirect(`${redirectTo}?run=${encodeURIComponent(runId)}`);
}

/** Approve or reject one agent proposal; the human decision is recorded by the API. */
export async function decideProposalAction(formData: FormData): Promise<void> {
  const proposalId = String(formData.get("proposal_id") ?? "");
  const decision = String(formData.get("decision") ?? "") === "approve" ? "approve" : "reject";
  const redirectTo = safeRedirectPath(formData.get("redirect_to"), "/seller/agents");
  if (!UUID_PATTERN.test(proposalId)) redirect(`${redirectTo}?error=invalid`);

  try {
    await authedFetch(`/api/v1/ai/agents/proposals/${proposalId}/decision`, {
      method: "POST",
      body: { decision },
    });
  } catch {
    redirect(`${redirectTo}?error=proposal`);
  }
  revalidatePath(redirectTo);
  redirect(`${redirectTo}?decided=1`);
}
