import { useI18n } from "../i18n/I18nContext";

interface QrCodeSvgProps {
  matrix: string[];
  label?: string;
}

export function QrCodeSvg({
  matrix,
  label,
}: QrCodeSvgProps) {
  const { t } = useI18n();
  const resolvedLabel = label ?? t("auth.qr.default_label");
  const size = matrix.length;
  if (size === 0) {
    return null;
  }

  return (
    <div className="inline-block rounded-xl border border-vp-border bg-white p-3 shadow-sm">
      <svg
        role="img"
        aria-label={resolvedLabel}
        viewBox={`0 0 ${size} ${size}`}
        shapeRendering="crispEdges"
        className="h-44 w-44 sm:h-48 sm:w-48"
      >
        <rect width={size} height={size} fill="#ffffff" />
        {matrix.map((row, y) =>
          Array.from(row).map((cell, x) =>
            cell === "1" ? (
              <rect key={`${x}-${y}`} x={x} y={y} width={1} height={1} fill="#111827" />
            ) : null,
          ),
        )}
      </svg>
    </div>
  );
}
