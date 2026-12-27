export const JAVA_IMAGE_OPTIONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: "itzg/minecraft-server:latest", label: "Auto (Default – Java 25 · MC 26.1+)" },
  { value: "itzg/minecraft-server:java21", label: "Java 21 (MC 1.20.5–1.21.11)" },
  { value: "itzg/minecraft-server:java17", label: "Java 17 (MC 1.18–1.20.4)" },
  { value: "itzg/minecraft-server:java8", label: "Java 8 (Legacy MC <= 1.16)" },
];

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

export function formatDownloads(count: number): string {
  if (count >= 1_000_000) {
    return `${(count / 1_000_000).toFixed(1)}M`;
  }
  if (count >= 1_000) {
    return `${(count / 1_000).toFixed(1)}K`;
  }
  return String(count);
}

export function formatConfiguredVersion(mcVersion: string): string {
  const upper = mcVersion.trim().toUpperCase();
  if (upper === "LATEST") {
    return "Latest";
  }
  if (upper === "SNAPSHOT") {
    return "Snapshot";
  }
  return mcVersion;
}

export function resolveDisplayVersion(
  mcVersion: string,
  detectedVersion: string | null,
): { primary: string; isLatestTag: boolean } {
  const isLatest = mcVersion.trim().toUpperCase() === "LATEST";
  if (isLatest) {
    return {
      primary: detectedVersion ?? "Latest",
      isLatestTag: Boolean(detectedVersion),
    };
  }
  return {
    primary: detectedVersion ?? formatConfiguredVersion(mcVersion),
    isLatestTag: false,
  };
}

export function formatPlaytime(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds) || seconds < 0) {
    return "—";
  }
  if (seconds < 60) {
    return "< 1m";
  }
  const totalMinutes = Math.floor(seconds / 60);
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  if (hours === 0) {
    return `${minutes}m`;
  }
  return `${hours}h ${minutes}m`;
}

export function formatBytes(bytes: number | null): string {
  if (bytes === null || !Number.isFinite(bytes) || bytes < 0) {
    return "—";
  }
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  const units = ["KB", "MB", "GB", "TB"];
  let value = bytes / 1024;
  let idx = 0;
  while (value >= 1024 && idx < units.length - 1) {
    value /= 1024;
    idx += 1;
  }
  return `${value >= 100 ? value.toFixed(0) : value.toFixed(1)} ${units[idx]}`;
}
