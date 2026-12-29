"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { API_BASE } from "@/lib/api";
import { SESSION_COOKIE } from "@/lib/session";

export interface AuthFormState {
  error?: string;
  mfaChallenge?: string;
}

function homeFor(capabilities: string[]): string {
  if (capabilities.includes("seller.store.read")) return "/seller";
  if (capabilities.includes("admin.user.read")) return "/admin";
  if (capabilities.includes("support.ticket.manage")) return "/support";
  return "/customer";
}

async function forwardSessionCookie(response: Response): Promise<boolean> {
  const store = await cookies();
  const values = response.headers.getSetCookie?.() ?? [];
  for (const raw of values) {
    const pair = raw.split(";")[0];
    const index = pair.indexOf("=");
    if (index < 0) continue;
    const name = pair.slice(0, index).trim();
    const value = pair.slice(index + 1);
    if (name === SESSION_COOKIE && value) {
      store.set({
        name,
        value,
        httpOnly: true,
        sameSite: "lax",
        secure: process.env.NODE_ENV === "production",
        path: "/",
        maxAge: 12 * 3600,
      });
      return true;
    }
  }
  return false;
}

export async function loginAction(_prev: AuthFormState, formData: FormData): Promise<AuthFormState> {
  const email = String(formData.get("email") ?? "").trim();
  const password = String(formData.get("password") ?? "");

  let response: Response;
  try {
    response = await fetch(`${API_BASE}/api/v1/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
      cache: "no-store",
    });
  } catch {
    return { error: "network_error" };
  }

  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    return { error: payload?.error?.code ?? "invalid_credentials" };
  }
  if (payload?.mfa_required) {
    return { mfaChallenge: String(payload.challenge ?? "") };
  }
  await forwardSessionCookie(response);
  redirect(homeFor(payload?.capabilities ?? []));
}

export async function mfaLoginAction(_prev: AuthFormState, formData: FormData): Promise<AuthFormState> {
  const challenge = String(formData.get("challenge") ?? "");
  const code = String(formData.get("code") ?? "");
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/api/v1/auth/login/mfa`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ challenge, code }),
      cache: "no-store",
    });
  } catch {
    return { error: "network_error" };
  }
  const payload = await response.json().catch(() => null);
  if (!response.ok) return { error: payload?.error?.code ?? "invalid_code", mfaChallenge: challenge };
  await forwardSessionCookie(response);
  redirect(homeFor(payload?.capabilities ?? []));
}

export async function registerAction(_prev: AuthFormState, formData: FormData): Promise<AuthFormState> {
  const email = String(formData.get("email") ?? "").trim();
  const password = String(formData.get("password") ?? "");
  const fullName = String(formData.get("full_name") ?? "").trim();
  const role = String(formData.get("role") ?? "CUSTOMER");

  let response: Response;
  try {
    response = await fetch(`${API_BASE}/api/v1/auth/register`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password, full_name: fullName, role }),
      cache: "no-store",
    });
  } catch {
    return { error: "network_error" };
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    return { error: payload?.error?.code ?? "error" };
  }

  // Sign the new account in straight away.
  let login: Response;
  try {
    login = await fetch(`${API_BASE}/api/v1/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
      cache: "no-store",
    });
  } catch {
    return { error: "network_error" };
  }
  const payload = await login.json().catch(() => null);
  if (!login.ok || payload?.mfa_required) {
    redirect("/login");
  }
  await forwardSessionCookie(login);
  redirect(homeFor(payload?.capabilities ?? []));
}

export async function logoutAction(): Promise<void> {
  const store = await cookies();
  const token = store.get(SESSION_COOKIE)?.value;
  if (token) {
    const cookie = `${SESSION_COOKIE}=${token}`;
    try {
      const meResponse = await fetch(`${API_BASE}/api/v1/auth/me`, { headers: { Cookie: cookie }, cache: "no-store" });
      if (meResponse.ok) {
        const me = (await meResponse.json()) as { csrf_token?: string };
        await fetch(`${API_BASE}/api/v1/auth/logout`, {
          method: "POST",
          headers: { Cookie: cookie, "X-CSRF-Token": me.csrf_token ?? "" },
          cache: "no-store",
        });
      }
    } catch {
      // The cookie is cleared locally either way.
    }
  }
  store.delete(SESSION_COOKIE);
  redirect("/customer");
}
