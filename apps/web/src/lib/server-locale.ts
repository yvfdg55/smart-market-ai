import { cookies } from "next/headers";

import { DEFAULT_LOCALE, LOCALE_COOKIE, isLocale, type Locale } from "./i18n";

/** Current locale from the cookie (Arabic by default). */
export async function getLocale(): Promise<Locale> {
  const store = await cookies();
  const value = store.get(LOCALE_COOKIE)?.value;
  return isLocale(value) ? value : DEFAULT_LOCALE;
}

/** Pick the localized field of a bilingual record. */
export function localized(locale: Locale, ar: string, en: string): string {
  return locale === "ar" ? ar : en;
}
