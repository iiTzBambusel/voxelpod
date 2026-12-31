import type { InitialGameSettings, JvmFlagsPreset } from "./server";

export type ModpackPlatform = "modrinth" | "curseforge" | "ftb";
export type ModpackSort = "downloads" | "updated" | "newest" | "relevance";
export type MemoryRecommendationSource = "platform" | "default";

export interface CurseForgeSettingsStatus {
  configured: boolean;
  updated_at: string | null;
}

export interface ModpackSummary {
  platform: ModpackPlatform;
  project_id: string;
  slug: string;
  name: string;
  summary: string;
  author: string | null;
  icon_url: string | null;
  website_url: string | null;
  downloads: number;
  mc_versions: string[];
  loaders: string[];
  updated_at: string | null;
}

export interface ModpackSearchResponse {
  platform: ModpackPlatform;
  items: ModpackSummary[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  curseforge_configured: boolean;
  resolved_mc_versions?: string[];
  version_filter_truncated?: boolean;
}

export interface ModpackVersion {
  version_id: string;
  version_name: string;
  mc_versions: string[];
  loaders: string[];
  release_type: "release" | "beta" | "alpha";
  published_at: string | null;
  recommended_java_image: string | null;
  recommended_memory_mb: number | null;
  minimum_memory_mb: number | null;
}

export interface ModpackDetailResponse {
  platform: ModpackPlatform;
  project_id: string;
  slug: string;
  name: string;
  summary: string;
  author: string | null;
  icon_url: string | null;
  website_url: string | null;
  downloads: number;
  mc_versions: string[];
  loaders: string[];
  latest_version: ModpackVersion | null;
  versions: ModpackVersion[];
  recommended_java_image: string;
  recommended_memory_mb: number;
  minimum_memory_mb: number | null;
  memory_recommendation_source: MemoryRecommendationSource;
}

export interface ModpackDeployPayload {
  platform: ModpackPlatform;
  project_id: string;
  slug?: string | null;
  modpack_name: string;
  version_id: string | null;
  version_name: string | null;
  mc_version?: string | null;
  server_name: string;
  memory_mb: number;
  use_aikar_flags?: boolean;
  jvm_flags_preset?: JvmFlagsPreset;
  mc_log_retention_days?: number;
  host_port: number | null;
  image: string;
  accept_eula: true;
  auto_start: boolean;
  game_settings?: InitialGameSettings;
}
