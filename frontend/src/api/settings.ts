import { apiRequest } from "./client";
import type { AuditSettingsOut } from "../types/audit";
import type { CurseForgeSettingsStatus } from "../types/modpack";

export async function getCurseForgeSettings(): Promise<CurseForgeSettingsStatus> {
  return apiRequest<CurseForgeSettingsStatus>("/api/settings/curseforge");
}

export async function saveCurseForgeKey(
  apiKey: string,
  verify = true,
): Promise<CurseForgeSettingsStatus> {
  return apiRequest<CurseForgeSettingsStatus>("/api/settings/curseforge", {
    method: "PUT",
    body: JSON.stringify({ api_key: apiKey, verify }),
  });
}

export async function deleteCurseForgeKey(): Promise<CurseForgeSettingsStatus> {
  return apiRequest<CurseForgeSettingsStatus>("/api/settings/curseforge", {
    method: "DELETE",
  });
}

export async function getAuditSettings(): Promise<AuditSettingsOut> {
  return apiRequest<AuditSettingsOut>("/api/settings/audit");
}

export async function updateAuditSettings(
  retentionDays: number | null,
): Promise<AuditSettingsOut> {
  return apiRequest<AuditSettingsOut>("/api/settings/audit", {
    method: "PUT",
    body: JSON.stringify({ retention_days: retentionDays }),
  });
}
