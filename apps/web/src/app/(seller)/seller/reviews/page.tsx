import { Card, EmptyState, PageTitle } from "@/components/common/ui";
import { formatDate } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";
import type { SellerReviewItem } from "@/lib/types";

export default async function SellerReviewsPage() {
  const locale = await getLocale();
  await requireCapability("seller.store.read");
  const reviews = await authedFetch<SellerReviewItem[]>("/api/v1/seller/reviews");

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "seller.reviews")}</PageTitle>
      {reviews.length === 0 ? (
        <EmptyState>{t(locale, "seller.noReviews")}</EmptyState>
      ) : (
        <ul className="flex flex-col gap-3">
          {reviews.map((review) => (
            <li key={review.id}>
              <Card>
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <strong>{locale === "ar" ? review.product_name_ar : review.product_name_en}</strong>
                  <span className="text-accent">{"★".repeat(review.rating)}</span>
                  <span className="text-xs text-muted">
                    {review.author} — {formatDate(review.created_at, locale)}
                  </span>
                </div>
                {review.comment ? <p className="mt-1 text-sm">{review.comment}</p> : null}
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
