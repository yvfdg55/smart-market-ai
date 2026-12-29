"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { authedFetch } from "@/lib/session";

export async function createTicketAction(formData: FormData): Promise<void> {
  const subject = String(formData.get("subject") ?? "").trim();
  const body = String(formData.get("body") ?? "").trim();
  let ticketId = "";
  try {
    const ticket = await authedFetch<{ id: string }>("/api/v1/support/tickets", {
      method: "POST",
      body: { subject, body },
    });
    ticketId = ticket.id;
  } catch {
    redirect("/customer/support?error=1");
  }
  redirect(`/customer/support/${ticketId}`);
}

export async function replyTicketAction(formData: FormData): Promise<void> {
  const ticketId = String(formData.get("ticket_id") ?? "");
  const body = String(formData.get("body") ?? "").trim();
  const isInternal = String(formData.get("is_internal") ?? "") === "1";
  const next = String(formData.get("next") ?? "/customer/support");
  try {
    await authedFetch(`/api/v1/support/tickets/${ticketId}/messages`, {
      method: "POST",
      body: { body, is_internal: isInternal },
    });
  } catch {
    redirect(`${next}?error=1`);
  }
  revalidatePath(next);
}

export async function updateTicketAction(formData: FormData): Promise<void> {
  const ticketId = String(formData.get("ticket_id") ?? "");
  const next = String(formData.get("next") ?? "/support");
  const payload: Record<string, unknown> = {};
  const status = String(formData.get("status") ?? "");
  if (status) payload.status = status;
  if (String(formData.get("assign_to_me") ?? "") === "1") payload.assign_to_me = true;
  try {
    await authedFetch(`/api/v1/support/tickets/${ticketId}`, { method: "PATCH", body: payload });
  } catch {
    redirect(`${next}?error=1`);
  }
  revalidatePath(next);
}
