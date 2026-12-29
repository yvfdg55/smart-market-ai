import Link from "next/link";
import { notFound } from "next/navigation";

import { addToCartAction } from "@/app/cart-actions";
import { Badge, Button, Card, ErrorBanner, Field, PageTitle } from "@/components/common/ui";
import { ApiError, apiFetch } from "@/lib/api";
import { formatMoney } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { getSession } from "@/lib/session";
import type { Product } from "@/lib/types";

interface Params {
  id: string;
}

interface SearchParams {
  error?: string;
}

export default async function ProductDetailPage({
  params,
  searchParams,
}: {
  params: Promise<Params>;
  searchParams: Promise<SearchParams>;
}) {
  const locale = await getLocale();
  const { id } = await params;
  const query = await searchParams;

  let product: Product;
  try {
    product = await apiFetch<Product>(`/api/v1/catalog/products/${id}`);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) notFound();
    throw error;
  }

  const session = await getSession();
  const name = locale === "ar" ? product.name_ar : product.name_en;
  const description = locale === "ar" ? product.description_ar : product.description_en;

  return (
    <div className="flex flex-col gap-6">
      <Link href="/customer/products" className="text-sm text-muted underline">
        {t(locale, "common.back")}
      </Link>

      <div className="grid gap-6 md:grid-cols-2">
        <div className="flex flex-col gap-2">
          {product.image_ids.length === 0 ? (
            <div className="flex h-48 items-center justify-center rounded-xl border border-dashed border-line text-muted">
              {t(locale, "common.empty")}
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-2">
              {product.image_ids.map((imageId) => (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  key={imageId}
                  src={`/media/${imageId}`}
                  alt={name}
                  className="h-48 w-full rounded-xl border border-line object-cover"
                />
              ))}
            </div>
          )}
        </div>

        <div className="flex flex-col gap-3">
          <PageTitle>{name}</PageTitle>
          <p className="text-xl font-bold text-brand">
            {formatMoney(product.price_cents, product.currency, locale)}
          </p>
          {product.stock_quantity > 0 ? (
            <Badge tone="success">{t(locale, "catalog.stock", { count: product.stock_quantity })}</Badge>
          ) : (
            <Badge tone="danger">{t(locale, "catalog.outOfStock")}</Badge>
          )}
          {description ? <p className="text-muted">{description}</p> : null}

          {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

          {session ? (
            <Card>
              <form action={addToCartAction} className="flex flex-wrap items-end gap-3">
                <input type="hidden" name="product_id" value={product.id} />
                {product.variants.length > 0 ? (
                  <div className="flex flex-col gap-1">
                    <label htmlFor="variant_id" className="text-sm font-medium">
                      {t(locale, "catalog.variants")}
                    </label>
                    <select
                      id="variant_id"
                      name="variant_id"
                      defaultValue=""
                      className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    >
                      <option value="">{name}</option>
                      {product.variants
                        .filter((variant) => variant.is_active)
                        .map((variant) => (
                          <option key={variant.id} value={variant.id}>
                            {locale === "ar" ? variant.name_ar : variant.name_en}
                            {" — "}
                            {formatMoney(variant.price_cents ?? product.price_cents, product.currency, locale)}
                          </option>
                        ))}
                    </select>
                  </div>
                ) : null}
                <Field label={t(locale, "common.quantity")} name="quantity" type="number" min={1} max={99} defaultValue={1} />
                <Button type="submit" disabled={product.stock_quantity <= 0}>
                  {t(locale, "catalog.addToCart")}
                </Button>
              </form>
            </Card>
          ) : (
            <Link href="/login" className="text-brand underline">
              {t(locale, "nav.login")}
            </Link>
          )}
        </div>
      </div>
    </div>
  );
}
