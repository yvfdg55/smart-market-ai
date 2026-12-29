import type { Locale } from "./i18n";

const INTL_LOCALE: Record<Locale, string> = { ar: "ar-EG", en: "en-EG" };

/** Format an integer amount in minor units (piasters) as local currency. */
export function formatMoney(cents: number, currency: string, locale: Locale): string {
  const amount = cents / 100;
  try {
    return new Intl.NumberFormat(INTL_LOCALE[locale], {
      style: "currency",
      currency,
      maximumFractionDigits: 2,
    }).format(amount);
  } catch {
    return `${amount.toFixed(2)} ${currency}`;
  }
}

export function formatDate(value: string, locale: Locale): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(INTL_LOCALE[locale], { dateStyle: "medium", timeStyle: "short" }).format(date);
}

export function formatNumber(value: number, locale: Locale): string {
  return new Intl.NumberFormat(INTL_LOCALE[locale]).format(value);
}
