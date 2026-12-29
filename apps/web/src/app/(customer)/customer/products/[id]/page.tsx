import Link from "next/link";
import { notFound } from "next/navigation";

import { addToCartAction } from "@/app/cart-actions";
import { addWishlistAction, askQuestionAction, createReviewAction } from "@/app/customer-actions";
import { Badge, Button, Card, EmptyState, ErrorBanner, Field, PageTitle } from "@/components/common/ui";
import { ApiError, apiFetch } from "@/lib/api";
import { formatDate, formatMoney } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { getSession } from "@/lib/session";
import type { Product, ProductQuestion, ReviewList } from "@/lib/types";

interface Params {
  id: string;
}

interface SearchParams {
  error?: string;
  asked?: string;
  wishlisted?: string;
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
  const reviews = await apiFetch<ReviewList>(`/api/v1/catalog/products/${id}/reviews`);
  const questions = await apiFetch<ProductQuestion[]>(`/api/v1/catalog/products/${id}/questions`);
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
          {session ? (
            <form action={addWishlistAction}>
              <input type="hidden" name="product_id" value={product.id} />
              <Button type="submit" variant="ghost">
                {t(locale, "wishlist.add")}
              </Button>
            </form>
          ) : null}

          {query.error && query.error !== "question_pending" ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}
          {query.wishlisted ? (
            <p role="status" className="rounded-lg border border-success/40 bg-success/10 p-3 text-sm text-success">
              {t(locale, "wishlist.added")}
            </p>
          ) : null}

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

      <section className="flex flex-col gap-3">
        <h2 className="text-lg font-semibold">
          {t(locale, "reviews.title")} — {t(locale, "reviews.average")}: {reviews.average} ({reviews.count})
        </h2>
        {reviews.items.length === 0 ? (
          <EmptyState>{t(locale, "reviews.none")}</EmptyState>
        ) : (
          <ul className="flex flex-col gap-2">
            {reviews.items.map((review) => (
              <li key={review.id}>
                <Card>
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <strong>{review.author}</strong>
                    <span className="text-accent">{"★".repeat(review.rating)}</span>
                    <span className="text-xs text-muted">{formatDate(review.created_at, locale)}</span>
                  </div>
                  {review.comment ? <p className="mt-1 text-sm">{review.comment}</p> : null}
                </Card>
              </li>
            ))}
          </ul>
        )}
        {session ? (
          <Card className="max-w-lg">
            <form action={createReviewAction} className="flex flex-col gap-2">
              <input type="hidden" name="product_id" value={product.id} />
              <h3 className="font-semibold">{t(locale, "reviews.write")}</h3>
              <div className="flex flex-col gap-1">
                <label htmlFor="review-rating" className="text-sm font-medium">
                  {t(locale, "reviews.rating")}
                </label>
                <select
                  id="review-rating"
                  name="rating"
                  defaultValue="5"
                  className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                >
                  {[5, 4, 3, 2, 1].map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex flex-col gap-1">
                <label htmlFor="review-comment" className="text-sm font-medium">
                  {t(locale, "reviews.comment")}
                </label>
                <textarea
                  id="review-comment"
                  name="comment"
                  rows={3}
                  className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                />
              </div>
              <Button type="submit">{t(locale, "reviews.submit")}</Button>
            </form>
          </Card>
        ) : null}
      </section>

      <section className="flex flex-col gap-3">
        <h2 className="text-lg font-semibold">{t(locale, "questions.title")}</h2>
        {query.asked ? (
          <p role="status" className="rounded-lg border border-success/40 bg-success/10 p-3 text-sm text-success">
            {t(locale, "questions.asked")}
          </p>
        ) : null}
        {query.error === "question_pending" ? (
          <p role="status" className="rounded-lg border border-accent/40 bg-accent/10 p-3 text-sm text-accent">
            {t(locale, "questions.pending")}
          </p>
        ) : null}
        {questions.length === 0 ? (
          <EmptyState>{t(locale, "questions.empty")}</EmptyState>
        ) : (
          <ul className="flex flex-col gap-2">
            {questions.map((question) => (
              <li key={question.id}>
                <Card>
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <strong>{question.body}</strong>
                  </div>
                  <p className="mt-1 text-xs text-muted">
                    {question.author} — {formatDate(question.created_at, locale)}
                  </p>
                  {question.answer ? (
                    <p className="mt-2 rounded-lg border border-line bg-canvas p-2 text-sm">
                      <span className="text-muted">{t(locale, "questions.answer")}: </span>
                      {question.answer.body}
                    </p>
                  ) : null}
                </Card>
              </li>
            ))}
          </ul>
        )}
        {session ? (
          <Card className="max-w-lg">
            <form action={askQuestionAction} className="flex flex-col gap-2">
              <input type="hidden" name="product_id" value={product.id} />
              <label htmlFor="question-body" className="font-semibold">
                {t(locale, "questions.ask")}
              </label>
              <textarea
                id="question-body"
                name="body"
                rows={2}
                required
                minLength={5}
                maxLength={1000}
                placeholder={t(locale, "questions.placeholder")}
                className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
              />
              <Button type="submit">{t(locale, "questions.submit")}</Button>
            </form>
          </Card>
        ) : null}
      </section>
    </div>
  );
}
