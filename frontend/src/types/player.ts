import type { RuntimeState } from "./server";

export type PlayerActionMode = "live_rcon" | "offline_files";

export type PlayerFilter = "all" | "online" | "whitelisted" | "ops" | "banned";

export interface PlayerRecord {
  name: string;
  uuid: string | null;
  online: boolean;
  whitelisted: boolean;
  is_op: boolean;
  op_level: number | null;
  banned: boolean;
  ban_reason: string | null;
  banned_at: string | null;
  banned_by: string | null;
  last_seen: string | null;
  playtime_seconds: number | null;
  avatar_url: string | null;
}

export interface ServerPlayersResponse {
  server_id: string;
  runtime_state: RuntimeState;
  live_rcon_available: boolean;
  rcon_warning: string | null;
  online_mode: boolean;
  whitelist_enabled: boolean;
  enforce_whitelist: boolean;
  online_count: number;
  max_players: number;
  players: PlayerRecord[];
}

export interface PlayerActionResponse {
  mode: PlayerActionMode;
  message: string;
  players_state: ServerPlayersResponse;
}
