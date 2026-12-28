import { hasTranslationKey, type TranslateFn, type TranslationParams } from "../i18n/index.ts";
import type { JvmFlagsPreset } from "../types/server";

function tr(t: TranslateFn | undefined, key: string, fallback: string, params?: TranslationParams): string {
  return t && hasTranslationKey(key) ? t(key, params) : fallback;
}

export const MIN_JVM_HEADROOM_MB = 512;
export const MAX_JVM_HEADROOM_MB = 4096;

export function calculateContainerHeadroomMb(memoryMb: number): number {
  const safeMb = Number.isFinite(memoryMb) && memoryMb > 0 ? memoryMb : 0;
  return Math.min(MAX_JVM_HEADROOM_MB, Math.max(MIN_JVM_HEADROOM_MB, Math.floor(safeMb / 4)));
}

export function calculateContainerLimitMb(memoryMb: number): number {
  const safeMb = Number.isFinite(memoryMb) && memoryMb > 0 ? memoryMb : 0;
  return safeMb + calculateContainerHeadroomMb(safeMb);
}

export interface JvmPresetMetadata {
  value: JvmFlagsPreset;
  label: string;
  badgeLabel: string;
  summary: string;
  gcType: string;
  minJavaMajor: number | null;
  javaAndMc: string;
  bestFor: string;
}

export const JVM_PRESET_OPTIONS: ReadonlyArray<JvmPresetMetadata> = [
  {
    value: "none",
    label: "Default (Standard JVM)",
    badgeLabel: "",
    summary:
      "Dynamic startup heap (Xms = 25% of RAM, up to 2 GB) growing up to Xmx. Ideal for small Vanilla/testing servers.",
    gcType: "JVM Default",
    minJavaMajor: null,
    javaAndMc: "Any",
    bestFor: "Small Vanilla servers (< 4 GB RAM) or low idle RAM usage",
  },
  {
    value: "aikar",
    label: "Aikar's Flags (G1GC)",
    badgeLabel: "Aikar's Flags",
    summary:
      "Pre-allocated heap (Xms = Xmx) with battle-tested G1GC tuning. Works on Java 8, 17, 21, and 25.",
    gcType: "G1GC",
    minJavaMajor: 8,
    javaAndMc: "Java 8+ (All MC)",
    bestFor: "Java 8–16 legacy servers (MC <= 1.16) or conservative G1GC tuning (>= 4 GB)",
  },
  {
    value: "meowice",
    label: "MeowIce Flags (G1GC · Java 17+)",
    badgeLabel: "MeowIce Flags",
    summary:
      "Modernized G1GC preset for Java 17–25 / MC 1.18+ (enables Compact Object Headers automatically on Java 24/25).",
    gcType: "G1GC",
    minJavaMajor: 17,
    javaAndMc: "Java 17+ (MC 1.18+)",
    bestFor: "Most modern Paper, Fabric, NeoForge & Forge servers (4–20 GB)",
  },
  {
    value: "meowice_zgc",
    label: "Generational ZGC (MeowIce · Java 21+)",
    badgeLabel: "MeowIce ZGC",
    summary:
      "Ultra-low pause-time ZGC with dynamic SoftMaxHeapSize (Memory - 2 GB) for Java 21+ / MC 1.20.5+. Best on large heaps (16–32 GB+) and 8+ CPU cores.",
    gcType: "Generational ZGC",
    minJavaMajor: 21,
    javaAndMc: "Java 21+ (MC 1.20.5+)",
    bestFor: "High-RAM modded/SMP servers (16–32 GB+) on 8+ CPU cores",
  },
];

export function getJvmPresetMeta(preset: JvmFlagsPreset, t?: TranslateFn): JvmPresetMetadata {
  const base = JVM_PRESET_OPTIONS.find((item) => item.value === preset) ?? JVM_PRESET_OPTIONS[0];
  if (!t) {
    return base;
  }
  const p = `server.jvm_presets.${base.value}`;
  return {
    ...base,
    label: tr(t, `${p}.label`, base.label),
    badgeLabel: base.badgeLabel ? tr(t, `${p}.badge_label`, base.badgeLabel) : "",
    summary: tr(t, `${p}.summary`, base.summary),
    gcType: tr(t, `${p}.gc_type`, base.gcType),
    javaAndMc: tr(t, `${p}.java_and_mc`, base.javaAndMc),
    bestFor: tr(t, `${p}.best_for`, base.bestFor),
  };
}

export function getJvmPresetOptions(t?: TranslateFn): ReadonlyArray<JvmPresetMetadata> {
  return JVM_PRESET_OPTIONS.map((item) => getJvmPresetMeta(item.value, t));
}

export function isPreAllocatedJvmPreset(preset: JvmFlagsPreset): boolean {
  return preset !== "none";
}

export function getJvmPresetBadgeLabel(preset: JvmFlagsPreset): string {
  return getJvmPresetMeta(preset).badgeLabel;
}

export function parseImageJavaMajor(image: string): number | null {
  const idx = image.indexOf(":");
  if (idx < 0) return null;
  const tag = image.slice(idx + 1).trim().toLowerCase();
  if (tag === "latest") return 25;
  const match = /^java(\d+)(?:$|-)/.exec(tag);
  if (match) {
    return Number.parseInt(match[1], 10);
  }
  return null;
}

export function isJvmPresetCompatibleWithImage(
  preset: JvmFlagsPreset,
  image: string,
  t?: TranslateFn,
): { compatible: boolean; reason: string | null } {
  const major = parseImageJavaMajor(image);
  if (major === null) {
    return { compatible: true, reason: null };
  }
  if (preset === "meowice" && major < 17) {
    return {
      compatible: false,
      reason: tr(
        t,
        "server.jvm_presets.errors.meowice_java17",
        "MeowIce Flags require Java 17+ (MC 1.18+). Switch Java Runtime to Java 17/21/Latest or choose Aikar's Flags.",
      ),
    };
  }
  if (preset === "meowice_zgc" && major < 21) {
    return {
      compatible: false,
      reason: tr(
        t,
        "server.jvm_presets.errors.meowice_zgc_java21",
        "Generational ZGC (MeowIce) requires Java 21+ (MC 1.20.5+). Switch Java Runtime to Java 21/Latest or choose MeowIce/Aikar's Flags.",
      ),
    };
  }
  return { compatible: true, reason: null };
}

export function isArm64Arch(arch: string | null | undefined): boolean {
  if (!arch) return false;
  const lowered = arch.trim().toLowerCase();
  return lowered === "aarch64" || lowered === "arm64" || lowered.startsWith("armv8");
}

export function getRecommendedJvmPreset(params: {
  memoryMb: number;
  image: string;
  mcType?: string;
  hostCpuCores?: number | null;
}): JvmFlagsPreset {
  const { memoryMb, image, hostCpuCores } = params;
  const major = parseImageJavaMajor(image);

  if (memoryMb < 4096) {
    return "none";
  }
  if (
    memoryMb >= 24576 &&
    (hostCpuCores === null || hostCpuCores === undefined || hostCpuCores >= 8) &&
    (major === null || major >= 21)
  ) {
    return "meowice_zgc";
  }
  if (major === null || major >= 17) {
    return "meowice";
  }
  return "aikar";
}

export function getJvmPresetWarnings(
  params: {
    preset: JvmFlagsPreset;
    memoryMb: number;
    image: string;
    hostCpuCores?: number | null;
    hostArch?: string | null;
  },
  t?: TranslateFn,
): { hardError: string | null; softWarnings: string[] } {
  const { preset, memoryMb, image, hostCpuCores, hostArch } = params;
  const compat = isJvmPresetCompatibleWithImage(preset, image, t);
  const hardError = compat.compatible ? null : compat.reason;
  const softWarnings: string[] = [];

  if (preset === "aikar" || preset === "meowice") {
    if (memoryMb > 0 && memoryMb < 4096) {
      softWarnings.push(
        tr(
          t,
          "server.jvm_presets.warnings.under_4gb",
          "Under 4 GB RAM, Default (Standard JVM) is usually sufficient and avoids pre-allocating the full heap.",
        ),
      );
    }
    if (preset === "aikar" && memoryMb > 16384) {
      softWarnings.push(
        tr(
          t,
          "server.jvm_presets.warnings.aikar_over_16gb",
          "For large heaps (> 16 GB), G1GC pause times can grow. Consider Generational ZGC on Java 21+ if you have 8+ CPU cores.",
        ),
      );
    }
  }

  if (preset === "meowice_zgc") {
    if (memoryMb > 0 && memoryMb < 16384) {
      softWarnings.push(
        tr(
          t,
          "server.jvm_presets.warnings.zgc_under_16gb",
          "Generational ZGC is designed for large heaps (16–32 GB+) and reserves ~2 GB headroom via SoftMaxHeapSize. MeowIce Flags (G1GC) is usually faster below 16 GB.",
        ),
      );
    }
    if (hostCpuCores !== null && hostCpuCores !== undefined && hostCpuCores < 8) {
      softWarnings.push(
        tr(
          t,
          "server.jvm_presets.warnings.zgc_low_cores",
          `Host reports ${hostCpuCores} CPU cores. ZGC runs concurrent GC threads and can be slower than G1GC on hosts with fewer than 8 CPU cores.`,
          { cores: hostCpuCores },
        ),
      );
    }
    softWarnings.push(
      tr(
        t,
        "server.jvm_presets.warnings.zgc_itzg_version",
        "Requires itzg/minecraft-server 2026.11.0+ (or :latest). Older cached images ignore USE_MEOWICE_ZGC_FLAGS and fall back to G1GC.",
      ),
    );
  }

  if ((preset === "meowice" || preset === "meowice_zgc") && isArm64Arch(hostArch)) {
    softWarnings.push(
      tr(
        t,
        "server.jvm_presets.warnings.arm64",
        "ARM64 host detected: itzg automatically disables x86-only flags, though a few minor SIMD flags may behave differently than on x86_64. If startup fails, switch to Aikar's Flags.",
      ),
    );
  }

  return { hardError, softWarnings };
}
