import Link from "next/link";

import { moderateProductAction } from "@/app/admin-actions";
import { Badge, Button, Card, EmptyState, ErrorBanner, PageTitle, Table } from "@/components/common/ui";
import { adminFetch } from "@/lib/admin-guard";
import { formatMoney } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { requireCapability } from "@/lib/session";
import type { AdminProduct } from "@/lib/types";

interface SearchParams {
  status?: string;
  error?: string;
}

const FILTERS = ["all", "draft", "published", "archived"];

export default async function AdminProductsPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  await requireCapability("admin.product.moderate");
  const status = FILTERS.includes(query.status ?? "") ? (query.status as string) : "all";
  const path = status === "all" ? "/api/v1/admin/products" : `/api/v1/admin/products?status=${status}`;
  const products = await adminFetch<AdminProduct[]>(path);
  if (!products) {
    return <ErrorBanner>{t(locale, "admin.mfaRequired")}</ErrorBanner>;
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <PageTitle>{t(locale, "admin.products")}</PageTitle>
        <nav className="ms-auto flex gap-2 text-sm">
          {FILTERS.map((filter) => (
            <Link
              key={filter}
              href={filter === "all" ? "/admin/products" : `/admin/products?status=${filter}`}
              className={`rounded-lg border px-2 py-1 ${
                filter === status ? "border-brand bg-brand/10 text-brand" : "border-line hover:bg-surface"
              }`}
            >
              {filter === "all" ? t(locale, "admin.filterAll") : t(locale, `status.${filter}`)}
            </Link>
          ))}
        </nav>
      </div>
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      {products.length === 0 ? (
        <EmptyState>{t(locale, "admin.noProducts")}</EmptyState>
      ) : (
        <Card>
          <Table
            head={[
              t(locale, "admin.productName"),
              t(locale, "common.price"),
              t(locale, "catalog.stock"),
              t(locale, "common.status"),
              t(locale, "common.actions"),
            ]}
          >
            {products.map((product) => (
              <tr key={product.id} className="border-b border-line">
                <td className="px-2 py-2">
                  <div>{locale === "ar" ? product.name_ar : product.name_en}</div>
                  <div className="text-xs text-muted">{product.slug}</div>
                </td>
                <td className="px-2 py-2 whitespace-nowrap">
                  {formatMoney(product.price_cents, product.currency, locale)}
                </td>
                <td className="px-2 py-2">{product.stock_quantity}</td>
                <td className="px-2 py-2">
                  <Badge tone={product.status === "published" ? "success" : "neutral"}>
                    {t(locale, `status.${product.status}`)}
                  </Badge>
                </td>
                <td className="px-2 py-2">
                  <div className="flex flex-wrap gap-2">
                    {product.status !== "published" ? (
                      <form action={moderateProductAction}>
                        <input type="hidden" name="product_id" value={product.id} />
                        <input type="hidden" name="status" value="published" />
                        <Button type="submit" variant="ghost">
                          {t(locale, "admin.publishProduct")}
                        </Button>
                      </form>
                    ) : null}
                    {product.status !== "archived" ? (
                      <form action={moderateProductAction}>
                        <input type="hidden" name="product_id" value={product.id} />
                        <input type="hidden" name="status" value="archived" />
                        <Button type="submit" variant="danger">
                          {t(locale, "admin.archiveProduct")}
                        </Button>
                      </form>
                    ) : null}
                  </div>
                </td>
              </tr>
            ))}
          </Table>
        </Card>
      )}
    </div>
  );
}
