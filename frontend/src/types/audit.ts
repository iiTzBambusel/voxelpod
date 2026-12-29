export type AuditCategory =
  | "auth"
  | "server"
  | "console"
  | "config"
  | "backup"
  | "schedule"
  | "player"
  | "files"
  | "mods"
  | "datapacks"
  | "webhook"
  | "settings"
  | "security";

export type AuditOutcome = "success" | "failure" | "denied";

export type AuditActorType = "user" | "cli" | "scheduler" | "anonymous";

export interface AuditLogEntry {
  id: number;
  created_at: string;
  category: AuditCategory | string;
  action: string;
  outcome: AuditOutcome | string;
  actor_type: AuditActorType | string;
  actor_id: string | null;
  actor_name: string | null;
  server_id: string | null;
  target_type: string | null;
  target_id: string | null;
  target_label: string | null;
  ip_address: string | null;
  summary: string;
  details: Record<string, unknown> | null;
}

export interface AuditLogListResponse {
  items: AuditLogEntry[];
  total: number;
  page: number;
  page_size: number;
  retention_days: number;
  retention_override: boolean;
  default_retention_days: number;
  max_rows: number;
}

export interface AuditSettingsOut {
  retention_days: number;
  default_retention_days: number;
  is_override: boolean;
  max_rows: number;
}
