import type { PlayerActionResponse, ServerPlayersResponse } from "../types/player";
import { apiRequest } from "./client";

export function fetchServerPlayers(serverId: string): Promise<ServerPlayersResponse> {
  return apiRequest<ServerPlayersResponse>(`/api/servers/${encodeURIComponent(serverId)}/players`);
}

export function kickPlayer(
  serverId: string,
  username: string,
  reason?: string,
): Promise<PlayerActionResponse> {
  return apiRequest<PlayerActionResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/players/kick`,
    {
      method: "POST",
      body: JSON.stringify({ username, reason: reason?.trim() || null }),
    },
  );
}

export function banPlayer(
  serverId: string,
  username: string,
  reason?: string,
): Promise<PlayerActionResponse> {
  return apiRequest<PlayerActionResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/players/ban`,
    {
      method: "POST",
      body: JSON.stringify({ username, reason: reason?.trim() || null }),
    },
  );
}

export function unbanPlayer(
  serverId: string,
  username: string,
  uuid?: string | null,
): Promise<PlayerActionResponse> {
  return apiRequest<PlayerActionResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/players/unban`,
    {
      method: "POST",
      body: JSON.stringify({ username, uuid: uuid ?? null }),
    },
  );
}

export function opPlayer(serverId: string, username: string): Promise<PlayerActionResponse> {
  return apiRequest<PlayerActionResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/players/op`,
    {
      method: "POST",
      body: JSON.stringify({ username }),
    },
  );
}

export function deopPlayer(
  serverId: string,
  username: string,
  uuid?: string | null,
): Promise<PlayerActionResponse> {
  return apiRequest<PlayerActionResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/players/deop`,
    {
      method: "POST",
      body: JSON.stringify({ username, uuid: uuid ?? null }),
    },
  );
}

export function whitelistAddPlayer(
  serverId: string,
  username: string,
): Promise<PlayerActionResponse> {
  return apiRequest<PlayerActionResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/players/whitelist/add`,
    {
      method: "POST",
      body: JSON.stringify({ username }),
    },
  );
}

export function whitelistRemovePlayer(
  serverId: string,
  username: string,
  uuid?: string | null,
): Promise<PlayerActionResponse> {
  return apiRequest<PlayerActionResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/players/whitelist/remove`,
    {
      method: "POST",
      body: JSON.stringify({ username, uuid: uuid ?? null }),
    },
  );
}

export function setWhitelistEnabled(
  serverId: string,
  enabled: boolean,
): Promise<PlayerActionResponse> {
  return apiRequest<PlayerActionResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/players/whitelist`,
    {
      method: "PUT",
      body: JSON.stringify({ enabled }),
    },
  );
}
