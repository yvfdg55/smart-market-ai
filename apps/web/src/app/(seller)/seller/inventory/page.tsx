import { updateStockAction } from "@/app/seller-actions";
import { Button, Card, EmptyState, ErrorBanner, PageTitle, Table } from "@/components/common/ui";
import { formatMoney } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";
import type { Product } from "@/lib/types";

interface SearchParams {
  saved?: string;
  error?: string;
}

export default async function SellerInventoryPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  await requireCapability("seller.product.manage");
  const products = await authedFetch<Product[]>("/api/v1/seller/products");

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "seller.inventory")}</PageTitle>
      {query.saved ? (
        <p role="status" className="rounded-lg border border-success/40 bg-success/10 p-3 text-sm text-success">
          {t(locale, "seller.stockUpdated")}
        </p>
      ) : null}
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      {products.length === 0 ? (
        <EmptyState>{t(locale, "seller.none")}</EmptyState>
      ) : (
        <Card>
          <Table
            head={[
              t(locale, "admin.productName"),
              t(locale, "common.price"),
              t(locale, "catalog.stock"),
              t(locale, "common.actions"),
            ]}
          >
            {products.map((product) => (
              <tr key={product.id} className="border-b border-line">
                <td className="px-2 py-2">
                  <div>{locale === "ar" ? product.name_ar : product.name_en}</div>
                  <div className="text-xs text-muted">{t(locale, `status.${product.status}`)}</div>
                </td>
                <td className="px-2 py-2 whitespace-nowrap">
                  {formatMoney(product.price_cents, product.currency, locale)}
                </td>
                <td className="px-2 py-2">{product.stock_quantity}</td>
                <td className="px-2 py-2">
                  <form action={updateStockAction} className="flex flex-wrap items-center gap-2">
                    <input type="hidden" name="product_id" value={product.id} />
                    <label htmlFor={`stock-${product.id}`} className="sr-only">
                      {t(locale, "catalog.stock")}
                    </label>
                    <input
                      id={`stock-${product.id}`}
                      name="stock_quantity"
                      type="number"
                      min={0}
                      required
                      defaultValue={product.stock_quantity}
                      className="w-24 rounded-lg border border-line bg-canvas px-2 py-1 text-sm"
                    />
                    <Button type="submit" variant="ghost">
                      {t(locale, "common.save")}
                    </Button>
                  </form>
                </td>
              </tr>
            ))}
          </Table>
        </Card>
      )}
    </div>
  );
}
