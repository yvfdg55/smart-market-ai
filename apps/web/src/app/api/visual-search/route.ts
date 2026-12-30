import { NextResponse, type NextRequest } from "next/server";

import { API_BASE } from "@/lib/api";
import { getSession } from "@/lib/session";

const MAX_BYTES = 2 * 1024 * 1024;

/**
 * Server-side proxy for `/api/v1/ai/visual-search`.
 * The uploaded image is forwarded once and never stored by the browser proxy
 * or by the API; the session cookie and CSRF token stay on the server.
 */
export async function POST(request: NextRequest): Promise<NextResponse> {
  const session = await getSession();
  if (!session) {
    return NextResponse.json({ error: { code: "unauthenticated" } }, { status: 401 });
  }

  let incoming: FormData;
  try {
    incoming = await request.formData();
  } catch {
    return NextResponse.json({ error: { code: "invalid_form" } }, { status: 422 });
  }
  const file = incoming.get("file");
  if (!(file instanceof File)) {
    return NextResponse.json({ error: { code: "file_required" } }, { status: 422 });
  }
  if (file.size === 0) {
    return NextResponse.json({ error: { code: "empty_file" } }, { status: 422 });
  }
  if (file.size > MAX_BYTES) {
    return NextResponse.json({ error: { code: "file_too_large" } }, { status: 413 });
  }

  const forwarded = new FormData();
  forwarded.append("file", file, file.name || "query.png");

  let upstream: Response;
  try {
    upstream = await fetch(`${API_BASE}/api/v1/ai/visual-search`, {
      method: "POST",
      headers: { Cookie: session.cookie, "X-CSRF-Token": session.me.csrf_token },
      body: forwarded,
      cache: "no-store",
    });
  } catch {
    return NextResponse.json({ error: { code: "network_error" } }, { status: 502 });
  }

  const raw = await upstream.text();
  let data: unknown = null;
  if (raw) {
    try {
      data = JSON.parse(raw);
    } catch {
      data = null;
    }
  }
  return NextResponse.json(data ?? { error: { code: "error" } }, { status: upstream.status });
}
