import { removeWishlistAction } from "@/app/customer-actions";
import { ProductCard } from "@/components/customer/ProductCard";
import { Button, EmptyState, PageTitle } from "@/components/common/ui";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireSession } from "@/lib/session";
import type { Product } from "@/lib/types";

export default async function WishlistPage() {
  const locale = await getLocale();
  await requireSession();
  const products = await authedFetch<Product[]>("/api/v1/wishlist");

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "wishlist.title")}</PageTitle>
      {products.length === 0 ? (
        <EmptyState>{t(locale, "wishlist.empty")}</EmptyState>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {products.map((product) => (
            <div key={product.id} className="flex flex-col gap-2">
              <ProductCard product={product} locale={locale} />
              <form action={removeWishlistAction}>
                <input type="hidden" name="product_id" value={product.id} />
                <Button type="submit" variant="danger">
                  {t(locale, "wishlist.remove")}
                </Button>
              </form>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
