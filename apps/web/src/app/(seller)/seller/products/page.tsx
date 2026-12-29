import { createProductAction, setProductStatusAction } from "@/app/seller-actions";
import { Badge, Button, Card, EmptyState, ErrorBanner, Field, PageTitle, Table } from "@/components/common/ui";
import { formatMoney } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";
import type { Product } from "@/lib/types";

interface SearchParams {
  error?: string;
}

export default async function SellerProductsPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  const session = await requireCapability("seller.product.manage");

  if (!session.me.store_id) {
    return <EmptyState>{t(locale, "seller.storeRequired")}</EmptyState>;
  }

  const products = await authedFetch<Product[]>("/api/v1/seller/products");

  return (
    <div className="flex flex-col gap-6">
      <PageTitle>{t(locale, "seller.products")}</PageTitle>
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      {products.length === 0 ? (
        <EmptyState>{t(locale, "seller.none")}</EmptyState>
      ) : (
        <Card>
          <Table
            head={[
              t(locale, "catalog.title"),
              t(locale, "common.price"),
              t(locale, "seller.productStock"),
              t(locale, "common.status"),
              t(locale, "common.actions"),
            ]}
          >
            {products.map((product) => (
              <tr key={product.id} className="border-b border-line">
                <td className="px-2 py-2">{locale === "ar" ? product.name_ar : product.name_en}</td>
                <td className="px-2 py-2">{formatMoney(product.price_cents, product.currency, locale)}</td>
                <td className="px-2 py-2">{product.stock_quantity}</td>
                <td className="px-2 py-2">
                  <Badge tone={product.status === "published" ? "success" : "neutral"}>
                    {t(locale, `status.${product.status}`)}
                  </Badge>
                </td>
                <td className="px-2 py-2">
                  <form action={setProductStatusAction}>
                    <input type="hidden" name="product_id" value={product.id} />
                    <input
                      type="hidden"
                      name="status"
                      value={product.status === "published" ? "draft" : "published"}
                    />
                    <Button type="submit" variant="ghost">
                      {product.status === "published" ? t(locale, "seller.draft") : t(locale, "seller.publish")}
                    </Button>
                  </form>
                </td>
              </tr>
            ))}
          </Table>
        </Card>
      )}

      <Card className="max-w-xl">
        <h2 className="mb-3 font-semibold">{t(locale, "seller.newProduct")}</h2>
        <form action={createProductAction} className="flex flex-col gap-3">
          <Field label={t(locale, "seller.productNameAr")} name="name_ar" required />
          <Field label={t(locale, "seller.productNameEn")} name="name_en" required />
          <Field label={t(locale, "seller.productSlug")} name="slug" required pattern="[a-z0-9]+(?:-[a-z0-9]+)*" />
          <Field label={t(locale, "seller.productPrice")} name="price_cents" type="number" min={0} required />
          <Field label={t(locale, "seller.productStock")} name="stock_quantity" type="number" min={0} required />
          <div className="flex flex-col gap-1">
            <label htmlFor="field-status" className="text-sm font-medium">
              {t(locale, "common.status")}
            </label>
            <select id="field-status" name="status" defaultValue="draft" className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm">
              <option value="draft">{t(locale, "seller.draft")}</option>
              <option value="published">{t(locale, "seller.publish")}</option>
            </select>
          </div>
          <Button type="submit">{t(locale, "seller.newProduct")}</Button>
        </form>
      </Card>
    </div>
  );
}
