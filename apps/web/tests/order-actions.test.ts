import { beforeEach, describe, expect, it, vi } from "vitest";

const { authedFetch } = vi.hoisted(() => ({ authedFetch: vi.fn(async () => ({})) }));

vi.mock("@/lib/session", () => ({ authedFetch }));
vi.mock("next/cache", () => ({ revalidatePath: vi.fn() }));
vi.mock("next/navigation", () => ({
  redirect: vi.fn((url: string) => {
    throw new Error(`redirect:${url}`);
  }),
}));

import { cancelOrderAction, payOrderAction, requestReturnAction } from "@/app/order-actions";

function form(fields: Record<string, string>): FormData {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.set(key, value);
  return data;
}

describe("order actions", () => {
  beforeEach(() => {
    authedFetch.mockClear();
  });

  it("uses the server-owned stable payment idempotency key", async () => {
    await payOrderAction(form({ order_id: "order-1", idempotency_key: "ephemeral-client-key" }));

    expect(authedFetch).toHaveBeenCalledWith("/api/v1/orders/order-1/pay", { method: "POST" });
  });

  it("posts to the cancel endpoint", async () => {
    await cancelOrderAction(form({ order_id: "order-1" }));

    expect(authedFetch).toHaveBeenCalledWith("/api/v1/orders/order-1/cancel", { method: "POST" });
  });

  it("sends the return quantity for partial returns", async () => {
    await requestReturnAction(
      form({ item_id: "item-1", order_id: "order-1", reason: "damaged", quantity: "2" }),
    );

    expect(authedFetch).toHaveBeenCalledWith("/api/v1/orders/items/item-1/returns", {
      method: "POST",
      body: { reason: "damaged", quantity: 2 },
    });
  });

  it("omits the quantity for full-line returns", async () => {
    await requestReturnAction(form({ item_id: "item-1", order_id: "order-1", reason: "damaged" }));

    expect(authedFetch).toHaveBeenCalledWith("/api/v1/orders/items/item-1/returns", {
      method: "POST",
      body: { reason: "damaged" },
    });
  });
});
