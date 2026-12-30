import Link from "next/link";

import { Badge } from "@/components/common/ui";
import { scorePercent } from "@/lib/ai";
import { formatMoney } from "@/lib/format";
import { t, type Locale } from "@/lib/i18n";

export interface ProductCardItem {
  id: string;
  name_ar: string;
  name_en: string;
  price_cents: number;
  currency: string;
  stock_quantity: number;
  score?: number;
}

export function ProductCard({ product, locale }: { product: ProductCardItem; locale: Locale }) {
  const name = locale === "ar" ? product.name_ar : product.name_en;
  const showScore = typeof product.score === "number" && product.score > 0;
  return (
    <Link
      href={`/customer/products/${product.id}`}
      className="flex flex-col gap-1 rounded-xl border border-line bg-surface p-4 hover:border-brand"
    >
      <span className="font-medium">{name}</span>
      <span className="text-sm text-muted">{formatMoney(product.price_cents, product.currency, locale)}</span>
      {product.stock_quantity > 0 ? (
        <span className="text-xs text-success">{t(locale, "catalog.stock", { count: product.stock_quantity })}</span>
      ) : (
        <Badge tone="danger">{t(locale, "catalog.outOfStock")}</Badge>
      )}
      {showScore ? (
        <span className="text-xs text-muted">
          {t(locale, "ai.searchScore", { percent: scorePercent(product.score ?? 0) })}
        </span>
      ) : null}
    </Link>
  );
}
