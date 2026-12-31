import type { ReadOnlyReason } from "./files";

export type ModPlatform = "modrinth" | "curseforge";
export type ModSort = "downloads" | "updated" | "newest" | "relevance";
export type ModEnvironmentSide = "server_and_client" | "server_only" | "client_only" | "unknown";
export type ModDependencyType = "required" | "optional" | "incompatible" | "embedded";
export type ModIneligibleReason = "not_modloader" | "modpack_managed";
export type ModReleaseType = "release" | "beta" | "alpha";

export interface ModDependentRef {
  mod_id: string;
  name: string;
  platform: ModPlatform;
  project_id: string;
}

export interface InstalledMod {
  kind: "managed" | "unmanaged";
  id: string | null;
  filename: string;
  disk_filename: string;
  enabled: boolean;
  file_size_bytes: number;
  modified_at: string | null;
  platform: ModPlatform | null;
  project_id: string | null;
  slug: string | null;
  name: string;
  author: string | null;
  icon_url: string | null;
  website_url: string | null;
  version_id: string | null;
  version_name: string | null;
  mc_version: string | null;
  loader: string | null;
  installed_as_dependency: boolean;
  installed_at: string | null;
  updated_at: string | null;
  dependents: ModDependentRef[];
}

export interface ServerModsListResponse {
  server_id: string;
  eligible: boolean;
  ineligible_reason: ModIneligibleReason | null;
  loader: string | null;
  configured_mc_version: string;
  resolved_mc_version: string | null;
  version_unresolved: boolean;
  read_only: boolean;
  read_only_reason: ReadOnlyReason | null;
  curseforge_configured: boolean;
  mods: InstalledMod[];
}

export interface ModSearchItem {
  platform: ModPlatform;
  project_id: string;
  slug: string;
  name: string;
  summary: string;
  author: string | null;
  icon_url: string | null;
  website_url: string | null;
  downloads: number;
  environment_side: ModEnvironmentSide;
  updated_at: string | null;
  installed: boolean;
  installed_version_name: string | null;
}

export interface ModSearchResponse {
  platform: ModPlatform;
  items: ModSearchItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  curseforge_configured: boolean;
  client_side_filter_best_effort: boolean;
}

export interface ModVersionOut {
  version_id: string;
  version_name: string;
  release_type: ModReleaseType;
  published_at: string | null;
  filename: string;
  file_size_bytes: number;
  download_allowed: boolean;
  mc_versions: string[];
  loaders: string[];
}

export interface ModDetailResponse {
  platform: ModPlatform;
  project_id: string;
  slug: string;
  name: string;
  summary: string;
  author: string | null;
  icon_url: string | null;
  website_url: string | null;
  downloads: number;
  environment_side: ModEnvironmentSide;
  versions: ModVersionOut[];
}

export interface ModPlanItem {
  platform: ModPlatform;
  project_id: string;
  slug: string;
  name: string;
  version_id: string;
  version_name: string;
  filename: string;
  file_size_bytes: number;
  icon_url: string | null;
  website_url: string | null;
  download_allowed: boolean;
  manual_download_url: string | null;
  already_installed: boolean;
  is_primary: boolean;
  is_update: boolean;
  current_version_name: string | null;
}

export interface ModPlanHint {
  platform: ModPlatform;
  project_id: string;
  name: string;
  dependency_type: ModDependencyType;
  website_url: string | null;
  already_installed: boolean;
}

export interface ModPlanResponse {
  primary: ModPlanItem;
  dependencies: ModPlanItem[];
  optional_dependencies: ModPlanHint[];
  incompatible_mods: ModPlanHint[];
  blocked_items: ModPlanItem[];
  can_install: boolean;
}

export interface ModInstallResponse {
  installed: InstalledMod[];
  skipped_dependencies: string[];
}

export interface ModUpdateCandidate {
  mod_id: string;
  name: string;
  platform: ModPlatform;
  project_id: string;
  current_version_id: string;
  current_version_name: string;
  latest_version_id: string;
  latest_version_name: string;
  latest_filename: string;
  latest_file_size_bytes: number;
  published_at: string | null;
  download_allowed: boolean;
  manual_download_url: string | null;
}

export interface ModUpdateCheckResponse {
  checked_at: string;
  checked_count: number;
  updates: ModUpdateCandidate[];
  warnings: string[];
}
