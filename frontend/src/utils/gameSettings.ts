import type { InitialGameSettings } from "../types/server";

export const DEFAULT_GAME_SETTINGS: InitialGameSettings = {
  max_players: 20,
  gamemode: "survival",
  difficulty: "easy",
  pvp: true,
  motd: "A Minecraft Server",
  level_seed: "",
  view_distance: 10,
};

export function validateGameSettings(settings: InitialGameSettings): Record<string, string> {
  const errors: Record<string, string> = {};
  if (
    !Number.isFinite(settings.max_players) ||
    settings.max_players < 1 ||
    settings.max_players > 10000
  ) {
    errors.max_players = "Max Players must be between 1 and 10000.";
  }
  if (
    !Number.isFinite(settings.view_distance) ||
    settings.view_distance < 3 ||
    settings.view_distance > 32
  ) {
    errors.view_distance = "View Distance must be between 3 and 32 chunks.";
  }
  if (settings.motd.length > 256 || /[\r\n\0]/.test(settings.motd)) {
    errors.motd = "MOTD must be a single line up to 256 characters.";
  }
  if (settings.level_seed.length > 128 || /[\r\n\0]/.test(settings.level_seed)) {
    errors.level_seed = "World Seed must be a single line up to 128 characters.";
  }
  return errors;
}
