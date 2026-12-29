import Link from "next/link";
import { notFound } from "next/navigation";

import { shipSuborderAction } from "@/app/seller-actions";
import { Badge, Button, Card, PageTitle, Table } from "@/components/common/ui";
import { ApiError } from "@/lib/api";
import { formatDate, formatMoney } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";
import type { Suborder } from "@/lib/types";

interface Params {
  id: string;
}

export default async function SellerOrderDetailPage({ params }: { params: Promise<Params> }) {
  const locale = await getLocale();
  const { id } = await params;
  await requireCapability("seller.order.read");

  let suborder: Suborder;
  try {
    suborder = await authedFetch<Suborder>(`/api/v1/seller/suborders/${id}`);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) notFound();
    throw error;
  }

  return (
    <div className="flex flex-col gap-4">
      <Link href="/seller/orders" className="text-sm text-muted underline">
        {t(locale, "common.back")}
      </Link>
      <div className="flex flex-wrap items-center gap-3">
        <PageTitle>{t(locale, "orders.details")}</PageTitle>
        <Badge tone="brand">{t(locale, `status.${suborder.status}`)}</Badge>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <div className="text-xs text-muted">{t(locale, "common.total")}</div>
          <div className="mt-1 font-bold">{formatMoney(suborder.total_cents, "EGP", locale)}</div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "orders.commission")}</div>
          <div className="mt-1 font-bold">{formatMoney(suborder.commission_cents, "EGP", locale)}</div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "orders.sellerNet")}</div>
          <div className="mt-1 font-bold text-brand">{formatMoney(suborder.seller_net_cents, "EGP", locale)}</div>
        </Card>
        <Card>
          <div className="text-xs text-muted">{t(locale, "orders.shippingFees")}</div>
          <div className="mt-1 font-bold">{formatMoney(suborder.shipping_cents, "EGP", locale)}</div>
        </Card>
      </div>

      <Card>
        <Table
          head={[
            t(locale, "catalog.products"),
            t(locale, "common.quantity"),
            t(locale, "common.price"),
            t(locale, "common.total"),
          ]}
        >
          {suborder.items.map((item) => (
            <tr key={item.id} className="border-b border-line">
              <td className="px-2 py-2">{locale === "ar" ? item.name_ar : item.name_en}</td>
              <td className="px-2 py-2">{item.quantity}</td>
              <td className="px-2 py-2">{formatMoney(item.unit_price_cents, "EGP", locale)}</td>
              <td className="px-2 py-2">{formatMoney(item.line_total_cents, "EGP", locale)}</td>
            </tr>
          ))}
        </Table>
      </Card>

      <Card className="max-w-lg">
        <div className="flex flex-col gap-1 text-sm">
          <p>
            <span className="text-muted">{t(locale, "orders.tracking")}: </span>
            {suborder.tracking_code ?? "—"}
          </p>
          {suborder.shipped_at ? (
            <p>
              <span className="text-muted">{t(locale, "seller.shipped")}: </span>
              {formatDate(suborder.shipped_at, locale)}
            </p>
          ) : null}
          {suborder.delivered_at ? (
            <p>
              <span className="text-muted">{t(locale, "status.delivered")}: </span>
              {formatDate(suborder.delivered_at, locale)}
            </p>
          ) : null}
        </div>
        {suborder.status === "paid" ? (
          <form action={shipSuborderAction} className="mt-3 flex flex-wrap items-end gap-2">
            <input type="hidden" name="suborder_id" value={suborder.id} />
            <div className="flex flex-col gap-1">
              <label htmlFor="tracking_code" className="text-xs">
                {t(locale, "orders.tracking")}
              </label>
              <input
                id="tracking_code"
                name="tracking_code"
                className="rounded-lg border border-line bg-canvas px-2 py-1 text-sm"
              />
            </div>
            <Button type="submit">{t(locale, "seller.ship")}</Button>
          </form>
        ) : null}
      </Card>
    </div>
  );
}
