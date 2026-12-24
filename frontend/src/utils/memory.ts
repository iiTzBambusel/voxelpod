export const DEFAULT_MODPACK_MEMORY_MB = 6144;

export interface ModpackMemoryDefaultResult {
  memoryMb: number;
  wasCapped: boolean;
}

/**
 * Compute default RAM for a new modpack server (6 GB fallback when platform has no spec),
 * gently capped to <= 80% of host RAM in 512 MB steps.
 */
export function computeDefaultModpackMemoryMb(
  recommendedMb: number | null | undefined,
  hostTotalMemoryMb: number | null | undefined,
): ModpackMemoryDefaultResult {
  const rawBase =
    typeof recommendedMb === "number" && Number.isFinite(recommendedMb) && recommendedMb > 0
      ? recommendedMb
      : DEFAULT_MODPACK_MEMORY_MB;
  const base = Math.max(512, Math.min(65536, Math.round(rawBase)));

  if (
    typeof hostTotalMemoryMb !== "number" ||
    !Number.isFinite(hostTotalMemoryMb) ||
    hostTotalMemoryMb <= 0
  ) {
    return { memoryMb: base, wasCapped: false };
  }

  const maxRecommendedCap = Math.floor((hostTotalMemoryMb * 0.8) / 512) * 512;
  const safeCap = Math.max(512, maxRecommendedCap);

  if (base <= safeCap) {
    return { memoryMb: base, wasCapped: false };
  }

  const target = safeCap >= 2048 ? Math.max(2048, safeCap) : safeCap;
  return {
    memoryMb: Math.max(512, Math.min(65536, target)),
    wasCapped: true,
  };
}
