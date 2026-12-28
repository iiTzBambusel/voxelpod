import { useMemo } from "react";
import { useI18n } from "../i18n/I18nContext";
import { parseMinecraftMotd } from "../utils/motd";

interface ServerMotdCardProps {
  motd: string | null;
  onEditMotd: () => void;
}

export function ServerMotdCard({ motd, onEditMotd }: ServerMotdCardProps) {
  const { t } = useI18n();
  const lines = useMemo(() => parseMinecraftMotd(motd), [motd]);

  return (
    <div className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-vp-border bg-vp-surface px-4 py-3">
      <div className="min-w-0 flex-1 space-y-1">
        <p className="text-xs font-medium text-vp-muted">{t("dashboard.motd.label")}</p>
        <div className="space-y-0.5 break-words text-sm leading-snug">
          {lines.map((segments, lineIdx) => (
            <p key={lineIdx} className="min-h-[1.25rem]">
              {segments.length === 0 ? (
                <span>&nbsp;</span>
              ) : (
                segments.map((seg, segIdx) => {
                  const deco =
                    seg.underline && seg.strikethrough
                      ? "underline line-through"
                      : seg.underline
                        ? "underline"
                        : seg.strikethrough
                          ? "line-through"
                          : "";
                  return (
                    <span
                      key={segIdx}
                      className={`${seg.colorClass} ${seg.bold ? "font-bold" : ""} ${
                        seg.italic ? "italic" : ""
                      } ${deco}`}
                    >
                      {seg.text}
                    </span>
                  );
                })
              )}
            </p>
          ))}
        </div>
      </div>

      <button
        type="button"
        onClick={onEditMotd}
        className="shrink-0 rounded-lg border border-vp-border-strong bg-vp-surface-muted px-2.5 py-1 text-xs font-medium text-vp-text-secondary transition hover:bg-vp-elevated hover:text-vp-text"
      >
        {t("dashboard.motd.edit")} &rarr;
      </button>
    </div>
  );
}
