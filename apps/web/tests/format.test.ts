import { describe, expect, it } from "vitest";

import { formatDate, formatMoney, formatNumber } from "@/lib/format";

describe("format", () => {
  it("formats piasters as local currency", () => {
    expect(formatMoney(150050, "EGP", "en")).toContain("1,500.50");
    const arabic = formatMoney(150050, "EGP", "ar");
    expect(arabic).toMatch(/[٠-٩]/);
  });

  it("falls back to a readable string for unknown currencies", () => {
    expect(formatMoney(1000, "ZZZ", "en")).toContain("10.00");
  });

  it("formats dates and numbers", () => {
    expect(formatDate("2026-12-29T10:00:00Z", "en")).toContain("2026");
    expect(formatDate("not-a-date", "en")).toBe("not-a-date");
    expect(formatNumber(1234, "en")).toBe("1,234");
  });
});
