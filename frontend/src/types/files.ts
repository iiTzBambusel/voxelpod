export type ReadOnlyReason = "managed_config_editor" | "server_running" | "server_busy";

export interface FileBreadcrumb {
  name: string;
  path: string;
}

export interface FileEntry {
  name: string;
  path: string;
  is_dir: boolean;
  size_bytes: number | null;
  modified_at: string | null;
  read_only: boolean;
  managed_hint: "config_editor" | null;
  is_world_path: boolean;
  editable: boolean;
}

export interface FileListResponse {
  exists: boolean;
  current_path: string;
  breadcrumbs: FileBreadcrumb[];
  entries: FileEntry[];
  truncated: boolean;
  max_upload_bytes: number;
  max_edit_bytes: number;
  world_name: string;
  free_disk_bytes: number;
  read_only_mode: boolean;
  runtime_state: string;
}

export interface FileContentResponse {
  path: string;
  name: string;
  content: string;
  size_bytes: number;
  modified_at: string | null;
  writable: boolean;
  read_only_reason: ReadOnlyReason | null;
  managed_hint: "config_editor" | null;
}

export interface FileBulkDeleteResponse {
  deleted_count: number;
  deleted_paths: string[];
}
