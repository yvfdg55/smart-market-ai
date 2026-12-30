import { verifyModelAction } from "@/app/admin-actions";
import { Badge, Button, Card, EmptyState, ErrorBanner, PageTitle, Table } from "@/components/common/ui";
import { adminFetch } from "@/lib/admin-guard";
import { t } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";
import { requireCapability } from "@/lib/session";
import type { LocalModelsResponse } from "@/lib/types";

interface SearchParams {
  verified?: string;
  error?: string;
  model?: string;
}

export default async function AdminModelsPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const locale = await getLocale();
  const query = await searchParams;
  await requireCapability("admin.ai.manage");

  const registry = await adminFetch<LocalModelsResponse>("/api/v1/admin/models");
  if (registry === null) {
    return <ErrorBanner>{t(locale, "admin.mfaRequired")}</ErrorBanner>;
  }

  return (
    <div className="flex flex-col gap-4">
      <PageTitle>{t(locale, "admin.models")}</PageTitle>
      <p className="text-sm text-muted">{t(locale, "admin.modelsIntro")}</p>

      {query.verified ? (
        <p role="status" className="rounded-lg border border-success/40 bg-success/10 p-3 text-sm text-success">
          {t(locale, "admin.modelVerified")} <span className="font-mono text-xs">{query.verified}</span>
        </p>
      ) : null}
      {query.error ? <ErrorBanner>{t(locale, "admin.modelVerifyFailed")}</ErrorBanner> : null}

      <Card>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <Badge tone="success">{t(locale, "admin.modelsOffline")}</Badge>
          <span className="text-xs text-muted">
            {t(locale, "admin.modelsOfflineHint")}: {registry.external_dependencies.length}
          </span>
        </div>
        {registry.models.length === 0 ? (
          <EmptyState>{t(locale, "admin.noModels")}</EmptyState>
        ) : (
          <Table
            head={[
              t(locale, "admin.models"),
              t(locale, "admin.modelKind"),
              t(locale, "admin.modelVersion"),
              t(locale, "admin.modelRuntime"),
              t(locale, "admin.modelStatus"),
              t(locale, "common.actions"),
            ]}
          >
            {registry.models.map((model) => (
              <tr key={model.id} className="border-b border-line align-top">
                <td className="px-2 py-2">
                  <div className="font-mono text-xs font-medium">{model.name}</div>
                  <div className="mt-1 text-xs text-muted">
                    {locale === "ar" ? model.description_ar : model.description_en}
                  </div>
                  <div className="mt-1 text-[11px] text-muted">
                    {t(locale, "admin.modelArtifacts")}: {model.artifacts.join(", ")}
                  </div>
                </td>
                <td className="px-2 py-2">
                  <Badge tone="brand">{t(locale, `admin.modelKind.${model.kind}`)}</Badge>
                </td>
                <td className="px-2 py-2">{model.version}</td>
                <td className="px-2 py-2 font-mono text-xs">{model.runtime}</td>
                <td className="px-2 py-2">
                  <Badge tone={model.status === "active" ? "success" : "neutral"}>{model.status}</Badge>
                </td>
                <td className="px-2 py-2">
                  <form action={verifyModelAction}>
                    <input type="hidden" name="model_id" value={model.id} />
                    <Button type="submit" variant="ghost">
                      {t(locale, "admin.verifyModel")}
                    </Button>
                  </form>
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </div>
  );
}
