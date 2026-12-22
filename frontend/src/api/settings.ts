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

export interface SystemLogStatus {
  available: boolean;
  file_count: number;
  total_bytes: number;
  max_bytes_per_file: number;
  backup_count: number;
  max_total_bytes: number;
  updated_at: string | null;
  retention_days: number;
  default_retention_days: number;
  is_override: boolean;
}

export const SYSTEM_LOGS_DOWNLOAD_URL = "/api/system/logs/download";

export async function getSystemLogStatus(): Promise<SystemLogStatus> {
  return apiRequest<SystemLogStatus>("/api/system/logs");
}

export async function updateSystemLogRetention(
  retentionDays: number | null,
): Promise<SystemLogStatus> {
  return apiRequest<SystemLogStatus>("/api/system/logs/retention", {
    method: "PUT",
    body: JSON.stringify({ retention_days: retentionDays }),
  });
}
