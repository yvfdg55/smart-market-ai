import Link from "next/link";
import type { ReactNode } from "react";

import { logoutAction } from "@/app/auth-actions";
import { LocaleSwitcher } from "@/components/common/LocaleSwitcher";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { requireCapability } from "@/lib/session";

export default async function SellerLayout({ children }: { children: ReactNode }) {
  const locale = await getLocale();
  await requireCapability("seller.store.read");

  return (
    <div className="min-h-screen">
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-3 px-4 py-3">
          <Link href="/seller" className="font-bold text-brand">
            {t(locale, "nav.seller")}
          </Link>
          <nav className="flex flex-wrap items-center gap-3 text-sm">
            <Link href="/seller" className="hover:underline">
              {t(locale, "seller.overview")}
            </Link>
            <Link href="/seller/products" className="hover:underline">
              {t(locale, "seller.products")}
            </Link>
            <Link href="/seller/orders" className="hover:underline">
              {t(locale, "seller.orders")}
            </Link>
            <Link href="/seller/transactions" className="hover:underline">
              {t(locale, "seller.transactions")}
            </Link>
            <Link href="/seller/analytics" className="hover:underline">
              {t(locale, "seller.analytics")}
            </Link>
            <Link href="/seller/insights" className="hover:underline">
              {t(locale, "insights.title")}
            </Link>
            <Link href="/seller/agents" className="hover:underline">
              {t(locale, "agents.title")}
            </Link>
            <Link href="/seller/questions" className="hover:underline">
              {t(locale, "seller.questions")}
            </Link>
            <Link href="/seller/store" className="hover:underline">
              {t(locale, "seller.storeProfile")}
            </Link>
            <Link href="/seller/inventory" className="hover:underline">
              {t(locale, "seller.inventory")}
            </Link>
            <Link href="/seller/reviews" className="hover:underline">
              {t(locale, "seller.reviews")}
            </Link>
            <Link href="/seller/notifications" className="hover:underline">
              {t(locale, "seller.notifications")}
            </Link>
            <Link href="/customer" className="hover:underline">
              {t(locale, "nav.store")}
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
      <main className="mx-auto max-w-6xl px-4 py-6">{children}</main>
    </div>
  );
}
