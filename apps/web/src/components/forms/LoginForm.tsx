"use client";

import { useActionState } from "react";

import { loginAction, mfaLoginAction, type AuthFormState } from "@/app/auth-actions";
import { Button, Card, ErrorBanner, Field } from "@/components/common/ui";
import { t, type Locale } from "@/lib/i18n";

export function LoginForm({ locale }: { locale: Locale }) {
  const [state, formAction, pending] = useActionState<AuthFormState, FormData>(loginAction, {});
  const [mfaState, mfaFormAction, mfaPending] = useActionState<AuthFormState, FormData>(mfaLoginAction, {});

  const error = state?.error ?? mfaState?.error;
  const challenge = state?.mfaChallenge ?? mfaState?.mfaChallenge;

  return (
    <Card className="mx-auto max-w-sm">
      {error ? <ErrorBanner>{error === "rate_limited" ? t(locale, "common.error") : t(locale, "auth.invalid")}</ErrorBanner> : null}
      {challenge ? (
        <form action={mfaFormAction} className="mt-4 flex flex-col gap-3">
          <h2 className="font-semibold">{t(locale, "auth.mfaTitle")}</h2>
          <input type="hidden" name="challenge" value={challenge} />
          <Field label={t(locale, "auth.mfaCode")} name="code" inputMode="numeric" autoComplete="one-time-code" required />
          <Button type="submit" disabled={mfaPending}>
            {t(locale, "auth.mfaSubmit")}
          </Button>
        </form>
      ) : (
        <form action={formAction} className="flex flex-col gap-3">
          <Field label={t(locale, "common.email")} name="email" type="email" autoComplete="email" required />
          <Field label={t(locale, "common.password")} name="password" type="password" autoComplete="current-password" required />
          <Button type="submit" disabled={pending}>
            {t(locale, "auth.loginTitle")}
          </Button>
        </form>
      )}
    </Card>
  );
}
