export type StandardServerType = "VANILLA" | "PAPER" | "FORGE" | "NEOFORGE" | "FABRIC";
export type ModpackServerType = "MODRINTH" | "AUTO_CURSEFORGE" | "FTBA";
export type ServerType = StandardServerType | ModpackServerType;
export type JvmFlagsPreset = "none" | "aikar" | "meowice" | "meowice_zgc";
export type GamemodeType = "survival" | "creative" | "adventure" | "spectator";
export type DifficultyType = "peaceful" | "easy" | "normal" | "hard";

export type RuntimeState =
  | "not_created"
  | "stopped"
  | "starting"
  | "running"
  | "stopping"
  | "crashed"
  | "error";

export type CrashCauseCode =
  | "container_oom"
  | "java_heap_oom"
  | "java_version_mismatch"
  | "eula_not_accepted"
  | "port_in_use"
  | "world_corrupt"
  | "mod_or_plugin_error"
  | "startup_failed"
  | "unknown";

export interface ServerCrash {
  id: string;
  server_id: string;
  container_id: string | null;
  occurred_at: string;
  exit_code: number | null;
  oom_killed: boolean;
  cause_code: CrashCauseCode;
  cause_summary: string | null;
  log_available: boolean;
  log_line_count: number;
  log_truncated: boolean;
}

export interface ServerCrashDetail extends ServerCrash {
  log_content: string;
}

export interface ServerCrashListResponse {
  server_id: string;
  items: ServerCrash[];
  total: number;
}

export type ActiveOperation =
  | "none"
  | "creating"
  | "recreating"
  | "backing_up"
  | "restoring"
  | "deleting"
  | "managing_mods"
  | "managing_datapacks";

export interface Server {
  id: string;
  name: string;
  mc_type: ServerType | string;
  mc_version: string;
  detected_mc_version: string | null;
  modpack_platform: "modrinth" | "curseforge" | "ftb" | null;
  modpack_project_id: string | null;
  modpack_slug: string | null;
  modpack_name: string | null;
  modpack_version_id: string | null;
  modpack_version_name: string | null;
  image: string;
  memory_mb: number;
  use_aikar_flags: boolean;
  jvm_flags_preset: JvmFlagsPreset;
  pre_upgrade_backup_failed: boolean;
  last_oom_killed: boolean;
  sort_order: number;
  mc_log_retention_days: number;
  host_port: number;
  container_id: string | null;
  runtime_state: RuntimeState;
  runtime_health: string | null;
  last_exit_code: number | null;
  last_error: string | null;
  last_crash_cause?: CrashCauseCode | null;
  last_crash_at?: string | null;
  crash_count?: number;
  active_operation: ActiveOperation;
  operation_started_at: string | null;
  eula_accepted_at: string;
  created_at: string;
  updated_at: string;
  motd?: string | null;
}

export interface ServerListResponse {
  items: Server[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  counts_by_state: Record<string, number>;
}

export interface HostMemorySummary {
  host_total_memory_mb: number | null;
  allocated_running_memory_mb: number;
  allocated_total_memory_mb: number;
  warning_threshold_percent: number;
  confirm_threshold_percent: number;
  running_allocated_percent: number | null;
  overcommit_warning: boolean;
}

export interface HostResourcesResponse {
  available: boolean;
  cpu_percent: number;
  cpu_cores: number;
  memory_total_mb: number | null;
  memory_used_mb: number | null;
  memory_available_mb: number | null;
  memory_percent: number;
  disk_total_bytes: number | null;
  disk_used_bytes: number | null;
  disk_free_bytes: number | null;
  disk_percent: number;
  allocated_running_memory_mb: number;
  allocated_total_memory_mb: number;
  warning_threshold_percent: number;
  confirm_threshold_percent: number;
  running_allocated_percent: number | null;
  overcommit_warning: boolean;
  recorded_at: string;
}

export interface ServerStatsResponse {
  available: boolean;
  runtime_state: RuntimeState;
  cpu_percent: number;
  memory_usage_bytes: number;
  memory_limit_bytes: number;
  memory_percent: number;
  configured_memory_mb: number;
  online_cpus: number;
  recorded_at: string | null;
}

export interface ServerConfigResponse {
  exists: boolean;
  properties: Record<string, string>;
  locked_keys: string[];
  locked_values: Record<string, string>;
  hidden_keys: string[];
  restart_required: boolean;
}

export interface ServerConfigUpdatePayload {
  properties: Record<string, string>;
  remove_keys?: string[];
}

export interface InitialGameSettings {
  max_players: number;
  gamemode: GamemodeType;
  difficulty: DifficultyType;
  pvp: boolean;
  motd: string;
  level_seed: string;
  view_distance: number;
}

export interface ServerMetaResponse {
  port_range: string;
  next_available_port: number | null;
  supported_types: ServerType[];
  default_image: string;
  mc_bind_address: string;
  host_memory?: HostMemorySummary;
  host_cpu_cores?: number;
  host_arch?: string;
  disk_free_bytes?: number | null;
}

export interface VersionCatalogResponse {
  mc_type: ServerType;
  latest: string | null;
  versions: string[];
  source: "live" | "cache" | "fallback";
}

export interface ServerCreatePayload {
  name: string;
  mc_type: ServerType;
  mc_version: string;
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

export interface ServerUpdatePayload {
  name?: string;
  mc_type?: ServerType;
  mc_version?: string;
  memory_mb?: number;
  use_aikar_flags?: boolean;
  jvm_flags_preset?: JvmFlagsPreset;
  mc_log_retention_days?: number;
  host_port?: number;
  image?: string;
  modpack_version_id?: string | null;
  modpack_version_name?: string | null;
  confirm_upgrade?: boolean;
  skip_pre_upgrade_backup?: boolean;
}

export interface CommandResponse {
  command: string;
  output: string;
  executed_at: string;
}

export interface ListServersParams {
  search?: string;
  status?: string;
  mc_type?: string;
  sort?: "custom" | "created_at" | "name" | "host_port" | "runtime_state" | "memory_mb";
  order?: "asc" | "desc";
  page?: number;
  page_size?: number;
}

export interface ServerOverviewMetrics {
  memory_usage_bytes: number;
  memory_limit_bytes: number;
  memory_percent: number;
  configured_memory_mb: number;
  players_online: number | null;
  players_max: number | null;
  online_players: string[];
  disk_usage_bytes: number | null;
}

export interface ServerOverviewMetricsResponse {
  items: Record<string, ServerOverviewMetrics>;
  recorded_at: string;
}
