import { formatNumber, type Locale, type TranslateFn } from "../i18n/index.ts";

export const JAVA_IMAGE_OPTIONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: "itzg/minecraft-server:latest", label: "Auto (Default – Java 25 · MC 26.1+)" },
  { value: "itzg/minecraft-server:java21", label: "Java 21 (MC 1.20.5–1.21.11)" },
  { value: "itzg/minecraft-server:java17", label: "Java 17 (MC 1.18–1.20.4)" },
  { value: "itzg/minecraft-server:java8", label: "Java 8 (Legacy MC <= 1.16)" },
];

export function getJavaImageOptions(
  t?: TranslateFn,
): ReadonlyArray<{ value: string; label: string }> {
  if (!t) {
    return JAVA_IMAGE_OPTIONS;
  }
  return [
    { value: "itzg/minecraft-server:latest", label: t("common.format.java_auto") },
    { value: "itzg/minecraft-server:java21", label: t("common.format.java_21") },
    { value: "itzg/minecraft-server:java17", label: t("common.format.java_17") },
    { value: "itzg/minecraft-server:java8", label: t("common.format.java_8") },
  ];
}

const SERVER_TYPE_LABELS: Record<string, string> = {
  VANILLA: "Vanilla",
  PAPER: "Paper",
  FORGE: "Forge",
  NEOFORGE: "NeoForge",
  FABRIC: "Fabric",
  MODRINTH: "Modrinth",
  AUTO_CURSEFORGE: "CurseForge",
  FTBA: "FTB",
};

export function formatServerType(mcType: string): string {
  return SERVER_TYPE_LABELS[mcType.toUpperCase()] ?? mcType;
}

export function formatDownloads(count: number, locale?: Locale): string {
  if (count >= 1_000_000) {
    const num = locale ? formatNumber(locale, count / 1_000_000, { minimumFractionDigits: 1, maximumFractionDigits: 1 }) : (count / 1_000_000).toFixed(1);
    return `${num}M`;
  }
  if (count >= 1_000) {
    const num = locale ? formatNumber(locale, count / 1_000, { minimumFractionDigits: 1, maximumFractionDigits: 1 }) : (count / 1_000).toFixed(1);
    return `${num}K`;
  }
  return locale ? formatNumber(locale, count) : String(count);
}

export function formatConfiguredVersion(mcVersion: string, t?: TranslateFn): string {
  const upper = mcVersion.trim().toUpperCase();
  if (upper === "LATEST") {
    return t ? t("common.format.latest") : "Latest";
  }
  if (upper === "SNAPSHOT") {
    return t ? t("common.format.snapshot") : "Snapshot";
  }
  return mcVersion;
}

export function resolveDisplayVersion(
  mcVersion: string,
  detectedVersion: string | null,
  t?: TranslateFn,
): { primary: string; isLatestTag: boolean } {
  const isLatest = mcVersion.trim().toUpperCase() === "LATEST";
  if (isLatest) {
    return {
      primary: detectedVersion ?? (t ? t("common.format.latest") : "Latest"),
      isLatestTag: Boolean(detectedVersion),
    };
  }
  return {
    primary: detectedVersion ?? formatConfiguredVersion(mcVersion, t),
    isLatestTag: false,
  };
}

export function formatPlaytime(seconds: number | null, t?: TranslateFn): string {
  if (seconds === null || !Number.isFinite(seconds) || seconds < 0) {
    return "—";
  }
  if (seconds < 60) {
    return t ? t("common.format.less_than_minute") : "< 1m";
  }
  const totalMinutes = Math.floor(seconds / 60);
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  if (hours === 0) {
    return `${minutes}m`;
  }
  return `${hours}h ${minutes}m`;
}

export function formatBytes(bytes: number | null, locale?: Locale): string {
  if (bytes === null || !Number.isFinite(bytes) || bytes < 0) {
    return "—";
  }
  if (bytes < 1024) {
    return `${locale ? formatNumber(locale, bytes) : bytes} B`;
  }
  const units = ["KB", "MB", "GB", "TB"];
  let value = bytes / 1024;
  let idx = 0;
  while (value >= 1024 && idx < units.length - 1) {
    value /= 1024;
    idx += 1;
  }
  const decimals = value >= 100 ? 0 : 1;
  const formatted = locale
    ? formatNumber(locale, value, {
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
      })
    : value.toFixed(decimals);
  return `${formatted} ${units[idx]}`;
}
