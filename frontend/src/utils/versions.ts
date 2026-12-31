import type { StandardServerType } from "../types/server";

export const ALLOWED_TYPE_TRANSITIONS: Record<StandardServerType, readonly StandardServerType[]> = {
  VANILLA: ["VANILLA", "PAPER", "FABRIC", "NEOFORGE", "FORGE"],
  PAPER: ["PAPER", "VANILLA"],
  FABRIC: ["FABRIC"],
  NEOFORGE: ["NEOFORGE"],
  FORGE: ["FORGE"],
};

const SEMVER_RE =
  /^(\d+)\.(\d+)(?:\.(\d+))?(?:[-._](pre|rc|alpha|beta|snapshot)[._-]?(\d*))?$/i;
const SNAPSHOT_RE = /^(\d{2})w(\d{2})([a-z])$/i;

export function getAllowedTargetTypes(currentType: string): StandardServerType[] {
  const upper = currentType.trim().toUpperCase() as StandardServerType;
  const allowed = ALLOWED_TYPE_TRANSITIONS[upper];
  return allowed ? [...allowed] : [upper];
}

export function parseMcVersionKey(version: string): number[] | null {
  const cleaned = version.trim();
  if (!cleaned || cleaned.toUpperCase() === "LATEST") {
    return null;
  }

  const snap = SNAPSHOT_RE.exec(cleaned);
  if (snap) {
    const year = Number.parseInt(snap[1], 10);
    const week = Number.parseInt(snap[2], 10);
    const letter = snap[3].toLowerCase().charCodeAt(0) - "a".charCodeAt(0);
    return year >= 26 ? [year, 0, week, 0, letter] : [1, year, week, 0, letter];
  }

  const match = SEMVER_RE.exec(cleaned);
  if (!match) {
    return null;
  }

  const major = Number.parseInt(match[1], 10);
  const minor = Number.parseInt(match[2], 10);
  const patch = Number.parseInt(match[3] ?? "0", 10);
  const rawTag = (match[4] ?? "").toLowerCase();
  const rawNum = Number.parseInt(match[5] || "0", 10);

  const stageMap: Record<string, number> = {
    snapshot: 0,
    alpha: 1,
    beta: 2,
    pre: 3,
    rc: 4,
    "": 5,
  };
  const stage = stageMap[rawTag] ?? 0;
  return [major, minor, patch, stage, rawNum];
}

export function compareMcVersions(a: string, b: string): number | null {
  const keyA = parseMcVersionKey(a);
  const keyB = parseMcVersionKey(b);
  if (!keyA || !keyB) {
    return null;
  }
  const len = Math.max(keyA.length, keyB.length);
  for (let i = 0; i < len; i += 1) {
    const va = keyA[i] ?? 0;
    const vb = keyB[i] ?? 0;
    if (va < vb) return -1;
    if (va > vb) return 1;
  }
  return 0;
}

export function isBaseVersionUpgradeAllowed(
  currentVersion: string,
  detectedVersion: string | null | undefined,
  targetVersion: string,
): boolean {
  const cur = currentVersion.trim();
  const tgt = targetVersion.trim();
  if (!tgt) return false;
  if (tgt === cur) return true;
  if (tgt.toUpperCase() === "LATEST") return true;

  const baseline = cur.toUpperCase() === "LATEST" ? detectedVersion?.trim() || null : cur;
  if (!baseline) {
    return false;
  }
  const cmp = compareMcVersions(tgt, baseline);
  if (cmp === null || cmp < 0) {
    return false;
  }
  if (detectedVersion?.trim()) {
    const detCmp = compareMcVersions(tgt, detectedVersion.trim());
    if (detCmp !== null && detCmp < 0) {
      return false;
    }
  }
  return true;
}

export function filterAndSortMcVersions(versions: string[], query: string): string[] {
  const needle = query.trim().toLowerCase();
  if (!needle) {
    return versions;
  }
  const prefixMatches: string[] = [];
  const substringMatches: string[] = [];
  for (const ver of versions) {
    const lowered = ver.toLowerCase();
    if (lowered.startsWith(needle)) {
      prefixMatches.push(ver);
    } else if (lowered.includes(needle)) {
      substringMatches.push(ver);
    }
  }
  return [...prefixMatches, ...substringMatches];
}

export interface VersionSeriesMatch {
  seriesValue: string;
  prefix: string;
  matches: string[];
}

export function detectVersionSeries(
  versions: string[],
  query: string,
): VersionSeriesMatch | null {
  const cleaned = query.trim();
  if (!cleaned) {
    return null;
  }
  const explicitWildcard = cleaned.endsWith(".*");
  const base = (explicitWildcard ? cleaned.slice(0, -2) : cleaned).trim();
  if (!base || !/^\d+(?:\.\d+)*$/.test(base)) {
    return null;
  }
  const matches = versions.filter(
    (ver) => ver === base || ver.startsWith(`${base}.`),
  );
  if (matches.length > 1 || (explicitWildcard && matches.length >= 1)) {
    return {
      seriesValue: `${base}.*`,
      prefix: base,
      matches,
    };
  }
  return null;
}
