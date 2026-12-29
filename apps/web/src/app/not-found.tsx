import Link from "next/link";

import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";

export default async function NotFound() {
  const locale = await getLocale();
  return (
    <main className="mx-auto max-w-md px-4 py-20 text-center">
      <h1 className="text-2xl font-bold">{t(locale, "notFound.title")}</h1>
      <p className="mt-2 text-muted">{t(locale, "notFound.body")}</p>
      <Link href="/customer" className="mt-6 inline-block text-brand underline">
        {t(locale, "nav.home")}
      </Link>
    </main>
  );
}
