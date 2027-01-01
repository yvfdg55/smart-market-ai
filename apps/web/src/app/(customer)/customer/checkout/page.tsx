import { randomUUID } from "node:crypto";

import { checkoutAction } from "@/app/cart-actions";
import { Button, Card, ErrorBanner, Field, PageTitle } from "@/components/common/ui";
import { formatMoney } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireSession } from "@/lib/session";
import type { Cart } from "@/lib/types";

interface SearchParams {
  error?: string;
  key?: string;
}

export default async function CheckoutPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  const idempotencyKey = query.key && /^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/i.test(query.key)
    ? query.key
    : randomUUID();
  await requireSession();
  const cart = await authedFetch<Cart>("/api/v1/cart");

  return (
    <div className="mx-auto max-w-xl">
      <PageTitle>{t(locale, "checkout.title")}</PageTitle>
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      <Card>
        <p className="mb-3 text-sm text-muted">
          {t(locale, "cart.subtotal")}: {formatMoney(cart.subtotal_cents, cart.currency, locale)}
        </p>
        <form action={checkoutAction} className="flex flex-col gap-3">
          <input type="hidden" name="idempotency_key" value={idempotencyKey} />
          <h2 className="font-semibold">{t(locale, "checkout.shipping")}</h2>
          <Field label={t(locale, "checkout.name")} name="name" autoComplete="name" required />
          <Field label={t(locale, "checkout.phone")} name="phone" autoComplete="tel" required />
          <Field label={t(locale, "checkout.address")} name="address" autoComplete="street-address" required />
          <Field label={t(locale, "checkout.city")} name="city" autoComplete="address-level2" required />
          <Field label={t(locale, "checkout.notes")} name="notes" />
          <Button type="submit" disabled={cart.items.length === 0}>
            {t(locale, "checkout.placeOrder")}
          </Button>
        </form>
      </Card>
    </div>
  );
}
