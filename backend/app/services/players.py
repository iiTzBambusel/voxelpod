"""Minecraft player management service (live RCON + safe offline JSON/properties)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.models.server import Server
from app.providers.base import RuntimeState
from app.schemas.player import (
    PlayerActionMode,
    PlayerActionResponse,
    PlayerRecord,
    ServerPlayersResponse,
    compute_offline_uuid,
    normalize_mc_uuid,
    validate_mc_reason,
    validate_mc_username,
)
from app.security.crypto import SecretCipher
from app.security.paths import PathSecurityError, resolve_within_root, validate_server_id
from app.services.mojang import (
    MojangPlayerNotFoundError,
    MojangProfileService,
    MojangUpstreamError,
)
from app.services.secrets import get_encrypted_secret
from app.services.server_manager import (
    ServerConflictError,
    ServerManager,
    ServerNotFoundError,
    ServerOperationError,
    rcon_secret_key,
)
from app.services.server_properties import read_server_properties, write_server_properties

logger = logging.getLogger("voxelpod.players")

MAX_PLAYER_JSON_BYTES = 2 * 1024 * 1024
MAX_STATS_JSON_BYTES = 512 * 1024

_UUID_DAT_RE = re.compile(
    r"^([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.dat$",
    re.IGNORECASE,
)
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_MC_COLOR_RE = re.compile(r"§.")
_LIST_HEADER_RE = re.compile(
    r"There are\s+(\d+)\s*(?:of a max of\s+|out of maximum\s+|/\s*)(\d+)\s+players online:?\s*(.*)",
    re.IGNORECASE | re.DOTALL,
)
_ONLINE_ENTRY_WITH_UUID_RE = re.compile(r"^([A-Za-z0-9_]{1,16})\s*\(([0-9a-fA-F-]{32,36})\)$")

_RCON_NOT_FOUND_PHRASES = (
    "that player does not exist",
    "no player was found",
    "unknown player",
    "player is not banned",
    "player is not whitelisted",
    "nothing changed. the player already",
)


class PlayerValidationError(ValueError):
    """Raised when player input or file bounds fail validation."""


class PlayerNotFoundError(LookupError):
    """Raised when a target player cannot be resolved."""


class PlayerUpstreamError(RuntimeError):
    """Raised when an upstream lookup (e.g. Mojang API) fails."""


def strip_mc_formatting(text: str) -> str:
    """Strip ANSI escape sequences and Minecraft section-sign formatting codes."""
    without_ansi = _ANSI_RE.sub("", text)
    return _MC_COLOR_RE.sub("", without_ansi)


def parse_rcon_list_output(
    raw: str,
) -> tuple[int, int | None, list[tuple[str, str | None]]] | None:
    """Parse RCON 'list uuids' or 'list' output into (online_count, max_players, entries)."""
    cleaned = strip_mc_formatting(raw).strip()
    match = _LIST_HEADER_RE.search(cleaned)
    if match is None:
        return None

    online_count = int(match.group(1))
    max_players = int(match.group(2))
    tail = match.group(3).strip()
    entries: list[tuple[str, str | None]] = []

    if tail:
        for token in tail.split(","):
            item = token.strip()
            if not item:
                continue
            uuid_match = _ONLINE_ENTRY_WITH_UUID_RE.fullmatch(item)
            if uuid_match is not None:
                raw_name, raw_uuid = uuid_match.group(1), uuid_match.group(2)
                try:
                    name = validate_mc_username(raw_name)
                    player_uuid = normalize_mc_uuid(raw_uuid)
                except ValueError:
                    continue
                entries.append((name, player_uuid))
            else:
                try:
                    name = validate_mc_username(item)
                except ValueError:
                    continue
                entries.append((name, None))

    return online_count, max_players, entries


def parse_playtime_seconds(payload: object) -> int | None:
    """Extract total playtime in seconds from Minecraft's stats/<uuid>.json payload."""
    if not isinstance(payload, dict):
        return None

    ticks: object = None
    stats = payload.get("stats")
    if isinstance(stats, dict):
        custom = stats.get("minecraft:custom")
        if isinstance(custom, dict):
            if "minecraft:play_time" in custom:
                ticks = custom.get("minecraft:play_time")
            elif "minecraft:play_one_minute" in custom:
                ticks = custom.get("minecraft:play_one_minute")
    if ticks is None and "stat.playOneMinute" in payload:
        ticks = payload.get("stat.playOneMinute")

    if isinstance(ticks, bool) or not isinstance(ticks, int) or ticks < 0:
        return None
    return ticks // 20


def avatar_url_for_uuid(player_uuid: str | None) -> str | None:
    """Return the authenticated VoxelPod avatar proxy URL for online-mode UUIDs."""
    if not player_uuid:
        return None
    try:
        canonical = normalize_mc_uuid(player_uuid)
        parsed = uuid.UUID(canonical)
    except ValueError:
        return None
    if parsed.version == 3:
        return None
    return f"/api/players/avatar/{canonical}"


def _is_offline_uuid(player_uuid: str) -> bool:
    try:
        return uuid.UUID(player_uuid).version == 3
    except ValueError:
        return False


def _uuid_matches_mode(player_uuid: str, online_mode: bool) -> bool:
    return (not _is_offline_uuid(player_uuid)) if online_mode else _is_offline_uuid(player_uuid)


def _resolve_server_dir(data_dir: Path, server_id: str, *, create: bool) -> Path:
    clean_id = validate_server_id(server_id)
    servers_root = resolve_within_root(data_dir, "servers", allow_symlinks=False)
    if create:
        servers_root.mkdir(parents=True, exist_ok=True)
    server_dir = resolve_within_root(servers_root, clean_id, allow_symlinks=False)
    if create:
        server_dir.mkdir(parents=True, exist_ok=True)
    return server_dir


def read_json_list_file(server_dir: Path, filename: str) -> list[dict[str, Any]]:
    """Safely read a Minecraft JSON array file (whitelist.json, ops.json, etc.)."""
    target = resolve_within_root(server_dir, filename, allow_symlinks=False)
    if not target.exists():
        return []
    if not target.is_file():
        raise PathSecurityError(f"Expected regular file for '{filename}'.")
    if target.stat().st_size > MAX_PLAYER_JSON_BYTES:
        raise PlayerValidationError(f"Player data file '{filename}' exceeds maximum allowed size.")
    try:
        raw_text = target.read_text(encoding="utf-8", errors="replace")
        parsed: Any = json.loads(raw_text)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Failed to parse %s: %s", filename, exc)
        return []
    if not isinstance(parsed, list):
        logger.warning("Expected JSON list in %s, got %s", filename, type(parsed).__name__)
        return []
    return [entry for entry in parsed if isinstance(entry, dict)]


def write_json_list_file(
    server_dir: Path,
    filename: str,
    entries: list[dict[str, Any]],
) -> None:
    """Atomically write a Minecraft JSON array file inside server_dir."""
    target = resolve_within_root(server_dir, filename, allow_symlinks=False)
    payload = json.dumps(entries, indent=2, ensure_ascii=False) + "\n"

    tmp_name = f".voxelpod-players.tmp.{secrets.token_hex(6)}"
    tmp_path = resolve_within_root(server_dir, tmp_name, allow_symlinks=False)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW

    fd = os.open(tmp_path, flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def read_playerdata_last_seen(server_dir: Path, level_name: str) -> dict[str, datetime]:
    """Read last-seen timestamps from <level-name>/playerdata/<uuid>.dat mtimes."""
    try:
        playerdata_dir = resolve_within_root(
            server_dir,
            level_name,
            "playerdata",
            allow_symlinks=False,
        )
    except PathSecurityError:
        return {}

    if not playerdata_dir.is_dir():
        return {}

    result: dict[str, datetime] = {}
    try:
        with os.scandir(playerdata_dir) as it:
            for entry in it:
                if entry.is_symlink():
                    continue
                match = _UUID_DAT_RE.fullmatch(entry.name)
                if match is None:
                    continue
                try:
                    stat_res = entry.stat(follow_symlinks=False)
                    canonical_uuid = normalize_mc_uuid(match.group(1))
                except (OSError, ValueError):
                    continue
                result[canonical_uuid] = datetime.fromtimestamp(stat_res.st_mtime, tz=UTC)
    except OSError:
        return {}

    return result


def read_stats_playtime(
    server_dir: Path,
    level_name: str,
    target_uuids: set[str],
) -> dict[str, int]:
    """Read total playtime in seconds from <level-name>/stats/<uuid>.json."""
    if not target_uuids:
        return {}

    try:
        stats_dir = resolve_within_root(
            server_dir,
            level_name,
            "stats",
            allow_symlinks=False,
        )
    except PathSecurityError:
        return {}

    if not stats_dir.is_dir():
        return {}

    result: dict[str, int] = {}
    for player_uuid in target_uuids:
        try:
            canonical_uuid = normalize_mc_uuid(player_uuid)
            stats_file = resolve_within_root(
                stats_dir,
                f"{canonical_uuid}.json",
                allow_symlinks=False,
            )
        except (PathSecurityError, ValueError):
            continue

        if not stats_file.exists() or not stats_file.is_file():
            continue

        try:
            if stats_file.stat().st_size > MAX_STATS_JSON_BYTES:
                continue
            payload: Any = json.loads(stats_file.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            continue

        playtime = parse_playtime_seconds(payload)
        if playtime is not None:
            result[canonical_uuid] = playtime

    return result


@dataclass(slots=True)
class _MutablePlayer:
    name: str
    uuid: str | None = None
    online: bool = False
    whitelisted: bool = False
    is_op: bool = False
    op_level: int | None = None
    banned: bool = False
    ban_reason: str | None = None
    banned_at: str | None = None
    banned_by: str | None = None
    last_seen: datetime | None = None
    playtime_seconds: int | None = None
    candidate_uuids: list[str] = field(default_factory=list)


@dataclass(slots=True)
class _DiskSnapshot:
    online_mode: bool
    whitelist_enabled: bool
    enforce_whitelist: bool
    max_players: int
    op_permission_level: int
    level_name: str
    whitelist: list[dict[str, Any]]
    ops: list[dict[str, Any]]
    banned: list[dict[str, Any]]
    usercache: list[dict[str, Any]]
    playerdata_last_seen: dict[str, datetime]
    stats_playtime: dict[str, int]


def _parse_int_prop(raw: str | None, default: int, minimum: int, maximum: int) -> int:
    if raw is None:
        return default
    try:
        parsed = int(raw.strip())
    except ValueError:
        return default
    return max(minimum, min(maximum, parsed))


def _load_disk_snapshot(data_dir: Path, server_id: str) -> _DiskSnapshot:
    props_data = read_server_properties(data_dir, server_id)
    props = {k.lower(): v for k, v in props_data.properties.items()}

    online_mode = props.get("online-mode", "true").strip().lower() != "false"
    whitelist_enabled = props.get("white-list", "false").strip().lower() == "true"
    enforce_whitelist = props.get("enforce-whitelist", "false").strip().lower() == "true"
    max_players = _parse_int_prop(props.get("max-players"), 20, 1, 10000)
    op_level = _parse_int_prop(props.get("op-permission-level"), 4, 1, 4)
    level_name = props.get("level-name", "world").strip() or "world"

    server_dir = _resolve_server_dir(data_dir, server_id, create=False)
    if not server_dir.exists():
        return _DiskSnapshot(
            online_mode=online_mode,
            whitelist_enabled=whitelist_enabled,
            enforce_whitelist=enforce_whitelist,
            max_players=max_players,
            op_permission_level=op_level,
            level_name=level_name,
            whitelist=[],
            ops=[],
            banned=[],
            usercache=[],
            playerdata_last_seen={},
            stats_playtime={},
        )

    whitelist = read_json_list_file(server_dir, "whitelist.json")
    ops = read_json_list_file(server_dir, "ops.json")
    banned = read_json_list_file(server_dir, "banned-players.json")
    usercache = read_json_list_file(server_dir, "usercache.json")
    playerdata_last_seen = read_playerdata_last_seen(server_dir, level_name)

    candidate_uuids: set[str] = set(playerdata_last_seen.keys())
    for source_list in (whitelist, ops, banned, usercache):
        for entry in source_list:
            raw_uuid = entry.get("uuid")
            if isinstance(raw_uuid, str) and raw_uuid.strip():
                try:
                    candidate_uuids.add(normalize_mc_uuid(raw_uuid))
                except ValueError:
                    continue

    stats_playtime = read_stats_playtime(server_dir, level_name, candidate_uuids)
    return _DiskSnapshot(
        online_mode=online_mode,
        whitelist_enabled=whitelist_enabled,
        enforce_whitelist=enforce_whitelist,
        max_players=max_players,
        op_permission_level=op_level,
        level_name=level_name,
        whitelist=whitelist,
        ops=ops,
        banned=banned,
        usercache=usercache,
        playerdata_last_seen=playerdata_last_seen,
        stats_playtime=stats_playtime,
    )


def _extract_entry_identity(entry: dict[str, Any]) -> tuple[str, str | None] | None:
    raw_name = entry.get("name")
    if not isinstance(raw_name, str):
        return None
    try:
        name = validate_mc_username(raw_name)
    except ValueError:
        return None

    player_uuid: str | None = None
    raw_uuid = entry.get("uuid")
    if isinstance(raw_uuid, str) and raw_uuid.strip():
        try:
            player_uuid = normalize_mc_uuid(raw_uuid)
        except ValueError:
            player_uuid = None
    return name, player_uuid


def _find_local_uuid(snapshot: _DiskSnapshot, username: str) -> tuple[str, str] | None:
    lowered = username.lower()
    for source in (snapshot.usercache, snapshot.whitelist, snapshot.ops, snapshot.banned):
        for entry in source:
            ident = _extract_entry_identity(entry)
            if ident is None:
                continue
            entry_name, entry_uuid = ident
            if (
                entry_name.lower() == lowered
                and entry_uuid is not None
                and _uuid_matches_mode(entry_uuid, snapshot.online_mode)
            ):
                return entry_name, entry_uuid
    return None


def _upsert_json_entry(
    entries: list[dict[str, Any]],
    *,
    name: str,
    player_uuid: str,
    new_entry: dict[str, Any],
) -> list[dict[str, Any]]:
    lowered_name = name.lower()
    updated: list[dict[str, Any]] = []
    replaced = False
    for entry in entries:
        ident = _extract_entry_identity(entry)
        if ident is not None:
            entry_name, entry_uuid = ident
            if (entry_uuid is not None and entry_uuid == player_uuid) or (
                entry_name.lower() == lowered_name
            ):
                if not replaced:
                    updated.append(new_entry)
                    replaced = True
                continue
        updated.append(entry)
    if not replaced:
        updated.append(new_entry)
    return updated


def _remove_json_entry(
    entries: list[dict[str, Any]],
    *,
    name: str,
    player_uuid: str | None,
) -> tuple[list[dict[str, Any]], bool]:
    lowered_name = name.lower()
    kept: list[dict[str, Any]] = []
    removed = False
    for entry in entries:
        ident = _extract_entry_identity(entry)
        if ident is not None:
            entry_name, entry_uuid = ident
            uuid_match = (
                player_uuid is not None and entry_uuid is not None and entry_uuid == player_uuid
            )
            name_match = entry_name.lower() == lowered_name
            if uuid_match or name_match:
                removed = True
                continue
        kept.append(entry)
    return kept, removed


class PlayerManager:
    """Orchestrates live RCON and offline file-based Minecraft player management."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        server_manager: ServerManager,
        mojang_service: MojangProfileService,
        cipher: SecretCipher,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._server_manager = server_manager
        self._mojang = mojang_service
        self._cipher = cipher
        self._settings = settings

    async def _get_server(self, server_id: str) -> Server:
        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is None:
                raise ServerNotFoundError(f"Server '{server_id}' not found.")
            return server

    async def _get_rcon_password(self, server_id: str) -> str:
        async with self._session_factory() as db:
            password = await get_encrypted_secret(
                db,
                self._cipher,
                rcon_secret_key(server_id),
            )
            if not password:
                raise ServerOperationError("Missing encrypted RCON secret.")
            return password

    def _ensure_action_allowed(self, server: Server) -> None:
        if server.active_operation != "none":
            raise ServerConflictError(
                f"Server '{server.id}' is busy with operation '{server.active_operation}'."
            )
        if server.runtime_state in ("starting", "stopping"):
            raise ServerConflictError(
                f"Server '{server.id}' is currently {server.runtime_state}; wait until it finishes."
            )

    async def _resolve_player_identity(
        self,
        snapshot: _DiskSnapshot,
        username: str,
    ) -> tuple[str, str]:
        clean_name = validate_mc_username(username)
        local = _find_local_uuid(snapshot, clean_name)
        if local is not None:
            return local

        if not snapshot.online_mode:
            return clean_name, compute_offline_uuid(clean_name)

        try:
            return await self._mojang.resolve_username(clean_name)
        except MojangPlayerNotFoundError as exc:
            raise PlayerNotFoundError(str(exc)) from exc
        except MojangUpstreamError as exc:
            raise PlayerUpstreamError(str(exc)) from exc

    async def _query_online_players(
        self,
        server: Server,
    ) -> tuple[bool, str | None, int, int | None, list[tuple[str, str | None]]]:
        if server.runtime_state != "running":
            if server.runtime_state in ("starting", "stopping"):
                return (
                    False,
                    (
                        f"Server is {server.runtime_state}; "
                        "live player list is temporarily unavailable."
                    ),
                    0,
                    None,
                    [],
                )
            return False, None, 0, None, []

        if server.active_operation != "none":
            return (
                False,
                f"Server is busy ({server.active_operation}); live RCON query skipped.",
                0,
                None,
                [],
            )

        for cmd in ("list uuids", "list"):
            try:
                raw_out, _ = await self._server_manager.execute_rcon_command(server.id, cmd)
            except (ServerConflictError, ServerOperationError):
                continue
            parsed = parse_rcon_list_output(raw_out)
            if parsed is not None:
                online_count, max_players, entries = parsed
                return True, None, online_count, max_players, entries

        return (
            False,
            "Live RCON query is unavailable right now; showing saved server files.",
            0,
            None,
            [],
        )

    async def get_players(self, server_id: str) -> ServerPlayersResponse:
        """Return merged online + known players, whitelist status, and playtime."""
        server = await self._get_server(server_id)
        snapshot = await asyncio.to_thread(
            _load_disk_snapshot,
            self._settings.data_dir,
            server_id,
        )
        (
            live_ok,
            rcon_warning,
            rcon_online_count,
            rcon_max,
            online_entries,
        ) = await self._query_online_players(server)

        if server.active_operation != "none" and rcon_warning is None:
            rcon_warning = (
                f"Server is busy ({server.active_operation}); moderation actions are disabled."
            )

        records_by_uuid: dict[str, _MutablePlayer] = {}
        records_by_name: dict[str, _MutablePlayer] = {}

        def get_or_create(
            name: str,
            player_uuid: str | None,
            *,
            authoritative: bool = False,
        ) -> _MutablePlayer:
            lowered = name.lower()
            existing: _MutablePlayer | None = None
            if player_uuid is not None:
                existing = records_by_uuid.get(player_uuid)
            if existing is None:
                existing = records_by_name.get(lowered)

            if existing is None:
                existing = _MutablePlayer(
                    name=name,
                    uuid=player_uuid,
                    candidate_uuids=[player_uuid] if player_uuid is not None else [],
                )
            else:
                existing.name = name
                if player_uuid is not None:
                    if player_uuid not in existing.candidate_uuids:
                        existing.candidate_uuids.append(player_uuid)
                    if (
                        existing.uuid is None
                        or authoritative
                        or (
                            not _uuid_matches_mode(existing.uuid, snapshot.online_mode)
                            and _uuid_matches_mode(player_uuid, snapshot.online_mode)
                        )
                    ):
                        existing.uuid = player_uuid

            records_by_name[existing.name.lower()] = existing
            for cand in existing.candidate_uuids:
                records_by_uuid[cand] = existing
            return existing

        # Merge from least-authoritative to most-authoritative casing:
        for entry in snapshot.usercache:
            ident = _extract_entry_identity(entry)
            if ident is not None:
                get_or_create(*ident)

        for entry in snapshot.whitelist:
            ident = _extract_entry_identity(entry)
            if ident is None:
                continue
            rec = get_or_create(*ident)
            rec.whitelisted = True

        for entry in snapshot.ops:
            ident = _extract_entry_identity(entry)
            if ident is None:
                continue
            rec = get_or_create(*ident)
            rec.is_op = True
            raw_level = entry.get("level")
            if isinstance(raw_level, int) and not isinstance(raw_level, bool):
                rec.op_level = raw_level

        for entry in snapshot.banned:
            ident = _extract_entry_identity(entry)
            if ident is None:
                continue
            rec = get_or_create(*ident)
            rec.banned = True
            reason = entry.get("reason")
            created = entry.get("created")
            source = entry.get("source")
            rec.ban_reason = reason.strip() if isinstance(reason, str) and reason.strip() else None
            rec.banned_at = (
                created.strip() if isinstance(created, str) and created.strip() else None
            )
            rec.banned_by = source.strip() if isinstance(source, str) and source.strip() else None

        for online_name, online_uuid in online_entries:
            rec = get_or_create(online_name, online_uuid, authoritative=True)
            rec.online = True

        # Deduplicate references in case an entry gained a UUID later
        unique_records: list[_MutablePlayer] = []
        seen_ids: set[int] = set()
        for rec in list(records_by_name.values()) + list(records_by_uuid.values()):
            obj_id = id(rec)
            if obj_id in seen_ids:
                continue
            seen_ids.add(obj_id)
            unique_records.append(rec)

        lookup_uuids_by_rec: dict[int, list[str]] = {}
        for rec in unique_records:
            ordered_uuids: list[str] = []
            if rec.uuid is not None:
                ordered_uuids.append(rec.uuid)
            for cand in rec.candidate_uuids:
                if cand not in ordered_uuids:
                    ordered_uuids.append(cand)
            if not snapshot.online_mode:
                offline_uuid = compute_offline_uuid(rec.name)
                if offline_uuid not in ordered_uuids:
                    ordered_uuids.append(offline_uuid)
            lookup_uuids_by_rec[id(rec)] = ordered_uuids

        missing_stats_uuids = {
            u
            for uuids in lookup_uuids_by_rec.values()
            for u in uuids
            if u not in snapshot.stats_playtime
        }
        if missing_stats_uuids:
            server_dir = _resolve_server_dir(self._settings.data_dir, server_id, create=False)
            extra_stats = await asyncio.to_thread(
                read_stats_playtime,
                server_dir,
                snapshot.level_name,
                missing_stats_uuids,
            )
            snapshot.stats_playtime.update(extra_stats)

        now_utc = datetime.now(UTC)
        player_out: list[PlayerRecord] = []
        for rec in unique_records:
            lookup_uuids = lookup_uuids_by_rec[id(rec)]
            last_seen = snapshot.playerdata_last_seen.get(rec.uuid) if rec.uuid else None
            if last_seen is None:
                candidate_times = [
                    snapshot.playerdata_last_seen[u]
                    for u in lookup_uuids
                    if u in snapshot.playerdata_last_seen
                ]
                if candidate_times:
                    last_seen = max(candidate_times)
            if rec.online and last_seen is None:
                last_seen = now_utc
            playtime_seconds: int | None = None
            for u in lookup_uuids:
                if u in snapshot.stats_playtime:
                    playtime_seconds = snapshot.stats_playtime[u]
                    break
            player_out.append(
                PlayerRecord(
                    name=rec.name,
                    uuid=rec.uuid,
                    online=rec.online,
                    whitelisted=rec.whitelisted,
                    is_op=rec.is_op,
                    op_level=rec.op_level,
                    banned=rec.banned,
                    ban_reason=rec.ban_reason,
                    banned_at=rec.banned_at,
                    banned_by=rec.banned_by,
                    last_seen=last_seen,
                    playtime_seconds=playtime_seconds,
                    avatar_url=avatar_url_for_uuid(rec.uuid),
                )
            )

        player_out.sort(
            key=lambda p: (
                not p.online,
                -(p.last_seen.timestamp() if p.last_seen is not None else -1.0),
                p.name.lower(),
            )
        )

        effective_online = max(rcon_online_count, sum(1 for p in player_out if p.online))
        effective_max = rcon_max if rcon_max and rcon_max > 0 else snapshot.max_players
        runtime_state: RuntimeState = server.runtime_state  # type: ignore[assignment]

        return ServerPlayersResponse(
            server_id=server.id,
            runtime_state=runtime_state,
            live_rcon_available=live_ok,
            rcon_warning=rcon_warning,
            online_mode=snapshot.online_mode,
            whitelist_enabled=snapshot.whitelist_enabled,
            enforce_whitelist=snapshot.enforce_whitelist,
            online_count=effective_online,
            max_players=effective_max,
            players=player_out,
        )

    async def _run_live_rcon(self, server_id: str, command: str) -> str:
        output, _ = await self._server_manager.execute_rcon_command(server_id, command)
        lowered = strip_mc_formatting(output).strip().lower()
        if any(phrase in lowered for phrase in _RCON_NOT_FOUND_PHRASES):
            if "already" not in lowered:
                msg = strip_mc_formatting(output).strip() or "Player not found."
                raise PlayerNotFoundError(msg)
        return strip_mc_formatting(output).strip()

    async def kick_player(
        self,
        server_id: str,
        username: str,
        reason: str | None = None,
    ) -> PlayerActionResponse:
        """Kick an online player via live RCON."""
        clean_name = validate_mc_username(username)
        clean_reason = validate_mc_reason(reason)
        server = await self._get_server(server_id)
        self._ensure_action_allowed(server)
        if server.runtime_state != "running":
            raise ServerConflictError("Kick is only available while the server is running.")

        command = f"kick {clean_name} {clean_reason}" if clean_reason else f"kick {clean_name}"
        output = await self._run_live_rcon(server_id, command)
        state = await self.get_players(server_id)
        return PlayerActionResponse(
            mode="live_rcon",
            message=output or f"Kicked {clean_name}.",
            players_state=state,
        )

    async def ban_player(
        self,
        server_id: str,
        username: str,
        reason: str | None = None,
    ) -> PlayerActionResponse:
        """Ban a player via live RCON or offline banned-players.json."""
        clean_name = validate_mc_username(username)
        clean_reason = validate_mc_reason(reason)
        server = await self._get_server(server_id)
        self._ensure_action_allowed(server)

        mode: PlayerActionMode
        if server.runtime_state == "running":
            command = f"ban {clean_name} {clean_reason}" if clean_reason else f"ban {clean_name}"
            output = await self._run_live_rcon(server_id, command)
            mode = "live_rcon"
            message = output or f"Banned {clean_name}."
        else:
            snapshot = await asyncio.to_thread(
                _load_disk_snapshot,
                self._settings.data_dir,
                server_id,
            )
            canonical_name, player_uuid = await self._resolve_player_identity(snapshot, clean_name)
            entry = {
                "uuid": player_uuid,
                "name": canonical_name,
                "created": datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S +0000"),
                "source": "VoxelPod",
                "expires": "forever",
                "reason": clean_reason or "Banned by an operator.",
            }
            updated = _upsert_json_entry(
                snapshot.banned,
                name=canonical_name,
                player_uuid=player_uuid,
                new_entry=entry,
            )
            server_dir = _resolve_server_dir(self._settings.data_dir, server_id, create=True)
            await asyncio.to_thread(
                write_json_list_file, server_dir, "banned-players.json", updated
            )
            mode = "offline_files"
            message = f"Banned {canonical_name} in banned-players.json."

        state = await self.get_players(server_id)
        return PlayerActionResponse(mode=mode, message=message, players_state=state)

    async def unban_player(
        self,
        server_id: str,
        username: str,
        player_uuid: str | None = None,
    ) -> PlayerActionResponse:
        """Unban a player via live RCON or offline banned-players.json."""
        clean_name = validate_mc_username(username)
        clean_uuid = normalize_mc_uuid(player_uuid) if player_uuid else None
        server = await self._get_server(server_id)
        self._ensure_action_allowed(server)

        mode: PlayerActionMode
        if server.runtime_state == "running":
            output = await self._run_live_rcon(server_id, f"pardon {clean_name}")
            mode = "live_rcon"
            message = output or f"Unbanned {clean_name}."
        else:
            snapshot = await asyncio.to_thread(
                _load_disk_snapshot,
                self._settings.data_dir,
                server_id,
            )
            updated, removed = _remove_json_entry(
                snapshot.banned,
                name=clean_name,
                player_uuid=clean_uuid,
            )
            if not removed:
                raise PlayerNotFoundError(f"Player '{clean_name}' is not banned.")
            server_dir = _resolve_server_dir(self._settings.data_dir, server_id, create=True)
            await asyncio.to_thread(
                write_json_list_file, server_dir, "banned-players.json", updated
            )
            mode = "offline_files"
            message = f"Unbanned {clean_name} in banned-players.json."

        state = await self.get_players(server_id)
        return PlayerActionResponse(mode=mode, message=message, players_state=state)

    async def op_player(self, server_id: str, username: str) -> PlayerActionResponse:
        """Grant operator status via live RCON or offline ops.json."""
        clean_name = validate_mc_username(username)
        server = await self._get_server(server_id)
        self._ensure_action_allowed(server)

        mode: PlayerActionMode
        if server.runtime_state == "running":
            output = await self._run_live_rcon(server_id, f"op {clean_name}")
            mode = "live_rcon"
            message = output or f"Granted operator status to {clean_name}."
        else:
            snapshot = await asyncio.to_thread(
                _load_disk_snapshot,
                self._settings.data_dir,
                server_id,
            )
            canonical_name, player_uuid = await self._resolve_player_identity(snapshot, clean_name)
            entry = {
                "uuid": player_uuid,
                "name": canonical_name,
                "level": snapshot.op_permission_level,
                "bypassesPlayerLimit": False,
            }
            updated = _upsert_json_entry(
                snapshot.ops,
                name=canonical_name,
                player_uuid=player_uuid,
                new_entry=entry,
            )
            server_dir = _resolve_server_dir(self._settings.data_dir, server_id, create=True)
            await asyncio.to_thread(write_json_list_file, server_dir, "ops.json", updated)
            mode = "offline_files"
            message = f"Added {canonical_name} to ops.json."

        state = await self.get_players(server_id)
        return PlayerActionResponse(mode=mode, message=message, players_state=state)

    async def deop_player(
        self,
        server_id: str,
        username: str,
        player_uuid: str | None = None,
    ) -> PlayerActionResponse:
        """Revoke operator status via live RCON or offline ops.json."""
        clean_name = validate_mc_username(username)
        clean_uuid = normalize_mc_uuid(player_uuid) if player_uuid else None
        server = await self._get_server(server_id)
        self._ensure_action_allowed(server)

        mode: PlayerActionMode
        if server.runtime_state == "running":
            output = await self._run_live_rcon(server_id, f"deop {clean_name}")
            mode = "live_rcon"
            message = output or f"Revoked operator status from {clean_name}."
        else:
            snapshot = await asyncio.to_thread(
                _load_disk_snapshot,
                self._settings.data_dir,
                server_id,
            )
            updated, removed = _remove_json_entry(
                snapshot.ops,
                name=clean_name,
                player_uuid=clean_uuid,
            )
            if not removed:
                raise PlayerNotFoundError(f"Player '{clean_name}' is not an operator.")
            server_dir = _resolve_server_dir(self._settings.data_dir, server_id, create=True)
            await asyncio.to_thread(write_json_list_file, server_dir, "ops.json", updated)
            mode = "offline_files"
            message = f"Removed {clean_name} from ops.json."

        state = await self.get_players(server_id)
        return PlayerActionResponse(mode=mode, message=message, players_state=state)

    async def whitelist_add(self, server_id: str, username: str) -> PlayerActionResponse:
        """Add a player to the whitelist via live RCON or offline whitelist.json."""
        clean_name = validate_mc_username(username)
        server = await self._get_server(server_id)
        self._ensure_action_allowed(server)

        mode: PlayerActionMode
        if server.runtime_state == "running":
            output = await self._run_live_rcon(server_id, f"whitelist add {clean_name}")
            mode = "live_rcon"
            message = output or f"Added {clean_name} to the whitelist."
        else:
            snapshot = await asyncio.to_thread(
                _load_disk_snapshot,
                self._settings.data_dir,
                server_id,
            )
            canonical_name, player_uuid = await self._resolve_player_identity(snapshot, clean_name)
            entry = {
                "uuid": player_uuid,
                "name": canonical_name,
            }
            updated = _upsert_json_entry(
                snapshot.whitelist,
                name=canonical_name,
                player_uuid=player_uuid,
                new_entry=entry,
            )
            server_dir = _resolve_server_dir(self._settings.data_dir, server_id, create=True)
            await asyncio.to_thread(write_json_list_file, server_dir, "whitelist.json", updated)
            mode = "offline_files"
            message = f"Added {canonical_name} to whitelist.json."

        state = await self.get_players(server_id)
        return PlayerActionResponse(mode=mode, message=message, players_state=state)

    async def whitelist_remove(
        self,
        server_id: str,
        username: str,
        player_uuid: str | None = None,
    ) -> PlayerActionResponse:
        """Remove a player from the whitelist via live RCON or offline whitelist.json."""
        clean_name = validate_mc_username(username)
        clean_uuid = normalize_mc_uuid(player_uuid) if player_uuid else None
        server = await self._get_server(server_id)
        self._ensure_action_allowed(server)

        mode: PlayerActionMode
        if server.runtime_state == "running":
            output = await self._run_live_rcon(server_id, f"whitelist remove {clean_name}")
            mode = "live_rcon"
            message = output or f"Removed {clean_name} from the whitelist."
        else:
            snapshot = await asyncio.to_thread(
                _load_disk_snapshot,
                self._settings.data_dir,
                server_id,
            )
            updated, removed = _remove_json_entry(
                snapshot.whitelist,
                name=clean_name,
                player_uuid=clean_uuid,
            )
            if not removed:
                raise PlayerNotFoundError(f"Player '{clean_name}' is not whitelisted.")
            server_dir = _resolve_server_dir(self._settings.data_dir, server_id, create=True)
            await asyncio.to_thread(write_json_list_file, server_dir, "whitelist.json", updated)
            mode = "offline_files"
            message = f"Removed {clean_name} from whitelist.json."

        state = await self.get_players(server_id)
        return PlayerActionResponse(mode=mode, message=message, players_state=state)

    async def set_whitelist_enabled(
        self,
        server_id: str,
        enabled: bool,
    ) -> PlayerActionResponse:
        """Enable or disable the server whitelist via live RCON + server.properties."""
        server = await self._get_server(server_id)
        self._ensure_action_allowed(server)
        desired_str = "true" if enabled else "false"

        mode: PlayerActionMode
        if server.runtime_state == "running":
            cmd = "whitelist on" if enabled else "whitelist off"
            output = await self._run_live_rcon(server_id, cmd)
            props_data = await asyncio.to_thread(
                read_server_properties,
                self._settings.data_dir,
                server_id,
            )
            current_prop = props_data.properties.get("white-list", "false").strip().lower()
            if current_prop != desired_str:
                rcon_password = await self._get_rcon_password(server_id)
                await asyncio.to_thread(
                    write_server_properties,
                    self._settings.data_dir,
                    server_id,
                    {"white-list": desired_str},
                    rcon_password=rcon_password,
                )
            mode = "live_rcon"
            message = output or ("Whitelist enabled." if enabled else "Whitelist disabled.")
        else:
            rcon_password = await self._get_rcon_password(server_id)
            await asyncio.to_thread(
                write_server_properties,
                self._settings.data_dir,
                server_id,
                {"white-list": desired_str},
                rcon_password=rcon_password,
            )
            mode = "offline_files"
            message = (
                "Enabled white-list in server.properties."
                if enabled
                else "Disabled white-list in server.properties."
            )

        state = await self.get_players(server_id)
        return PlayerActionResponse(mode=mode, message=message, players_state=state)
