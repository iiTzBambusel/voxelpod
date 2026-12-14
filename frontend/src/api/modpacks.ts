import { apiRequest } from "./client";
import type {
  ModpackDeployPayload,
  ModpackDetailResponse,
  ModpackPlatform,
  ModpackSearchResponse,
  ModpackSort,
} from "../types/modpack";
import type { Server } from "../types/server";

export interface SearchModpacksParams {
  platform: ModpackPlatform;
  query?: string;
  mc_version?: string;
  loader?: string;
  sort?: ModpackSort;
  page?: number;
  page_size?: number;
}

export async function searchModpacks(params: SearchModpacksParams): Promise<ModpackSearchResponse> {
  const qs = new URLSearchParams();
  qs.set("platform", params.platform);
  if (params.query?.trim()) {
    qs.set("query", params.query.trim());
  }
  if (params.mc_version?.trim()) {
    qs.set("mc_version", params.mc_version.trim());
  }
  if (params.loader?.trim()) {
    qs.set("loader", params.loader.trim());
  }
  if (params.sort) {
    qs.set("sort", params.sort);
  }
  if (params.page) {
    qs.set("page", String(params.page));
  }
  if (params.page_size) {
    qs.set("page_size", String(params.page_size));
  }
  return apiRequest<ModpackSearchResponse>(`/api/modpacks/search?${qs.toString()}`);
}

export async function getModpackDetail(
  platform: ModpackPlatform,
  projectId: string,
): Promise<ModpackDetailResponse> {
  return apiRequest<ModpackDetailResponse>(
    `/api/modpacks/${encodeURIComponent(platform)}/${encodeURIComponent(projectId)}`,
  );
}

export async function deployModpack(payload: ModpackDeployPayload): Promise<Server> {
  return apiRequest<Server>("/api/modpacks/deploy", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
