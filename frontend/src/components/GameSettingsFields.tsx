import type { DifficultyType, GamemodeType, InitialGameSettings } from "../types/server";

interface GameSettingsFieldsProps {
  value: InitialGameSettings;
  onChange: (next: InitialGameSettings) => void;
  fieldErrors: Record<string, string>;
  onClearError: (field: string) => void;
  idPrefix?: string;
}

export function GameSettingsFields({
  value,
  onChange,
  fieldErrors,
  onClearError,
  idPrefix = "gs",
}: GameSettingsFieldsProps) {
  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-300">
        Optional initial <code className="text-emerald-300">server.properties</code> settings applied
        before the first world launch. You can change any of these later in the Config tab.
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div>
          <label
            htmlFor={`${idPrefix}-gamemode`}
            className="block text-sm font-medium text-slate-200"
          >
            Gamemode
          </label>
          <select
            id={`${idPrefix}-gamemode`}
            value={value.gamemode}
            onChange={(e) => onChange({ ...value, gamemode: e.target.value as GamemodeType })}
            className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-emerald-500 focus:outline-none"
          >
            <option value="survival">Survival</option>
            <option value="creative">Creative</option>
            <option value="adventure">Adventure</option>
            <option value="spectator">Spectator</option>
          </select>
        </div>

        <div>
          <label
            htmlFor={`${idPrefix}-difficulty`}
            className="block text-sm font-medium text-slate-200"
          >
            Difficulty
          </label>
          <select
            id={`${idPrefix}-difficulty`}
            value={value.difficulty}
            onChange={(e) => onChange({ ...value, difficulty: e.target.value as DifficultyType })}
            className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-emerald-500 focus:outline-none"
          >
            <option value="peaceful">Peaceful</option>
            <option value="easy">Easy</option>
            <option value="normal">Normal</option>
            <option value="hard">Hard</option>
          </select>
        </div>

        <div>
          <label
            htmlFor={`${idPrefix}-max-players`}
            className="block text-sm font-medium text-slate-200"
          >
            Max Players
          </label>
          <input
            id={`${idPrefix}-max-players`}
            type="number"
            min={1}
            max={10000}
            value={value.max_players}
            onChange={(e) => {
              onChange({ ...value, max_players: Number.parseInt(e.target.value, 10) || 0 });
              onClearError("max_players");
            }}
            className={`mt-1.5 block w-full rounded-lg border bg-slate-950 px-3 py-2 text-sm text-white focus:outline-none ${
              fieldErrors.max_players
                ? "border-rose-500 focus:border-rose-500"
                : "border-slate-700 focus:border-emerald-500"
            }`}
          />
          {fieldErrors.max_players && (
            <p className="mt-1 text-xs text-rose-400">{fieldErrors.max_players}</p>
          )}
        </div>

        <div>
          <label
            htmlFor={`${idPrefix}-view-distance`}
            className="block text-sm font-medium text-slate-200"
          >
            View Distance (chunks)
          </label>
          <input
            id={`${idPrefix}-view-distance`}
            type="number"
            min={3}
            max={32}
            value={value.view_distance}
            onChange={(e) => {
              onChange({ ...value, view_distance: Number.parseInt(e.target.value, 10) || 0 });
              onClearError("view_distance");
            }}
            className={`mt-1.5 block w-full rounded-lg border bg-slate-950 px-3 py-2 text-sm text-white focus:outline-none ${
              fieldErrors.view_distance
                ? "border-rose-500 focus:border-rose-500"
                : "border-slate-700 focus:border-emerald-500"
            }`}
          />
          {fieldErrors.view_distance && (
            <p className="mt-1 text-xs text-rose-400">{fieldErrors.view_distance}</p>
          )}
        </div>
      </div>

      <div>
        <label htmlFor={`${idPrefix}-motd`} className="block text-sm font-medium text-slate-200">
          Message of the Day (MOTD)
        </label>
        <input
          id={`${idPrefix}-motd`}
          type="text"
          maxLength={256}
          value={value.motd}
          onChange={(e) => {
            onChange({ ...value, motd: e.target.value });
            onClearError("motd");
          }}
          className={`mt-1.5 block w-full rounded-lg border bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:outline-none ${
            fieldErrors.motd
              ? "border-rose-500 focus:border-rose-500"
              : "border-slate-700 focus:border-emerald-500"
          }`}
        />
        {fieldErrors.motd && <p className="mt-1 text-xs text-rose-400">{fieldErrors.motd}</p>}
      </div>

      <div>
        <label htmlFor={`${idPrefix}-seed`} className="block text-sm font-medium text-slate-200">
          World Seed (optional)
        </label>
        <input
          id={`${idPrefix}-seed`}
          type="text"
          maxLength={128}
          placeholder="Leave blank for random world seed"
          value={value.level_seed}
          onChange={(e) => {
            onChange({ ...value, level_seed: e.target.value });
            onClearError("level_seed");
          }}
          className={`mt-1.5 block w-full rounded-lg border bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:outline-none ${
            fieldErrors.level_seed
              ? "border-rose-500 focus:border-rose-500"
              : "border-slate-700 focus:border-emerald-500"
          }`}
        />
        {fieldErrors.level_seed && (
          <p className="mt-1 text-xs text-rose-400">{fieldErrors.level_seed}</p>
        )}
      </div>

      <label className="flex items-center gap-2.5 text-sm text-slate-300">
        <input
          type="checkbox"
          checked={value.pvp}
          onChange={(e) => onChange({ ...value, pvp: e.target.checked })}
          className="h-4 w-4 rounded accent-emerald-500"
        />
        Enable Player vs. Player (PvP)
      </label>
    </div>
  );
}
