import type { MouseEvent } from "react";
import { useI18n } from "../i18n/I18nContext";

interface HelpLinkProps {
  to: string;
  label: string;
  onNavigate?: (path: string) => void;
  newTab?: boolean;
  className?: string;
}

export function HelpLink({
  to,
  label,
  onNavigate,
  newTab = false,
  className = "",
}: HelpLinkProps) {
  const { t } = useI18n();
  function handleClick(event: MouseEvent<HTMLAnchorElement>) {
    if (
      newTab ||
      !onNavigate ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey ||
      event.button !== 0
    ) {
      return;
    }
    event.preventDefault();
    onNavigate(to);
  }

  return (
    <a
      href={to}
      target={newTab ? "_blank" : undefined}
      rel={newTab ? "noopener noreferrer" : undefined}
      onClick={handleClick}
      aria-label={t("docs.help_prefix", { label })}
      title={t("docs.help_prefix", { label })}
      className={`inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-vp-border-strong bg-vp-surface-muted/70 text-[11px] font-semibold text-vp-muted transition hover:border-vp-accent hover:bg-vp-accent-soft hover:text-vp-accent focus:outline-none focus-visible:ring-2 focus-visible:ring-vp-accent ${className}`}
    >
      ?
    </a>
  );
}
