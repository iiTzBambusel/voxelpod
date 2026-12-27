import type { ModpackPlatform } from "./modpack";
import type { JvmFlagsPreset, ServerType } from "./server";

export type ImportKind = "world_only" | "full_server";
export type WorldLayout =
  | "vanilla_integrated"
  | "paper_split"
  | "single_dimension"
  | "mixed";
export type ImportTargetMode = "base" | "modpack";
export type ImportSuggestionSource =
  | "voxelpod_backup"
  | "modpack_manifest"
  | "world_and_loader"
  | "heuristics";

export interface ImportSuggestion {
  target_mode: ImportTargetMode;
  mc_type: ServerType | null;
  mc_version: string | null;
  image: string | null;
  modpack_platform: ModpackPlatform | null;
  modpack_project_id: string | null;
  modpack_slug: string | null;
  modpack_name: string | null;
  modpack_version_id: string | null;
  modpack_version_name: string | null;
  source: ImportSuggestionSource;
  source_label: string;
  confidence: "high" | "medium" | "low";
}

export interface ImportAnalysisResponse {
  import_id: string;
  filename: string;
  import_kind: ImportKind;
  world_name: string;
  source_world_layout: WorldLayout;
  file_count: number;
  extracted_bytes: number;
  has_server_properties: boolean;
  mods_count: number;
  plugins_count: number;
  datapacks_count: number;
  has_kubejs: boolean;
  has_player_lists: boolean;
  ignored_files: string[];
  detected_properties: Record<string, string>;
  suggested_name: string;
  suggestion: ImportSuggestion | null;
  warnings: string[];
}

export interface ImportFinalizeRequest {
  name: string;
  target_mode: ImportTargetMode;
  mc_type: ServerType;
  mc_version: string;
  modpack_platform?: ModpackPlatform;
  modpack_project_id?: string;
  modpack_slug?: string | null;
  modpack_name?: string | null;
  modpack_version_id?: string | null;
  modpack_version_name?: string | null;
  keep_config_overrides?: boolean;
  memory_mb: number;
  use_aikar_flags: boolean;
  jvm_flags_preset?: JvmFlagsPreset;
  mc_log_retention_days?: number;
  host_port?: number | null;
  image: string;
  auto_start: boolean;
  accept_eula: true;
}
