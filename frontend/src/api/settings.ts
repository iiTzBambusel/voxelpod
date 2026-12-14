import { apiRequest } from "./client";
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
