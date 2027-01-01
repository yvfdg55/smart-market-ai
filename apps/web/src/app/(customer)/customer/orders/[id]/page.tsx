import Link from "next/link";
import { notFound } from "next/navigation";

import { cancelOrderAction, confirmDeliveryAction, payOrderAction, requestReturnAction } from "@/app/order-actions";
import { Badge, Button, Card, ErrorBanner, PageTitle } from "@/components/common/ui";
import { ApiError } from "@/lib/api";
import { formatDate, formatMoney } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireSession } from "@/lib/session";
import type { Order } from "@/lib/types";

interface Params {
  id: string;
}

interface SearchParams {
  error?: string;
}

const RETURNABLE_ORDER_STATUSES = new Set(["paid", "shipped", "delivered", "partially_refunded"]);

export default async function OrderDetailPage({
  params,
  searchParams,
}: {
  params: Promise<Params>;
  searchParams: Promise<SearchParams>;
}) {
  const locale = await getLocale();
  const { id } = await params;
  const query = await searchParams;
  await requireSession();

  let order: Order;
  try {
    order = await authedFetch<Order>(`/api/v1/orders/${id}`);
  } catch (error) {
    if (error instanceof ApiError && (error.status === 404 || error.status === 403)) notFound();
    throw error;
  }

  return (
    <div className="flex flex-col gap-4">
      <Link href="/customer/orders" className="text-sm text-muted underline">
        {t(locale, "orders.title")}
      </Link>
      <PageTitle>{t(locale, "orders.details")}</PageTitle>
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      <Card>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <Badge tone="brand">{t(locale, `status.${order.status}`)}</Badge>
          <span>{formatDate(order.placed_at, locale)}</span>
          <span>
            {t(locale, "cart.subtotal")}: {formatMoney(order.subtotal_cents, order.currency, locale)}
          </span>
          <span>
            {t(locale, "orders.shippingFees")}: {formatMoney(order.shipping_cents, order.currency, locale)}
          </span>
          <strong>
            {t(locale, "common.total")}: {formatMoney(order.total_cents, order.currency, locale)}
          </strong>
        </div>
        <p className="mt-2 text-sm text-muted">
          {order.ship_name} — {order.ship_phone} — {order.ship_address}, {order.ship_city}
        </p>
        {order.status === "pending_payment" ? (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <form action={payOrderAction} className="flex items-center gap-2">
              <input type="hidden" name="order_id" value={order.id} />
              <input type="hidden" name="idempotency_key" value={crypto.randomUUID()} />
              <Button type="submit">{t(locale, "orders.pay")}</Button>
            </form>
            <form action={cancelOrderAction}>
              <input type="hidden" name="order_id" value={order.id} />
              <Button type="submit" variant="ghost">
                {t(locale, "orders.cancel")}
              </Button>
            </form>
          </div>
        ) : null}
      </Card>

      {order.suborders.map((suborder) => (
        <Card key={suborder.id}>
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <strong>{t(locale, "orders.suborders")}</strong>
            <Badge tone="brand">{t(locale, `status.${suborder.status}`)}</Badge>
            <span className="text-muted">{suborder.store_id.slice(0, 8)}</span>
            <span>
              {t(locale, "orders.shippingFees")}: {formatMoney(suborder.shipping_cents, order.currency, locale)}
            </span>
            {suborder.tracking_code ? (
              <span>
                {t(locale, "orders.tracking")}: {suborder.tracking_code}
              </span>
            ) : null}
          </div>

          <ul className="mt-3 flex flex-col gap-2">
            {suborder.items.map((item) => (
              <li key={item.id} className="border-t border-line pt-2">
                <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                  <span>
                    {locale === "ar" ? item.name_ar : item.name_en} × {item.quantity}
                  </span>
                  <span>{formatMoney(item.line_total_cents, order.currency, locale)}</span>
                </div>
                {RETURNABLE_ORDER_STATUSES.has(order.status) ? (
                  <form action={requestReturnAction} className="mt-2 flex flex-wrap items-end gap-2">
                    <input type="hidden" name="item_id" value={item.id} />
                    <input type="hidden" name="order_id" value={order.id} />
                    <div className="flex flex-col gap-1">
                      <label htmlFor={`reason-${item.id}`} className="text-xs">
                        {t(locale, "orders.returnReason")}
                      </label>
                      <input
                        id={`reason-${item.id}`}
                        name="reason"
                        required
                        minLength={3}
                        className="rounded-lg border border-line bg-canvas px-2 py-1 text-sm"
                      />
                    </div>
                    <div className="flex flex-col gap-1">
                      <label htmlFor={`quantity-${item.id}`} className="text-xs">
                        {t(locale, "orders.returnQuantity")}
                      </label>
                      <input
                        id={`quantity-${item.id}`}
                        name="quantity"
                        type="number"
                        min={1}
                        max={item.quantity}
                        defaultValue={item.quantity}
                        className="w-20 rounded-lg border border-line bg-canvas px-2 py-1 text-sm"
                      />
                    </div>
                    <Button type="submit" variant="ghost">
                      {t(locale, "orders.requestReturn")}
                    </Button>
                  </form>
                ) : null}
              </li>
            ))}
          </ul>

          {suborder.status === "shipped" ? (
            <form action={confirmDeliveryAction} className="mt-3">
              <input type="hidden" name="suborder_id" value={suborder.id} />
              <input type="hidden" name="order_id" value={order.id} />
              <Button type="submit">{t(locale, "orders.confirmDelivery")}</Button>
            </form>
          ) : null}
        </Card>
      ))}
    </div>
  );
}
