import { answerQuestionAction } from "@/app/seller-actions";
import { Badge, Button, Card, EmptyState, ErrorBanner, PageTitle } from "@/components/common/ui";
import { formatDate } from "@/lib/format";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { authedFetch, requireCapability } from "@/lib/session";
import type { SellerQuestion } from "@/lib/types";

interface SearchParams {
  error?: string;
}

export default async function SellerQuestionsPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  await requireCapability("seller.store.read");
  const questions = await authedFetch<SellerQuestion[]>("/api/v1/seller/questions");

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "questions.sellerTitle")}</PageTitle>
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      {questions.length === 0 ? (
        <EmptyState>{t(locale, "questions.empty")}</EmptyState>
      ) : (
        <ul className="flex flex-col gap-3">
          {questions.map((question) => (
            <li key={question.id}>
              <Card>
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <strong>{locale === "ar" ? question.product_name_ar : question.product_name_en}</strong>
                  {question.answer ? (
                    <Badge tone="success">{t(locale, "questions.answered")}</Badge>
                  ) : (
                    <Badge tone="brand">{t(locale, "questions.pending")}</Badge>
                  )}
                </div>
                <p className="mt-2">{question.body}</p>
                <p className="mt-1 text-xs text-muted">
                  {question.author} — {formatDate(question.created_at, locale)}
                </p>
                {question.answer ? (
                  <p className="mt-2 rounded-lg border border-line bg-canvas p-2 text-sm">
                    <span className="text-muted">{t(locale, "questions.yourAnswer")}: </span>
                    {question.answer.body}
                  </p>
                ) : (
                  <form action={answerQuestionAction} className="mt-3 flex flex-col gap-2">
                    <input type="hidden" name="question_id" value={question.id} />
                    <textarea
                      name="body"
                      rows={2}
                      required
                      minLength={2}
                      maxLength={1000}
                      placeholder={t(locale, "questions.answerPlaceholder")}
                      aria-label={t(locale, "questions.answer")}
                      className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                    <Button type="submit" className="self-start">
                      {t(locale, "questions.answer")}
                    </Button>
                  </form>
                )}
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
