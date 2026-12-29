"use client";

import { useActionState } from "react";

import { registerAction, type AuthFormState } from "@/app/auth-actions";
import { Button, Card, ErrorBanner, Field } from "@/components/common/ui";
import { t, type Locale } from "@/lib/i18n";

const ERROR_KEY: Record<string, string> = {
  email_taken: "auth.emailTaken",
  weak_password: "auth.weakPassword",
};

export function RegisterForm({ locale }: { locale: Locale }) {
  const [state, formAction, pending] = useActionState<AuthFormState, FormData>(registerAction, {});
  return (
    <Card className="mx-auto max-w-sm">
      <form action={formAction} className="flex flex-col gap-3">
        <Field label={t(locale, "common.fullName")} name="full_name" autoComplete="name" required />
        <Field label={t(locale, "common.email")} name="email" type="email" autoComplete="email" required />
        <Field label={t(locale, "common.password")} name="password" type="password" autoComplete="new-password" required minLength={10} />
        <div className="flex flex-col gap-1">
          <label htmlFor="field-role" className="text-sm font-medium">
            {t(locale, "auth.accountType")}
          </label>
          <select id="field-role" name="role" className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm" defaultValue="CUSTOMER">
            <option value="CUSTOMER">{t(locale, "auth.customer")}</option>
            <option value="SELLER">{t(locale, "auth.seller")}</option>
          </select>
        </div>
        {state?.error ? (
          <ErrorBanner>{t(locale, ERROR_KEY[state.error] ?? "common.error")}</ErrorBanner>
        ) : null}
        <Button type="submit" disabled={pending}>
          {t(locale, "auth.registerTitle")}
        </Button>
      </form>
    </Card>
  );
}
