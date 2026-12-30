import Link from "next/link";
import type { ReactNode } from "react";

import { logoutAction } from "@/app/auth-actions";
import { LocaleSwitcher } from "@/components/common/LocaleSwitcher";
import { t } from "@/lib/i18n";
import { ApiError } from "@/lib/api";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";

export default async function AdminLayout({ children }: { children: ReactNode }) {
  const locale = await getLocale();
  await requireCapability("admin.user.read");

  // Admin capabilities need MFA. Probe one endpoint to render the hint instead of broken pages.
  let mfaMissing = false;
  try {
    await authedFetch("/api/v1/admin/users?limit=1");
  } catch (error) {
    if (error instanceof ApiError && error.code === "mfa_required") mfaMissing = true;
  }

  return (
    <div className="min-h-screen">
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-3 px-4 py-3">
          <Link href="/admin" className="font-bold text-brand">
            {t(locale, "nav.admin")}
          </Link>
          <nav className="flex flex-wrap items-center gap-3 text-sm">
            <Link href="/admin" className="hover:underline">
              {t(locale, "admin.overview")}
            </Link>
            <Link href="/admin/users" className="hover:underline">
              {t(locale, "admin.users")}
            </Link>
            <Link href="/admin/stores" className="hover:underline">
              {t(locale, "admin.stores")}
            </Link>
            <Link href="/admin/categories" className="hover:underline">
              {t(locale, "admin.categories")}
            </Link>
            <Link href="/admin/orders" className="hover:underline">
              {t(locale, "admin.orders")}
            </Link>
            <Link href="/admin/refunds" className="hover:underline">
              {t(locale, "admin.refunds")}
            </Link>
            <Link href="/admin/commissions" className="hover:underline">
              {t(locale, "admin.commissions")}
            </Link>
            <Link href="/admin/reports" className="hover:underline">
              {t(locale, "admin.reports")}
            </Link>
            <Link href="/admin/security" className="hover:underline">
              {t(locale, "admin.security")}
            </Link>
            <Link href="/admin/fraud" className="hover:underline">
              {t(locale, "fraud.title")}
            </Link>
            <Link href="/admin/models" className="hover:underline">
              {t(locale, "admin.models")}
            </Link>
            <Link href="/admin/products" className="hover:underline">
              {t(locale, "admin.products")}
            </Link>
            <Link href="/admin/settings" className="hover:underline">
              {t(locale, "admin.settings")}
            </Link>
            <Link href="/admin/audit" className="hover:underline">
              {t(locale, "admin.audit")}
            </Link>
          </nav>
          <div className="ms-auto flex items-center gap-2 text-sm">
            <LocaleSwitcher locale={locale} label={t(locale, "common.language")} />
            <form action={logoutAction}>
              <button type="submit" className="rounded-lg border border-line px-2 py-1 text-xs hover:bg-canvas">
                {t(locale, "nav.logout")}
              </button>
            </form>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-6">
        {mfaMissing ? (
          <p role="alert" className="rounded-lg border border-danger/40 bg-danger/10 p-3 text-sm text-danger">
            {t(locale, "admin.mfaRequired")}
          </p>
        ) : (
          children
        )}
      </main>
    </div>
  );
}
