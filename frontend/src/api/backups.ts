import { apiRequest } from "./client";
import type {
  Backup,
  BackupConfig,
  BackupConfigPayload,
  BackupCreatePayload,
  BackupListResponse,
  BackupRestorePayload,
  ServerFileTreeResponse,
} from "../types/backup";

export function listBackupConfigs(serverId: string): Promise<BackupConfig[]> {
  return apiRequest<BackupConfig[]>(`/api/servers/${encodeURIComponent(serverId)}/backup-configs`);
}

export function createBackupConfig(
  serverId: string,
  payload: BackupConfigPayload,
): Promise<BackupConfig> {
  return apiRequest<BackupConfig>(`/api/servers/${encodeURIComponent(serverId)}/backup-configs`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateBackupConfig(
  serverId: string,
  configId: string,
  payload: Partial<BackupConfigPayload>,
): Promise<BackupConfig> {
  return apiRequest<BackupConfig>(
    `/api/servers/${encodeURIComponent(serverId)}/backup-configs/${encodeURIComponent(configId)}`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export function deleteBackupConfig(serverId: string, configId: string): Promise<void> {
  return apiRequest<void>(
    `/api/servers/${encodeURIComponent(serverId)}/backup-configs/${encodeURIComponent(configId)}`,
    { method: "DELETE" },
  );
}

export function listBackups(serverId: string): Promise<BackupListResponse> {
  return apiRequest<BackupListResponse>(`/api/servers/${encodeURIComponent(serverId)}/backups`);
}

export function createBackup(serverId: string, payload: BackupCreatePayload = {}): Promise<Backup> {
  return apiRequest<Backup>(`/api/servers/${encodeURIComponent(serverId)}/backups`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function restoreBackup(
  serverId: string,
  backupId: string,
  payload: BackupRestorePayload,
): Promise<Backup> {
  return apiRequest<Backup>(
    `/api/servers/${encodeURIComponent(serverId)}/backups/${encodeURIComponent(backupId)}/restore`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function deleteBackup(serverId: string, backupId: string): Promise<void> {
  return apiRequest<void>(
    `/api/servers/${encodeURIComponent(serverId)}/backups/${encodeURIComponent(backupId)}`,
    { method: "DELETE" },
  );
}

export function getBackupDownloadUrl(serverId: string, backupId: string): string {
  return `/api/servers/${encodeURIComponent(serverId)}/backups/${encodeURIComponent(backupId)}/download`;
}

export function getServerFileTree(
  serverId: string,
  path = "",
  depth = 1,
): Promise<ServerFileTreeResponse> {
  const params = new URLSearchParams();
  if (path) {
    params.set("path", path);
  }
  params.set("depth", String(depth));
  return apiRequest<ServerFileTreeResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/files/tree?${params.toString()}`,
  );
}
