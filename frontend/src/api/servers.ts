import { apiRequest } from "./client";
import type {
  CommandResponse,
  HostResourcesResponse,
  ListServersParams,
  Server,
  ServerConfigResponse,
  ServerConfigUpdatePayload,
  ServerCrashDetail,
  ServerCrashListResponse,
  ServerCreatePayload,
  ServerListResponse,
  ServerMetaResponse,
  ServerOverviewMetricsResponse,
  ServerStatsResponse,
  ServerType,
  ServerUpdatePayload,
  VersionCatalogResponse,
} from "../types/server";

export function fetchServerMeta(): Promise<ServerMetaResponse> {
  return apiRequest<ServerMetaResponse>("/api/servers/meta");
}

export function fetchHostResources(): Promise<HostResourcesResponse> {
  return apiRequest<HostResourcesResponse>("/api/servers/resources");
}

export function fetchServerMetrics(): Promise<ServerOverviewMetricsResponse> {
  return apiRequest<ServerOverviewMetricsResponse>("/api/servers/metrics");
}

export function reorderServers(serverIds: string[]): Promise<{ server_ids: string[] }> {
  return apiRequest<{ server_ids: string[] }>("/api/servers/order", {
    method: "PUT",
    body: JSON.stringify({ server_ids: serverIds }),
  });
}

export function fetchServerStats(serverId: string): Promise<ServerStatsResponse> {
  return apiRequest<ServerStatsResponse>(`/api/servers/${encodeURIComponent(serverId)}/stats`);
}

export function fetchServerConfig(serverId: string): Promise<ServerConfigResponse> {
  return apiRequest<ServerConfigResponse>(`/api/servers/${encodeURIComponent(serverId)}/config`);
}

export function updateServerConfig(
  serverId: string,
  payload: ServerConfigUpdatePayload,
): Promise<ServerConfigResponse> {
  return apiRequest<ServerConfigResponse>(`/api/servers/${encodeURIComponent(serverId)}/config`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function fetchServerVersions(mcType: ServerType): Promise<VersionCatalogResponse> {
  return apiRequest<VersionCatalogResponse>(
    `/api/servers/versions?mc_type=${encodeURIComponent(mcType)}`,
  );
}

export function listServers(params: ListServersParams = {}): Promise<ServerListResponse> {
  const query = new URLSearchParams();
  if (params.search && params.search.trim()) {
    query.set("search", params.search.trim());
  }
  if (params.status) {
    query.set("status", params.status);
  }
  if (params.mc_type) {
    query.set("mc_type", params.mc_type);
  }
  if (params.sort) {
    query.set("sort", params.sort);
  }
  if (params.order) {
    query.set("order", params.order);
  }
  if (params.page) {
    query.set("page", String(params.page));
  }
  if (params.page_size) {
    query.set("page_size", String(params.page_size));
  }
  const qs = query.toString();
  return apiRequest<ServerListResponse>(qs ? `/api/servers?${qs}` : "/api/servers");
}

export function getServer(serverId: string): Promise<Server> {
  return apiRequest<Server>(`/api/servers/${encodeURIComponent(serverId)}`);
}

export function createServer(payload: ServerCreatePayload): Promise<Server> {
  return apiRequest<Server>("/api/servers", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateServer(serverId: string, payload: ServerUpdatePayload): Promise<Server> {
  return apiRequest<Server>(`/api/servers/${encodeURIComponent(serverId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteServer(serverId: string, deleteData: boolean): Promise<void> {
  const qs = deleteData ? "?delete_data=true" : "";
  return apiRequest<void>(`/api/servers/${encodeURIComponent(serverId)}${qs}`, {
    method: "DELETE",
  });
}

export function startServer(serverId: string): Promise<Server> {
  return apiRequest<Server>(`/api/servers/${encodeURIComponent(serverId)}/start`, {
    method: "POST",
  });
}

export function stopServer(serverId: string): Promise<Server> {
  return apiRequest<Server>(`/api/servers/${encodeURIComponent(serverId)}/stop`, {
    method: "POST",
  });
}

export function restartServer(serverId: string): Promise<Server> {
  return apiRequest<Server>(`/api/servers/${encodeURIComponent(serverId)}/restart`, {
    method: "POST",
  });
}

export function sendServerCommand(serverId: string, command: string): Promise<CommandResponse> {
  return apiRequest<CommandResponse>(`/api/servers/${encodeURIComponent(serverId)}/command`, {
    method: "POST",
    body: JSON.stringify({ command }),
  });
}

export function buildConsoleWsUrl(serverId: string): string {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}/api/servers/${encodeURIComponent(serverId)}/console/ws`;
}

export function fetchServerCrashes(serverId: string): Promise<ServerCrashListResponse> {
  return apiRequest<ServerCrashListResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/crashes`,
  );
}

export function fetchServerCrashDetail(
  serverId: string,
  crashId: string,
): Promise<ServerCrashDetail> {
  return apiRequest<ServerCrashDetail>(
    `/api/servers/${encodeURIComponent(serverId)}/crashes/${encodeURIComponent(crashId)}`,
  );
}

export function deleteServerCrash(serverId: string, crashId: string): Promise<void> {
  return apiRequest<void>(
    `/api/servers/${encodeURIComponent(serverId)}/crashes/${encodeURIComponent(crashId)}`,
    { method: "DELETE" },
  );
}

export function clearServerCrashes(serverId: string): Promise<void> {
  return apiRequest<void>(`/api/servers/${encodeURIComponent(serverId)}/crashes`, {
    method: "DELETE",
  });
}
