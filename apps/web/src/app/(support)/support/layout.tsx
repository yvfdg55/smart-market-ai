import Link from "next/link";
import type { ReactNode } from "react";

import { logoutAction } from "@/app/auth-actions";
import { LocaleSwitcher } from "@/components/common/LocaleSwitcher";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { requireCapability } from "@/lib/session";

export default async function SupportLayout({ children }: { children: ReactNode }) {
  const locale = await getLocale();
  await requireCapability("support.ticket.manage");

  return (
    <div className="min-h-screen">
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-3 px-4 py-3">
          <Link href="/support" className="font-bold text-brand">
            {t(locale, "support.title")}
          </Link>
          <nav className="flex flex-wrap items-center gap-3 text-sm">
            <Link href="/support" className="hover:underline">
              {t(locale, "support.tickets")}
            </Link>
            <Link href="/customer" className="hover:underline">
              {t(locale, "nav.home")}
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
      <main className="mx-auto max-w-5xl px-4 py-6">{children}</main>
    </div>
  );
}
