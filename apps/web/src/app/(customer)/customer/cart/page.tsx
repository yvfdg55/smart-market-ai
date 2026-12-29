import Link from "next/link";

import { removeCartItemAction, updateCartItemAction } from "@/app/cart-actions";
import { Button, Card, EmptyState, ErrorBanner, PageTitle, Table } from "@/components/common/ui";
import { formatMoney } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireSession } from "@/lib/session";
import type { Cart } from "@/lib/types";

interface SearchParams {
  error?: string;
}

export default async function CartPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  await requireSession();
  const cart = await authedFetch<Cart>("/api/v1/cart");

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "cart.title")}</PageTitle>
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      {cart.items.length === 0 ? (
        <EmptyState>{t(locale, "cart.empty")}</EmptyState>
      ) : (
        <>
          <Card>
            <Table head={[t(locale, "nav.products"), t(locale, "common.price"), t(locale, "common.quantity"), t(locale, "common.total"), t(locale, "common.actions")]}>
              {cart.items.map((item) => (
                <tr key={item.id} className="border-b border-line">
                  <td className="px-2 py-2">{locale === "ar" ? item.name_ar : item.name_en}</td>
                  <td className="px-2 py-2">{formatMoney(item.unit_price_cents, cart.currency, locale)}</td>
                  <td className="px-2 py-2">
                    <form action={updateCartItemAction} className="flex items-center gap-2">
                      <input type="hidden" name="item_id" value={item.id} />
                      <label htmlFor={`qty-${item.id}`} className="sr-only">
                        {t(locale, "common.quantity")}
                      </label>
                      <input
                        id={`qty-${item.id}`}
                        name="quantity"
                        type="number"
                        min={1}
                        max={item.available_stock}
                        defaultValue={item.quantity}
                        className="w-16 rounded-lg border border-line bg-canvas px-2 py-1 text-sm"
                      />
                      <Button type="submit" variant="ghost">
                        {t(locale, "cart.update")}
                      </Button>
                    </form>
                  </td>
                  <td className="px-2 py-2">{formatMoney(item.line_total_cents, cart.currency, locale)}</td>
                  <td className="px-2 py-2">
                    <form action={removeCartItemAction}>
                      <input type="hidden" name="item_id" value={item.id} />
                      <Button type="submit" variant="danger">
                        {t(locale, "cart.remove")}
                      </Button>
                    </form>
                  </td>
                </tr>
              ))}
            </Table>
          </Card>
          <div className="flex items-center justify-between">
            <p className="font-semibold">
              {t(locale, "cart.subtotal")}: {formatMoney(cart.subtotal_cents, cart.currency, locale)}
            </p>
            <Link href="/customer/checkout" className="rounded-lg bg-brand px-4 py-2 text-sm text-white">
              {t(locale, "cart.checkout")}
            </Link>
          </div>
        </>
      )}
    </div>
  );
}
