import { createCategoryAction } from "@/app/admin-actions";
import { Badge, Button, Card, EmptyState, ErrorBanner, Field, PageTitle, Table } from "@/components/common/ui";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { requireCapability } from "@/lib/session";
import { adminFetch } from "@/lib/admin-guard";
import type { Category } from "@/lib/types";

interface SearchParams {
  error?: string;
}

export default async function AdminCategoriesPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  await requireCapability("admin.user.read");
  const query = await searchParams;
  const categories = await adminFetch<Category[]>("/api/v1/admin/categories");
  if (categories === null) {
    return <ErrorBanner>{t(locale, "admin.mfaRequired")}</ErrorBanner>;
  }

  return (
    <div className="flex flex-col gap-6">
      <PageTitle>{t(locale, "admin.categories")}</PageTitle>
      {query.error ? <ErrorBanner>{t(locale, "common.error")}</ErrorBanner> : null}

      {categories.length === 0 ? (
        <EmptyState>{t(locale, "common.empty")}</EmptyState>
      ) : (
        <Card>
          <Table head={[t(locale, "admin.categoryAr"), t(locale, "admin.categoryEn"), t(locale, "admin.categorySlug"), t(locale, "common.status")]}>
            {categories.map((category) => (
              <tr key={category.id} className="border-b border-line">
                <td className="px-2 py-2">{category.name_ar}</td>
                <td className="px-2 py-2">{category.name_en}</td>
                <td className="px-2 py-2">/{category.slug}</td>
                <td className="px-2 py-2">
                  <Badge tone={category.is_active ? "success" : "neutral"}>
                    {category.is_active ? t(locale, "status.active") : t(locale, "status.draft")}
                  </Badge>
                </td>
              </tr>
            ))}
          </Table>
        </Card>
      )}

      <Card className="max-w-md">
        <h2 className="mb-3 font-semibold">{t(locale, "admin.newCategory")}</h2>
        <form action={createCategoryAction} className="flex flex-col gap-3">
          <Field label={t(locale, "admin.categoryAr")} name="name_ar" required />
          <Field label={t(locale, "admin.categoryEn")} name="name_en" required />
          <Field label={t(locale, "admin.categorySlug")} name="slug" required pattern="[a-z0-9]+(?:-[a-z0-9]+)*" />
          <Button type="submit">{t(locale, "admin.newCategory")}</Button>
        </form>
      </Card>
    </div>
  );
}
