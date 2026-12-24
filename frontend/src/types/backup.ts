export type BackupMode = "live" | "cold";
export type BackupArchiveMode = "live" | "cold" | "offline";
export type BackupTrigger = "manual" | "scheduled" | "pre_rollback" | "pre_upgrade";
export type BackupStatus = "running" | "completed" | "failed";

export interface BackupConfig {
  id: string;
  server_id: string;
  name: string;
  mode: BackupMode;
  max_backups: number;
  exclude_paths: string[];
  before_commands: string[];
  after_commands: string[];
  created_at: string;
  updated_at: string;
}

export interface BackupConfigPayload {
  name: string;
  mode: BackupMode;
  max_backups: number;
  exclude_paths: string[];
  before_commands: string[];
  after_commands: string[];
}

export interface BackupServerMetadata {
  mc_type: string;
  mc_version: string;
  detected_mc_version: string | null;
  image: string;
  modpack_platform: string | null;
  modpack_project_id: string | null;
  modpack_slug: string | null;
  modpack_name: string | null;
  modpack_version_id: string | null;
  modpack_version_name: string | null;
}

export interface Backup {
  id: string;
  server_id: string;
  config_id: string | null;
  config_name: string | null;
  filename: string;
  trigger: BackupTrigger;
  mode: BackupArchiveMode;
  status: BackupStatus;
  restart_after: boolean;
  note: string | null;
  size_bytes: number | null;
  uncompressed_bytes: number | null;
  sha256: string | null;
  server_metadata: BackupServerMetadata | null;
  error_message: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface BackupListResponse {
  items: Backup[];
  free_disk_bytes: number;
}

export interface BackupCreatePayload {
  config_id?: string | null;
  note?: string | null;
  skip_countdown?: boolean;
}

export interface BackupRestorePayload {
  create_pre_rollback_backup: boolean;
  restart_after_restore: boolean;
}

export type ScheduleAction =
  | "start_server"
  | "restart_server"
  | "shutdown_server"
  | "backup_server"
  | "custom_command";

export type ScheduleType = "interval" | "daily" | "every_x_days" | "weekly";
export type IntervalUnit = "minutes" | "hours" | "days";

export interface FileTreeNode {
  name: string;
  path: string;
  is_dir: boolean;
  has_children: boolean;
  size_bytes: number | null;
  children: FileTreeNode[] | null;
}

export interface ServerFileTreeResponse {
  exists: boolean;
  base_path: string;
  entries: FileTreeNode[];
  truncated: boolean;
}

export interface ServerSchedule {
  id: string;
  server_id: string;
  name: string;
  action: ScheduleAction;
  backup_config_id: string | null;
  backup_config_name: string | null;
  custom_command: string | null;
  schedule_type: ScheduleType;
  interval_value: number | null;
  interval_unit: IntervalUnit | null;
  time_of_day: string | null;
  day_of_week: number | null;
  days_of_week: number[] | null;
  enabled: boolean;
  delete_after_execution: boolean;
  last_run_at: string | null;
  last_status: string | null;
  last_error: string | null;
  next_run_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ServerSchedulePayload {
  name: string;
  action: ScheduleAction;
  backup_config_id?: string | null;
  custom_command?: string | null;
  schedule_type: ScheduleType;
  interval_value?: number | null;
  interval_unit?: IntervalUnit | null;
  time_of_day?: string | null;
  day_of_week?: number | null;
  days_of_week?: number[] | null;
  enabled: boolean;
  delete_after_execution: boolean;
}
