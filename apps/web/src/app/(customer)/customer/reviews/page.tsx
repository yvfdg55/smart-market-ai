import Link from "next/link";

import { Card, EmptyState, PageTitle } from "@/components/common/ui";
import { formatDate } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireSession } from "@/lib/session";
import type { MyReviewItem } from "@/lib/types";

export default async function MyReviewsPage() {
  const locale = await getLocale();
  await requireSession();
  const reviews = await authedFetch<MyReviewItem[]>("/api/v1/reviews/mine");

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "customer.myReviews")}</PageTitle>
      {reviews.length === 0 ? (
        <EmptyState>{t(locale, "reviews.none")}</EmptyState>
      ) : (
        <ul className="flex flex-col gap-3">
          {reviews.map((review) => (
            <li key={review.id}>
              <Card>
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <Link
                    href={`/customer/products/${review.product_id}`}
                    className="font-semibold text-brand underline"
                  >
                    {locale === "ar" ? review.product_name_ar : review.product_name_en}
                  </Link>
                  <span className="text-accent">{"★".repeat(review.rating)}</span>
                  <span className="text-xs text-muted">{formatDate(review.created_at, locale)}</span>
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
