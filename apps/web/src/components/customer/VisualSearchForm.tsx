"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { scorePercent } from "@/lib/ai";
import { formatMoney } from "@/lib/format";
import { t, type Locale } from "@/lib/i18n";
import type { VisualSearchItem } from "@/lib/types";

interface VisualSearchPayload {
  result?: { model?: string; items?: VisualSearchItem[]; stored_upload?: boolean };
  error?: { code?: string };
}

export function VisualSearchForm({ locale }: { locale: Locale }) {
  const [items, setItems] = useState<VisualSearchItem[] | null>(null);
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const body = new FormData(form);
    setLoading(true);
    setError(false);
    setItems(null);
    try {
      const response = await fetch("/api/visual-search", { method: "POST", body });
      const payload = (await response.json()) as VisualSearchPayload;
      if (!response.ok) {
        setError(true);
        return;
      }
      setItems(payload.result?.items ?? []);
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-2">
        <div className="flex flex-col gap-1">
          <label htmlFor="visual-query" className="text-sm font-medium">
            {t(locale, "ai.visualLabel")}
          </label>
          <input
            id="visual-query"
            name="file"
            type="file"
            accept="image/png,image/jpeg,image/webp"
            required
            className="text-sm"
          />
        </div>
        <button
          type="submit"
          disabled={loading}
          className="rounded-lg bg-brand px-4 py-2 text-sm text-white disabled:opacity-50"
        >
          {loading ? t(locale, "ai.visualSearching") : t(locale, "ai.visualSearch")}
        </button>
      </form>

      {error ? (
        <p role="alert" className="rounded-lg border border-danger/40 bg-danger/10 p-3 text-sm text-danger">
          {t(locale, "ai.visualError")}
        </p>
      ) : null}

      {items && items.length === 0 ? (
        <p className="text-sm text-muted">{t(locale, "ai.visualNoResults")}</p>
      ) : null}

      {items && items.length > 0 ? (
        <ul className="flex flex-col gap-2">
          {items.map((item) => (
            <li key={item.id}>
              <Link
                href={`/customer/products/${item.id}`}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-surface p-3 text-sm hover:border-brand"
              >
                <span className="font-medium">{locale === "ar" ? item.name_ar : item.name_en}</span>
                <span className="text-muted">{formatMoney(item.price_cents, item.currency, locale)}</span>
                <span className="text-xs text-brand">
                  {t(locale, "ai.visualSimilarity", { percent: scorePercent(item.similarity) })}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
