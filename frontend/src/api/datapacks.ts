import { apiRequest } from "./client";
import type {
  DatapackDetailResponse,
  DatapackInstallResponse,
  DatapackPlanResponse,
  DatapackPlatform,
  DatapackSearchResponse,
  DatapackSort,
  DatapackUpdateCheckResponse,
  InstalledDatapack,
  ServerDatapacksListResponse,
} from "../types/datapacks";

export function listServerDatapacks(serverId: string): Promise<ServerDatapacksListResponse> {
  return apiRequest<ServerDatapacksListResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/datapacks`,
  );
}

export function searchServerDatapacks(
  serverId: string,
  params: {
    platform: DatapackPlatform;
    query?: string;
    sort?: DatapackSort;
    page?: number;
    page_size?: number;
  },
): Promise<DatapackSearchResponse> {
  const qs = new URLSearchParams();
  qs.set("platform", params.platform);
  if (params.query) qs.set("query", params.query);
  if (params.sort) qs.set("sort", params.sort);
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  return apiRequest<DatapackSearchResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/datapacks/search?${qs.toString()}`,
  );
}

export function getServerDatapackDetail(
  serverId: string,
  platform: DatapackPlatform,
  projectId: string,
): Promise<DatapackDetailResponse> {
  return apiRequest<DatapackDetailResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/datapacks/${encodeURIComponent(platform)}/${encodeURIComponent(projectId)}`,
  );
}

export function planServerDatapackInstall(
  serverId: string,
  payload: {
    platform: DatapackPlatform;
    project_id: string;
    version_id?: string | null;
  },
): Promise<DatapackPlanResponse> {
  return apiRequest<DatapackPlanResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/datapacks/plan`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function installServerDatapack(
  serverId: string,
  payload: {
    platform: DatapackPlatform;
    project_id: string;
    version_id?: string | null;
  },
): Promise<DatapackInstallResponse> {
  return apiRequest<DatapackInstallResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/datapacks/install`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function checkServerDatapackUpdates(
  serverId: string,
): Promise<DatapackUpdateCheckResponse> {
  return apiRequest<DatapackUpdateCheckResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/datapacks/check-updates`,
    {
      method: "POST",
    },
  );
}

export function updateServerDatapack(
  serverId: string,
  datapackId: string,
  versionId?: string | null,
): Promise<InstalledDatapack> {
  return apiRequest<InstalledDatapack>(
    `/api/servers/${encodeURIComponent(serverId)}/datapacks/${encodeURIComponent(datapackId)}/update`,
    {
      method: "POST",
      body: JSON.stringify({ version_id: versionId ?? null }),
    },
  );
}

export function toggleServerDatapack(
  serverId: string,
  payload: {
    datapack_id?: string | null;
    filename?: string | null;
    enabled: boolean;
    force?: boolean;
  },
): Promise<InstalledDatapack> {
  return apiRequest<InstalledDatapack>(
    `/api/servers/${encodeURIComponent(serverId)}/datapacks/toggle`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export function removeServerDatapack(
  serverId: string,
  params: {
    datapack_id?: string | null;
    filename?: string | null;
    force?: boolean;
  },
): Promise<void> {
  const qs = new URLSearchParams();
  if (params.datapack_id) qs.set("datapack_id", params.datapack_id);
  if (params.filename) qs.set("filename", params.filename);
  if (params.force) qs.set("force", "true");
  return apiRequest<void>(
    `/api/servers/${encodeURIComponent(serverId)}/datapacks?${qs.toString()}`,
    {
      method: "DELETE",
    },
  );
}
