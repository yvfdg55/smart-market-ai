import { afterEach, describe, expect, it, vi } from "vitest";

import { apiFetch } from "@/lib/api";

describe("server-side API client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("forwards idempotency headers while keeping session and CSRF headers authoritative", async () => {
    const fetchMock = vi.fn(
      async (_input: RequestInfo | URL, _init?: RequestInit) =>
        new Response(JSON.stringify({ id: "order-1" }), { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await apiFetch<{ id: string }>("/api/v1/orders/checkout", {
      method: "POST",
      body: { shipping: {} },
      cookie: "sma_session=session-token",
      csrf: "csrf-token",
      headers: {
        "Idempotency-Key": "cc0a34e7-77b0-4e5e-88c3-318badce528e",
        Cookie: "attacker-cookie",
        "X-CSRF-Token": "attacker-csrf",
      },
    });

    const request = fetchMock.mock.calls[0]?.[1] as RequestInit | undefined;
    const headers = request?.headers as Record<string, string>;
    expect(headers["Idempotency-Key"]).toBe("cc0a34e7-77b0-4e5e-88c3-318badce528e");
    expect(headers.Cookie).toBe("sma_session=session-token");
    expect(headers["X-CSRF-Token"]).toBe("csrf-token");
  });
});
