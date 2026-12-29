import Link from "next/link";

import { LoginForm } from "@/components/forms/LoginForm";
import { PageTitle } from "@/components/common/ui";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";

export default async function LoginPage() {
  const locale = await getLocale();
  return (
    <main className="mx-auto max-w-md px-4 py-12">
      <PageTitle>{t(locale, "auth.loginTitle")}</PageTitle>
      <LoginForm locale={locale} />
      <p className="mt-4 text-center text-sm text-muted">
        {t(locale, "auth.noAccount")}{" "}
        <Link href="/register" className="text-brand underline">
          {t(locale, "nav.register")}
        </Link>
      </p>
    </main>
  );
}
