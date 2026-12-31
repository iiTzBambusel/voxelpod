import type { ReadOnlyReason } from "./files";

export type DatapackPlatform = "modrinth" | "curseforge";
export type DatapackSort = "downloads" | "updated" | "newest" | "relevance";
export type DatapackEntryType = "archive" | "directory";
export type DatapackDependencyType = "required" | "optional" | "incompatible" | "embedded";
export type DatapackReleaseType = "release" | "beta" | "alpha";

export interface DatapackDependentRef {
  datapack_id: string;
  name: string;
  platform: DatapackPlatform;
  project_id: string;
}

export interface InstalledDatapack {
  kind: "managed" | "unmanaged";
  entry_type: DatapackEntryType;
  can_toggle: boolean;
  id: string | null;
  filename: string;
  disk_filename: string;
  enabled: boolean;
  file_size_bytes: number;
  modified_at: string | null;
  platform: DatapackPlatform | null;
  project_id: string | null;
  slug: string | null;
  name: string;
  author: string | null;
  icon_url: string | null;
  website_url: string | null;
  version_id: string | null;
  version_name: string | null;
  mc_version: string | null;
  installed_as_dependency: boolean;
  installed_at: string | null;
  updated_at: string | null;
  dependents: DatapackDependentRef[];
}

export interface ServerDatapacksListResponse {
  server_id: string;
  world_name: string;
  world_exists: boolean;
  configured_mc_version: string;
  resolved_mc_version: string | null;
  version_unresolved: boolean;
  read_only: boolean;
  read_only_reason: ReadOnlyReason | null;
  curseforge_configured: boolean;
  datapacks: InstalledDatapack[];
}

export interface DatapackSearchItem {
  platform: DatapackPlatform;
  project_id: string;
  slug: string;
  name: string;
  summary: string;
  author: string | null;
  icon_url: string | null;
  website_url: string | null;
  downloads: number;
  updated_at: string | null;
  installed: boolean;
  installed_version_name: string | null;
}

export interface DatapackSearchResponse {
  platform: DatapackPlatform;
  items: DatapackSearchItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  curseforge_configured: boolean;
}

export interface DatapackVersionOut {
  version_id: string;
  version_name: string;
  release_type: DatapackReleaseType;
  published_at: string | null;
  filename: string;
  file_size_bytes: number;
  download_allowed: boolean;
  mc_versions: string[];
}

export interface DatapackDetailResponse {
  platform: DatapackPlatform;
  project_id: string;
  slug: string;
  name: string;
  summary: string;
  author: string | null;
  icon_url: string | null;
  website_url: string | null;
  downloads: number;
  versions: DatapackVersionOut[];
}

export interface DatapackPlanItem {
  platform: DatapackPlatform;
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

export interface DatapackPlanHint {
  platform: DatapackPlatform;
  project_id: string;
  name: string;
  dependency_type: DatapackDependencyType;
  website_url: string | null;
  already_installed: boolean;
}

export interface DatapackPlanResponse {
  primary: DatapackPlanItem;
  dependencies: DatapackPlanItem[];
  optional_dependencies: DatapackPlanHint[];
  incompatible_datapacks: DatapackPlanHint[];
  blocked_items: DatapackPlanItem[];
  can_install: boolean;
}

export interface DatapackInstallResponse {
  installed: InstalledDatapack[];
  skipped_dependencies: string[];
}

export interface DatapackUpdateCandidate {
  datapack_id: string;
  name: string;
  platform: DatapackPlatform;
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

export interface DatapackUpdateCheckResponse {
  checked_at: string;
  world_name: string;
  updates: DatapackUpdateCandidate[];
}
