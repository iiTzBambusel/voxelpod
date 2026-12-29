import type {
  DatapackPlatform,
  DatapackUpdateCandidate,
  InstalledDatapack,
} from "../types/datapacks.ts";

export type DatapacksFilterKind = "all" | "managed" | "unmanaged" | "disabled" | "updates";

export function formatDatapackPlatformLabel(platform: DatapackPlatform | null | undefined): string {
  if (platform === "modrinth") return "Modrinth";
  if (platform === "curseforge") return "CurseForge";
  return "";
}

export function countAvailableDatapackUpdates(
  datapacks: InstalledDatapack[],
  updatesById: Map<string, DatapackUpdateCandidate>,
): number {
  let count = 0;
  for (const dp of datapacks) {
    if (dp.id && updatesById.has(dp.id)) {
      count += 1;
    }
  }
  return count;
}

export function filterInstalledDatapacks(
  datapacks: InstalledDatapack[],
  options: {
    query: string;
    filter: DatapacksFilterKind;
    updatesById: Map<string, DatapackUpdateCandidate>;
  },
): InstalledDatapack[] {
  const cleanedQuery = options.query.trim().toLowerCase();
  return datapacks.filter((dp) => {
    if (options.filter === "managed" && dp.kind !== "managed") {
      return false;
    }
    if (options.filter === "unmanaged" && dp.kind !== "unmanaged") {
      return false;
    }
    if (options.filter === "disabled" && dp.enabled) {
      return false;
    }
    if (options.filter === "updates" && (!dp.id || !options.updatesById.has(dp.id))) {
      return false;
    }
    if (!cleanedQuery) {
      return true;
    }
    return (
      dp.name.toLowerCase().includes(cleanedQuery) ||
      dp.filename.toLowerCase().includes(cleanedQuery) ||
      (dp.author ?? "").toLowerCase().includes(cleanedQuery)
    );
  });
}
