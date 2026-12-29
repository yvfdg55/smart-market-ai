import Link from "next/link";
import type { ReactNode } from "react";

import { logoutAction } from "@/app/auth-actions";
import { LocaleSwitcher } from "@/components/common/LocaleSwitcher";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { getSession } from "@/lib/session";

export default async function CustomerLayout({ children }: { children: ReactNode }) {
  const locale = await getLocale();
  const session = await getSession();
  const me = session?.me;

  return (
    <div className="min-h-screen">
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-3 px-4 py-3">
          <Link href="/customer" className="font-bold text-brand">
            {t(locale, "app.name")}
          </Link>
          <nav className="flex flex-wrap items-center gap-3 text-sm">
            <Link href="/customer" className="hover:underline">
              {t(locale, "nav.home")}
            </Link>
            <Link href="/customer/products" className="hover:underline">
              {t(locale, "nav.products")}
            </Link>
            <Link href="/customer/categories" className="hover:underline">
              {t(locale, "nav.categories")}
            </Link>
            {me ? (
              <>
                <Link href="/customer/cart" className="hover:underline">
                  {t(locale, "nav.cart")}
                </Link>
                <Link href="/customer/orders" className="hover:underline">
                  {t(locale, "nav.orders")}
                </Link>
                <Link href="/customer/notifications" className="hover:underline">
                  {t(locale, "nav.notifications")}
                </Link>
                <Link href="/customer/wishlist" className="hover:underline">
                  {t(locale, "nav.wishlist")}
                </Link>
                <Link href="/customer/addresses" className="hover:underline">
                  {t(locale, "nav.addresses")}
                </Link>
                <Link href="/customer/support" className="hover:underline">
                  {t(locale, "nav.support")}
                </Link>
                <Link href="/customer/reviews" className="hover:underline">
                  {t(locale, "nav.reviews")}
                </Link>
                <Link href="/customer/profile" className="hover:underline">
                  {t(locale, "nav.profile")}
                </Link>
                <Link href="/customer/settings" className="hover:underline">
                  {t(locale, "nav.settings")}
                </Link>
              </>
            ) : null}
            {me?.capabilities.includes("seller.store.read") ? (
              <Link href="/seller" className="hover:underline">
                {t(locale, "nav.seller")}
              </Link>
            ) : null}
            {me?.capabilities.includes("admin.user.read") ? (
              <Link href="/admin" className="hover:underline">
                {t(locale, "nav.admin")}
              </Link>
            ) : null}
            {me?.capabilities.includes("support.ticket.manage") ? (
              <Link href="/support" className="hover:underline">
                {t(locale, "support.title")}
              </Link>
            ) : null}
          </nav>
          <div className="ms-auto flex items-center gap-2 text-sm">
            <LocaleSwitcher locale={locale} label={t(locale, "common.language")} />
            {me ? (
              <form action={logoutAction}>
                <button type="submit" className="rounded-lg border border-line px-2 py-1 text-xs hover:bg-canvas">
                  {t(locale, "nav.logout")}
                </button>
              </form>
            ) : (
              <Link href="/login" className="rounded-lg border border-line px-2 py-1 text-xs hover:bg-canvas">
                {t(locale, "nav.login")}
              </Link>
            )}
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-6">{children}</main>
    </div>
  );
}
