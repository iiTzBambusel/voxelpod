import { apiRequest } from "./client";
import type {
  InstalledMod,
  ModDetailResponse,
  ModInstallResponse,
  ModPlanResponse,
  ModPlatform,
  ModSearchResponse,
  ModSort,
  ModUpdateCheckResponse,
  ServerModsListResponse,
} from "../types/mods";

export function listServerMods(serverId: string): Promise<ServerModsListResponse> {
  return apiRequest<ServerModsListResponse>(`/api/servers/${encodeURIComponent(serverId)}/mods`);
}

export function searchServerMods(
  serverId: string,
  params: {
    platform: ModPlatform;
    query?: string;
    sort?: ModSort;
    include_client_only?: boolean;
    page?: number;
    page_size?: number;
  },
): Promise<ModSearchResponse> {
  const qs = new URLSearchParams();
  qs.set("platform", params.platform);
  if (params.query) qs.set("query", params.query);
  if (params.sort) qs.set("sort", params.sort);
  if (params.include_client_only) qs.set("include_client_only", "true");
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  return apiRequest<ModSearchResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/mods/search?${qs.toString()}`,
  );
}

export function getServerModDetail(
  serverId: string,
  platform: ModPlatform,
  projectId: string,
): Promise<ModDetailResponse> {
  return apiRequest<ModDetailResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/mods/${encodeURIComponent(platform)}/${encodeURIComponent(projectId)}`,
  );
}

export function planServerModInstall(
  serverId: string,
  payload: {
    platform: ModPlatform;
    project_id: string;
    version_id?: string | null;
  },
): Promise<ModPlanResponse> {
  return apiRequest<ModPlanResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/mods/plan`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function installServerMod(
  serverId: string,
  payload: {
    platform: ModPlatform;
    project_id: string;
    version_id?: string | null;
  },
): Promise<ModInstallResponse> {
  return apiRequest<ModInstallResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/mods/install`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function checkServerModUpdates(serverId: string): Promise<ModUpdateCheckResponse> {
  return apiRequest<ModUpdateCheckResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/mods/check-updates`,
    {
      method: "POST",
    },
  );
}

export function updateServerMod(
  serverId: string,
  modId: string,
  versionId?: string | null,
): Promise<InstalledMod> {
  return apiRequest<InstalledMod>(
    `/api/servers/${encodeURIComponent(serverId)}/mods/${encodeURIComponent(modId)}/update`,
    {
      method: "POST",
      body: JSON.stringify({ version_id: versionId ?? null }),
    },
  );
}

export function toggleServerMod(
  serverId: string,
  payload: {
    mod_id?: string | null;
    filename?: string | null;
    enabled: boolean;
    force?: boolean;
  },
): Promise<InstalledMod> {
  return apiRequest<InstalledMod>(
    `/api/servers/${encodeURIComponent(serverId)}/mods/toggle`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export function removeServerMod(
  serverId: string,
  params: {
    mod_id?: string | null;
    filename?: string | null;
    force?: boolean;
  },
): Promise<void> {
  const qs = new URLSearchParams();
  if (params.mod_id) qs.set("mod_id", params.mod_id);
  if (params.filename) qs.set("filename", params.filename);
  if (params.force) qs.set("force", "true");
  return apiRequest<void>(
    `/api/servers/${encodeURIComponent(serverId)}/mods?${qs.toString()}`,
    {
      method: "DELETE",
    },
  );
}
