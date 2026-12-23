import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "../api/client";
import {
  banPlayer,
  deopPlayer,
  fetchServerPlayers,
  kickPlayer,
  opPlayer,
  setWhitelistEnabled,
  unbanPlayer,
  whitelistAddPlayer,
  whitelistRemovePlayer,
} from "../api/players";
import type { PlayerFilter, PlayerRecord, ServerPlayersResponse } from "../types/player";
import type { ActiveOperation, RuntimeState } from "../types/server";
import { formatPlaytime } from "../utils/format";
import { PlayerActionModal, type PlayerModalKind } from "./PlayerActionModal";
import { PlayerAvatar } from "./PlayerAvatar";

interface PlayersPanelProps {
  serverId: string;
  runtimeState: RuntimeState;
  activeOperation: ActiveOperation;
  onNavigateToConfigKey: (propertyKey: string) => void;
}

function formatLastSeen(iso: string | null, online: boolean): string {
  if (online) {
    return "Now";
  }
  if (!iso) {
    return "—";
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return "—";
  }
  return date.toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

export function PlayersPanel({
  serverId,
  runtimeState,
  activeOperation,
  onNavigateToConfigKey,
}: PlayersPanelProps) {
  const [data, setData] = useState<ServerPlayersResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<PlayerFilter>("all");
  const [modalState, setModalState] = useState<{
    kind: PlayerModalKind;
    username?: string;
  } | null>(null);
  const prevStateRef = useRef({ runtimeState, activeOperation });

  const loadPlayers = useCallback(
    async (silent = false) => {
      if (!silent) {
        setLoading(true);
      }
      try {
        const res = await fetchServerPlayers(serverId);
        setData(res);
        setError(null);
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Failed to load player data.");
      } finally {
        if (!silent) {
          setLoading(false);
        }
      }
    },
    [serverId],
  );

  useEffect(() => {
    void loadPlayers(false);
  }, [loadPlayers]);

  useEffect(() => {
    const prev = prevStateRef.current;
    prevStateRef.current = { runtimeState, activeOperation };
    if (
      prev.runtimeState !== runtimeState ||
      (prev.activeOperation !== "none" && activeOperation === "none")
    ) {
      void loadPlayers(true);
    }
  }, [runtimeState, activeOperation, loadPlayers]);

  useEffect(() => {
    if (runtimeState !== "running" || modalState !== null) {
      return;
    }
    const timer = window.setInterval(() => {
      void loadPlayers(true);
    }, 10000);
    return () => window.clearInterval(timer);
  }, [runtimeState, modalState, loadPlayers]);

  const actionsBlocked =
    activeOperation !== "none" ||
    runtimeState === "starting" ||
    runtimeState === "stopping" ||
    busyKey !== null;

  async function runDirectAction(
    key: string,
    fn: () => Promise<{ message: string; players_state: ServerPlayersResponse }>,
  ) {
    setBusyKey(key);
    setError(null);
    setFeedback(null);
    try {
      const res = await fn();
      setData(res.players_state);
      setFeedback(res.message);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Player action failed.");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleModalSubmit(username: string, reason?: string) {
    if (!modalState) {
      return;
    }
    setError(null);
    setFeedback(null);
    const res =
      modalState.kind === "kick"
        ? await kickPlayer(serverId, username, reason)
        : modalState.kind === "ban"
          ? await banPlayer(serverId, username, reason)
          : modalState.kind === "whitelist_add"
            ? await whitelistAddPlayer(serverId, username)
            : await opPlayer(serverId, username);
    setData(res.players_state);
    setFeedback(res.message);
  }

  const counts = useMemo(() => {
    const list = data?.players ?? [];
    return {
      all: list.length,
      online: list.filter((p) => p.online).length,
      whitelisted: list.filter((p) => p.whitelisted).length,
      ops: list.filter((p) => p.is_op).length,
      banned: list.filter((p) => p.banned).length,
    };
  }, [data]);

  const filteredPlayers = useMemo(() => {
    const list = data?.players ?? [];
    const term = search.trim().toLowerCase();
    return list.filter((player) => {
      if (filter === "online" && !player.online) return false;
      if (filter === "whitelisted" && !player.whitelisted) return false;
      if (filter === "ops" && !player.is_op) return false;
      if (filter === "banned" && !player.banned) return false;
      if (!term) return true;
      return (
        player.name.toLowerCase().includes(term) ||
        (player.uuid?.toLowerCase().includes(term) ?? false)
      );
    });
  }, [data, filter, search]);

  function renderPlayerActions(player: PlayerRecord, compact = false) {
    const btnPad = compact ? "px-2.5 py-1.5 text-xs" : "px-2.5 py-1 text-xs";
    return (
      <div className="flex flex-wrap items-center gap-1.5">
        {player.online && (
          <button
            type="button"
            disabled={actionsBlocked}
            onClick={() => setModalState({ kind: "kick", username: player.name })}
            className={`rounded-md border border-amber-500/40 bg-amber-500/10 font-medium text-amber-800 hover:bg-amber-500/20 disabled:opacity-40 dark:text-amber-200 ${btnPad}`}
          >
            Kick
          </button>
        )}

        {player.banned ? (
          <button
            type="button"
            disabled={actionsBlocked}
            onClick={() =>
              void runDirectAction(`unban:${player.name}`, () =>
                unbanPlayer(serverId, player.name, player.uuid),
              )
            }
            className={`rounded-md border border-emerald-500/40 bg-emerald-500/10 font-medium text-emerald-700 hover:bg-emerald-500/20 disabled:opacity-40 dark:text-emerald-200 ${btnPad}`}
          >
            Unban
          </button>
        ) : (
          <button
            type="button"
            disabled={actionsBlocked}
            onClick={() => setModalState({ kind: "ban", username: player.name })}
            className={`rounded-md border border-rose-500/40 bg-rose-500/10 font-medium text-rose-700 hover:bg-rose-500/20 disabled:opacity-40 dark:text-rose-200 ${btnPad}`}
          >
            Ban
          </button>
        )}

        {player.is_op ? (
          <button
            type="button"
            disabled={actionsBlocked}
            onClick={() =>
              void runDirectAction(`deop:${player.name}`, () =>
                deopPlayer(serverId, player.name, player.uuid),
              )
            }
            className={`rounded-md border border-vp-border-strong bg-vp-surface-muted font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40 ${btnPad}`}
          >
            Deop
          </button>
        ) : (
          <button
            type="button"
            disabled={actionsBlocked}
            onClick={() =>
              void runDirectAction(`op:${player.name}`, () => opPlayer(serverId, player.name))
            }
            className={`rounded-md border border-vp-accent/40 bg-vp-accent-soft font-medium text-vp-accent hover:bg-vp-accent/25 disabled:opacity-40 ${btnPad}`}
          >
            Op
          </button>
        )}

        {player.whitelisted ? (
          <button
            type="button"
            disabled={actionsBlocked}
            onClick={() =>
              void runDirectAction(`wl-rm:${player.name}`, () =>
                whitelistRemovePlayer(serverId, player.name, player.uuid),
              )
            }
            className={`rounded-md border border-vp-border-strong bg-vp-surface-muted font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40 ${btnPad}`}
          >
            Unwhitelist
          </button>
        ) : (
          <button
            type="button"
            disabled={actionsBlocked}
            onClick={() =>
              void runDirectAction(`wl-add:${player.name}`, () =>
                whitelistAddPlayer(serverId, player.name),
              )
            }
            className={`rounded-md border border-sky-500/40 bg-sky-500/10 font-medium text-sky-700 hover:bg-sky-500/20 disabled:opacity-40 dark:text-sky-200 ${btnPad}`}
          >
            Whitelist
          </button>
        )}
      </div>
    );
  }

  function renderStatusBadges(player: PlayerRecord) {
    return (
      <div className="flex flex-wrap items-center gap-1.5">
        {player.online && (
          <span className="rounded-full bg-emerald-500/12 px-2 py-0.5 text-[11px] font-medium text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300">
            Online
          </span>
        )}
        {player.is_op && (
          <span className="rounded-full bg-vp-accent-soft px-2 py-0.5 text-[11px] font-medium text-vp-accent">
            Operator
          </span>
        )}
        {player.whitelisted && (
          <span className="rounded-full bg-sky-500/12 px-2 py-0.5 text-[11px] font-medium text-sky-700 dark:bg-sky-500/15 dark:text-sky-300">
            Whitelisted
          </span>
        )}
        {player.banned && (
          <span
            title={player.ban_reason ?? "Banned"}
            className="rounded-full bg-rose-500/12 px-2 py-0.5 text-[11px] font-medium text-rose-700 dark:bg-rose-500/15 dark:text-rose-300"
          >
            Banned
          </span>
        )}
        {!player.online && !player.is_op && !player.whitelisted && !player.banned && (
          <span className="text-xs text-vp-subtle">Seen</span>
        )}
      </div>
    );
  }

  if (loading && !data) {
    return (
      <div className="rounded-2xl border border-vp-border bg-vp-surface p-6 text-center text-sm text-vp-muted">
        Loading players...
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-vp-border bg-vp-surface p-4">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="rounded-lg border border-vp-border bg-vp-surface-muted px-3 py-1.5 text-sm font-medium text-vp-text">
            Online:{" "}
            <span className="font-semibold text-emerald-600 dark:text-emerald-300">
              {data?.online_count ?? 0}
            </span>
            <span className="text-vp-muted"> / {data?.max_players ?? 20}</span>
          </div>

          <span
            className={`rounded-full px-2.5 py-1 text-xs font-medium ${
              data?.live_rcon_available
                ? "bg-emerald-500/12 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300"
                : "bg-vp-surface-muted text-vp-text-secondary"
            }`}
          >
            {data?.live_rcon_available ? "Live via RCON" : "Offline file mode"}
          </span>

          <span className="rounded-full bg-vp-surface-muted px-2.5 py-1 text-xs font-medium text-vp-text-secondary">
            {data?.online_mode ? "Online Mode" : "Offline Mode"}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              role="switch"
              aria-checked={data?.whitelist_enabled ?? false}
              disabled={actionsBlocked || !data}
              onClick={() =>
                data &&
                void runDirectAction("wl-toggle", () =>
                  setWhitelistEnabled(serverId, !data.whitelist_enabled),
                )
              }
              className={`inline-flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors disabled:opacity-40 ${
                data?.whitelist_enabled
                  ? "border-sky-500/50 bg-sky-500/12 text-sky-700 hover:bg-sky-500/20 dark:bg-sky-500/15 dark:text-sky-200 dark:hover:bg-sky-500/25"
                  : "border-vp-border-strong bg-vp-surface-muted text-vp-text-secondary hover:bg-vp-elevated"
              }`}
            >
              <span>Whitelist: {data?.whitelist_enabled ? "Enabled" : "Disabled"}</span>
            </button>

            {data?.enforce_whitelist && (
              <span className="rounded bg-vp-surface-muted px-2 py-0.5 text-[11px] font-medium text-vp-text-secondary">
                Enforced
              </span>
            )}

            <button
              type="button"
              onClick={() => onNavigateToConfigKey("enforce-whitelist")}
              className="text-xs font-medium text-vp-accent underline decoration-vp-accent/50 underline-offset-2 hover:text-vp-accent-hover"
            >
              Enforce Whitelist settings &rarr;
            </button>
          </div>

          <button
            type="button"
            disabled={loading}
            onClick={() => void loadPlayers(false)}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
          >
            Refresh
          </button>
        </div>
      </div>

      {data?.rcon_warning && (
        <div
          role="status"
          className="rounded-xl border border-amber-500/35 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-200"
        >
          {data.rcon_warning}
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-sm text-rose-700 dark:text-rose-200"
        >
          {error}
        </div>
      )}

      {feedback && (
        <div
          role="status"
          className="rounded-xl border border-emerald-500/35 bg-emerald-500/10 p-3 text-sm text-emerald-700 dark:text-emerald-200"
        >
          {feedback}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          {(
            [
              { id: "all", label: "All", count: counts.all },
              { id: "online", label: "Online", count: counts.online },
              { id: "whitelisted", label: "Whitelist", count: counts.whitelisted },
              { id: "ops", label: "Operators", count: counts.ops },
              { id: "banned", label: "Banned", count: counts.banned },
            ] as const
          ).map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setFilter(item.id)}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                filter === item.id
                  ? "bg-vp-accent text-white"
                  : "border border-vp-border bg-vp-surface text-vp-text-secondary hover:bg-vp-elevated"
              }`}
            >
              {item.label} ({item.count})
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search player or UUID..."
            aria-label="Search player or UUID"
            className="w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 text-sm text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none sm:w-52"
          />
          <button
            type="button"
            disabled={actionsBlocked}
            onClick={() => setModalState({ kind: "whitelist_add" })}
            className="rounded-lg bg-vp-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-40"
          >
            + Whitelist
          </button>
          <button
            type="button"
            disabled={actionsBlocked}
            onClick={() => setModalState({ kind: "op" })}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
          >
            + Operator
          </button>
          <button
            type="button"
            disabled={actionsBlocked}
            onClick={() => setModalState({ kind: "ban" })}
            className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-500/20 disabled:opacity-40 dark:text-rose-200"
          >
            Ban Player
          </button>
        </div>
      </div>

      {filteredPlayers.length === 0 ? (
        <div className="rounded-2xl border border-vp-border bg-vp-surface p-8 text-center text-sm text-vp-muted">
          {counts.all === 0
            ? "No players recorded yet. Players appear here after joining or being added to whitelist, ops, or bans."
            : "No players match your current filter."}
        </div>
      ) : (
        <>
          <div className="hidden overflow-x-auto rounded-2xl border border-vp-border bg-vp-surface md:block">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-vp-border bg-vp-surface-muted text-xs font-medium text-vp-muted">
                <tr>
                  <th className="px-4 py-3">Player</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Last Seen</th>
                  <th className="px-4 py-3">Playtime</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-vp-border">
                {filteredPlayers.map((player) => (
                  <tr key={player.uuid ?? player.name} className="hover:bg-vp-surface-muted/60">
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-3">
                        <PlayerAvatar name={player.name} avatarUrl={player.avatar_url} size={32} />
                        <div className="min-w-0">
                          <div className="font-medium text-vp-text">{player.name}</div>
                          {player.uuid && (
                            <div className="truncate font-mono text-[11px] text-vp-subtle">
                              {player.uuid}
                            </div>
                          )}
                          {player.banned && player.ban_reason && (
                            <div className="mt-0.5 text-[11px] text-rose-600 dark:text-rose-300/90">
                              Reason: {player.ban_reason}
                            </div>
                          )}
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3">{renderStatusBadges(player)}</td>
                    <td className="px-4 py-3 text-xs text-vp-text-secondary">
                      {formatLastSeen(player.last_seen, player.online)}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-vp-text-secondary">
                      {formatPlaytime(player.playtime_seconds)}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex justify-end">{renderPlayerActions(player)}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="space-y-3 md:hidden">
            {filteredPlayers.map((player) => (
              <div
                key={player.uuid ?? player.name}
                className="space-y-3 rounded-2xl border border-vp-border bg-vp-surface p-4"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="flex min-w-0 items-center gap-3">
                    <PlayerAvatar name={player.name} avatarUrl={player.avatar_url} size={36} />
                    <div className="min-w-0">
                      <div className="truncate font-medium text-vp-text">{player.name}</div>
                      {player.uuid && (
                        <div className="truncate font-mono text-[11px] text-vp-subtle">
                          {player.uuid}
                        </div>
                      )}
                    </div>
                  </div>
                  {renderStatusBadges(player)}
                </div>

                {player.banned && player.ban_reason && (
                  <div className="text-xs text-rose-600 dark:text-rose-300">
                    Reason: {player.ban_reason}
                  </div>
                )}

                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-vp-muted">
                  <span>Last seen: {formatLastSeen(player.last_seen, player.online)}</span>
                  <span>
                    Playtime:{" "}
                    <span className="font-mono text-vp-text-secondary">
                      {formatPlaytime(player.playtime_seconds)}
                    </span>
                  </span>
                </div>

                <div className="border-t border-vp-border pt-2.5">
                  {renderPlayerActions(player, true)}
                </div>
              </div>
            ))}
          </div>
        </>
      )}

      <PlayerActionModal
        open={modalState !== null}
        kind={modalState?.kind ?? "ban"}
        initialUsername={modalState?.username}
        busy={busyKey !== null}
        onClose={() => setModalState(null)}
        onSubmit={handleModalSubmit}
      />
    </div>
  );
}
