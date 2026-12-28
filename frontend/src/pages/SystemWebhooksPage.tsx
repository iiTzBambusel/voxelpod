import { WebhooksPanel } from "../components/WebhooksPanel";
import { useI18n } from "../i18n/I18nContext";

interface SystemWebhooksPageProps {
  backLabel: string;
  onBack: () => void;
  onOpenDocs?: (path: string) => void;
}

export function SystemWebhooksPage({ backLabel, onBack, onOpenDocs }: SystemWebhooksPageProps) {
  const { t } = useI18n();
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-vp-text">
            {t("webhooks.system_page.title")}
          </h1>
          <p className="mt-1 text-sm text-vp-muted">
            {t("webhooks.system_page.subtitle")}
          </p>
        </div>
        <button
          type="button"
          onClick={onBack}
          className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3.5 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
        >
          &larr; {backLabel}
        </button>
      </div>

      <WebhooksPanel scope="system" onOpenDocs={onOpenDocs} />
    </div>
  );
}
