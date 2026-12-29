import Link from "next/link";

import { RegisterForm } from "@/components/forms/RegisterForm";
import { PageTitle } from "@/components/common/ui";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";

export default async function RegisterPage() {
  const locale = await getLocale();
  return (
    <main className="mx-auto max-w-md px-4 py-12">
      <PageTitle>{t(locale, "auth.registerTitle")}</PageTitle>
      <RegisterForm locale={locale} />
      <p className="mt-4 text-center text-sm text-muted">
        {t(locale, "auth.haveAccount")}{" "}
        <Link href="/login" className="text-brand underline">
          {t(locale, "nav.login")}
        </Link>
      </p>
    </main>
  );
}
