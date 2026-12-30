import { describe, expect, it } from "vitest";

import {
  buildSearchQuery,
  fraudReasonKey,
  isSearchMode,
  isSearchSort,
  riskTone,
  scorePercent,
} from "@/lib/ai";

describe("intelligence helpers", () => {
  it("builds a bounded search query with safe defaults", () => {
    expect(buildSearchQuery({ q: "  laptop  " })).toBe("q=laptop&mode=hybrid&sort=relevance&limit=24");
    expect(buildSearchQuery({ q: "x", mode: "semantic", sort: "price_asc", category_id: "c1", limit: 500 })).toBe(
      "q=x&mode=semantic&sort=price_asc&category_id=c1&limit=50",
    );
    expect(buildSearchQuery({ q: "", mode: "bogus", sort: "bogus" })).toBe("mode=hybrid&sort=relevance&limit=24");
  });

  it("validates mode and sort values", () => {
    expect(isSearchMode("semantic")).toBe(true);
    expect(isSearchMode("sql")).toBe(false);
    expect(isSearchSort("newest")).toBe(true);
    expect(isSearchSort("random")).toBe(false);
  });

  it("maps reason codes to dictionary keys and scores to percentages", () => {
    expect(fraudReasonKey("order_velocity")).toBe("fraud.reason.order_velocity");
    expect(scorePercent(0.734)).toBe(73);
    expect(scorePercent(1.5)).toBe(100);
    expect(scorePercent(Number.NaN)).toBe(0);
  });

  it("assigns risk tones", () => {
    expect(riskTone("high")).toBe("danger");
    expect(riskTone("medium")).toBe("brand");
    expect(riskTone("none")).toBe("success");
    expect(riskTone("unknown")).toBe("neutral");
  });
});
