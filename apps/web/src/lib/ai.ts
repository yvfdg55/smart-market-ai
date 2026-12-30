/** Pure helpers shared by the intelligence pages (no server-only imports). */

export const SEARCH_MODES = ["semantic", "keyword", "hybrid"] as const;
export const SEARCH_SORTS = ["relevance", "price_asc", "price_desc", "newest"] as const;

export type SearchMode = (typeof SEARCH_MODES)[number];
export type SearchSort = (typeof SEARCH_SORTS)[number];

export function isSearchMode(value: unknown): value is SearchMode {
  return typeof value === "string" && (SEARCH_MODES as readonly string[]).includes(value);
}

export function isSearchSort(value: unknown): value is SearchSort {
  return typeof value === "string" && (SEARCH_SORTS as readonly string[]).includes(value);
}

/** Build the `/search/products` query string, keeping only valid values. */
export function buildSearchQuery(params: {
  q?: string;
  mode?: string;
  sort?: string;
  category_id?: string;
  limit?: number;
}): string {
  const query = new URLSearchParams();
  const q = (params.q ?? "").trim();
  if (q) query.set("q", q.slice(0, 200));
  query.set("mode", isSearchMode(params.mode) ? params.mode : "hybrid");
  query.set("sort", isSearchSort(params.sort) ? params.sort : "relevance");
  if (params.category_id) query.set("category_id", params.category_id);
  query.set("limit", String(Math.min(Math.max(params.limit ?? 24, 1), 50)));
  return query.toString();
}

/** Translate keys for reason codes returned by the insights API. */
export function inventoryReasonKey(reason: string): string {
  return `insights.inventoryReason.${reason}`;
}

export function pricingReasonKey(reason: string): string {
  return `insights.pricingReason.${reason}`;
}

export function fraudReasonKey(reason: string): string {
  return `fraud.reason.${reason}`;
}

export function recommendationReasonKey(reason: string): string {
  return `ai.reason.${reason}`;
}

export function proposalKindKey(kind: string): string {
  return `agents.proposalKind.${kind}`;
}

/** Cosine scores are 0..1; render them as a bounded percentage. */
export function scorePercent(score: number): number {
  if (!Number.isFinite(score)) return 0;
  return Math.round(Math.min(Math.max(score, 0), 1) * 100);
}

export function riskTone(risk: string): "neutral" | "brand" | "success" | "danger" {
  if (risk === "high") return "danger";
  if (risk === "medium") return "brand";
  if (risk === "low" || risk === "none") return "success";
  return "neutral";
}
