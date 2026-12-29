import { describe, expect, it } from "vitest";

import { DEFAULT_LOCALE, dictionaryKeys, dirOf, isLocale, t } from "@/lib/i18n";

describe("i18n", () => {
  it("keeps the Arabic and English dictionaries in sync", () => {
    const ar = new Set(dictionaryKeys("ar"));
    const en = new Set(dictionaryKeys("en"));
    expect([...ar].filter((key) => !en.has(key))).toEqual([]);
    expect([...en].filter((key) => !ar.has(key))).toEqual([]);
  });

  it("falls back to Arabic and then to the key itself", () => {
    expect(DEFAULT_LOCALE).toBe("ar");
    expect(t("ar", "nav.home")).toBe("الرئيسية");
    expect(t("en", "nav.home")).toBe("Home");
    expect(t("en", "missing.key")).toBe("missing.key");
  });

  it("interpolates variables", () => {
    expect(t("en", "catalog.stock", { count: 7 })).toContain("7");
    expect(t("ar", "catalog.stock", { count: 7 })).toContain("7");
  });

  it("maps locales to direction and validates values", () => {
    expect(dirOf("ar")).toBe("rtl");
    expect(dirOf("en")).toBe("ltr");
    expect(isLocale("ar")).toBe(true);
    expect(isLocale("fr")).toBe(false);
    expect(isLocale(undefined)).toBe(false);
  });
});
