import type { InstalledMod, ModPlatform, ModUpdateCandidate } from "../types/mods";
import type { Server } from "../types/server";

const MODLOADER_TYPES = new Set(["FABRIC", "NEOFORGE", "FORGE"]);

export type ModsFilterKind = "all" | "managed" | "unmanaged" | "disabled" | "updates";

export function isServerEligibleForMods(
  server: Pick<Server, "mc_type" | "modpack_platform">,
): boolean {
  if (server.modpack_platform !== null) {
    return false;
  }
  return MODLOADER_TYPES.has(server.mc_type.trim().toUpperCase());
}

export function formatModLoaderLabel(loader: string | null | undefined): string {
  const lowered = (loader ?? "").trim().toLowerCase();
  if (lowered === "neoforge") return "NeoForge";
  if (lowered === "fabric") return "Fabric";
  if (lowered === "forge") return "Forge";
  return loader ?? "—";
}

export function formatModPlatformLabel(platform: ModPlatform | null | undefined): string {
  if (platform === "modrinth") return "Modrinth";
  if (platform === "curseforge") return "CurseForge";
  return "—";
}

export function filterInstalledMods(
  mods: readonly InstalledMod[],
  options: {
    query: string;
    filter: ModsFilterKind;
    updatesByModId: ReadonlyMap<string, ModUpdateCandidate>;
  },
): InstalledMod[] {
  const needle = options.query.trim().toLowerCase();
  return mods.filter((mod) => {
    if (options.filter === "managed" && mod.kind !== "managed") {
      return false;
    }
    if (options.filter === "unmanaged" && mod.kind !== "unmanaged") {
      return false;
    }
    if (options.filter === "disabled" && mod.enabled) {
      return false;
    }
    if (options.filter === "updates" && (!mod.id || !options.updatesByModId.has(mod.id))) {
      return false;
    }
    if (!needle) {
      return true;
    }
    return (
      mod.name.toLowerCase().includes(needle) ||
      mod.filename.toLowerCase().includes(needle) ||
      (mod.author?.toLowerCase().includes(needle) ?? false)
    );
  });
}

export function countAvailableUpdates(
  mods: readonly InstalledMod[],
  updatesByModId: ReadonlyMap<string, ModUpdateCandidate>,
): number {
  let count = 0;
  for (const mod of mods) {
    if (mod.id && updatesByModId.has(mod.id)) {
      count += 1;
    }
  }
  return count;
}
