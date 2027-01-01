import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { ApiError, apiFetch } from "./api";
import type { Me } from "./types";

export const SESSION_COOKIE = "sma_session";

export interface Session {
  cookie: string;
  me: Me;
}

export async function getSessionCookie(): Promise<string | undefined> {
  const store = await cookies();
  return store.get(SESSION_COOKIE)?.value;
}

/** Resolve the signed-in session on the server (no cookie -> null). */
export async function getSession(): Promise<Session | null> {
  const token = await getSessionCookie();
  if (!token) return null;
  const cookie = `${SESSION_COOKIE}=${token}`;
  try {
    const me = await apiFetch<Me>("/api/v1/auth/me", { cookie });
    return { cookie, me };
  } catch {
    return null;
  }
}

export async function requireSession(): Promise<Session> {
  const session = await getSession();
  if (!session) redirect("/login");
  return session;
}

/** Guard a route group by capability; forbidden redirects to /forbidden. */
export async function requireCapability(capability: string): Promise<Session> {
  const session = await requireSession();
  if (!session.me.capabilities.includes(capability)) redirect("/forbidden");
  return session;
}

/** Auth-aware fetch that carries the session cookie and CSRF token. */
export async function authedFetch<T>(
  path: string,
  options: {
    method?: "GET" | "POST" | "PATCH" | "DELETE";
    body?: unknown;
    headers?: Record<string, string>;
  } = {},
): Promise<T> {
  const session = await getSession();
  if (!session) throw new ApiError(401, "unauthenticated", "Not signed in");
  return apiFetch<T>(path, { ...options, cookie: session.cookie, csrf: session.me.csrf_token });
}
