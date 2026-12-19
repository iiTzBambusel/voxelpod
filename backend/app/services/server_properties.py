"""Safe server.properties reader, validator, and atomic writer with managed-key protection."""

from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from app.security.paths import PathSecurityError, resolve_within_root, validate_server_id

if TYPE_CHECKING:
    from app.schemas.server import InitialGameSettings

HIDDEN_MANAGED_KEYS: frozenset[str] = frozenset({"rcon.password"})
LOCKED_MANAGED_KEYS: frozenset[str] = frozenset(
    {
        "enable-rcon",
        "rcon.port",
        "server-port",
        "server-ip",
    }
)
ALL_MANAGED_PROPERTY_KEYS: frozenset[str] = HIDDEN_MANAGED_KEYS | LOCKED_MANAGED_KEYS
PRESERVED_SECRET_KEYS: frozenset[str] = frozenset(
    {
        "management-server-secret",
        "management-server-tls-keystore-password",
    }
)
_SECRET_KEY_SUFFIXES: tuple[str, ...] = (".password", "-password", ".secret", "-secret")


def is_secret_property_key(key: str) -> bool:
    """Return True if a server.properties key holds a secret or password."""
    lowered = key.strip().lower()
    return (
        lowered in HIDDEN_MANAGED_KEYS
        or lowered in PRESERVED_SECRET_KEYS
        or lowered.endswith(_SECRET_KEY_SUFFIXES)
    )


_KEY_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
MAX_PROPERTY_VALUE_LENGTH = 512
MAX_PROPERTIES_COUNT = 250

_GAMEMODE_VALUES = frozenset({"survival", "creative", "adventure", "spectator"})
_DIFFICULTY_VALUES = frozenset({"peaceful", "easy", "normal", "hard"})
_BOOLEAN_KEYS = frozenset(
    {
        "pvp",
        "hardcore",
        "online-mode",
        "white-list",
        "enforce-whitelist",
        "allow-flight",
        "allow-nether",
        "enable-command-block",
        "force-gamemode",
        "spawn-monsters",
        "spawn-animals",
        "spawn-npcs",
        "enforce-secure-profile",
    }
)
_INT_RANGES: dict[str, tuple[int, int]] = {
    "max-players": (1, 10000),
    "view-distance": (3, 32),
    "simulation-distance": (3, 32),
    "spawn-protection": (0, 1000),
}


class ConfigValidationError(ValueError):
    """Raised when a server.properties key or value fails validation."""


class ManagedPropertyError(ConfigValidationError):
    """Raised when a caller attempts to read/write/delete a VoxelPod-managed property."""


@dataclass(frozen=True, slots=True)
class ServerPropertiesData:
    """Sanitized representation of a server's server.properties file."""

    exists: bool
    properties: dict[str, str]
    locked_values: dict[str, str]


def _parse_property_line(line: str) -> tuple[str, str, str] | None:
    """Return (raw_key, separator, value) for a non-comment property line, or None."""
    stripped = line.lstrip()
    if not stripped or stripped.startswith("#") or stripped.startswith("!"):
        return None
    eq_idx = line.find("=")
    colon_idx = line.find(":")
    if eq_idx == -1 and colon_idx == -1:
        return None
    if eq_idx != -1 and (colon_idx == -1 or eq_idx < colon_idx):
        sep_idx = eq_idx
        sep = "="
    else:
        sep_idx = colon_idx
        sep = ":"
    raw_key = line[:sep_idx].strip()
    if not raw_key:
        return None
    value = line[sep_idx + 1 :].rstrip("\r\n")
    return raw_key, sep, value


def _validate_property_key(raw_key: str) -> str:
    key = raw_key.strip()
    if not _KEY_RE.fullmatch(key):
        raise ConfigValidationError(f"Invalid property key '{raw_key}'.")
    if key.lower() in ALL_MANAGED_PROPERTY_KEYS or is_secret_property_key(key):
        raise ManagedPropertyError(f"Property '{key}' is managed by VoxelPod and cannot be edited.")
    return key


def _validate_property_value(key: str, raw_value: str) -> str:
    if len(raw_value) > MAX_PROPERTY_VALUE_LENGTH:
        raise ConfigValidationError(
            f"Value for '{key}' exceeds {MAX_PROPERTY_VALUE_LENGTH} characters."
        )
    if any((ord(ch) < 32 and ch != "\t") or ord(ch) == 127 for ch in raw_value):
        raise ConfigValidationError(f"Value for '{key}' contains forbidden control characters.")

    lowered_key = key.lower()
    cleaned = raw_value.strip()
    if lowered_key in _BOOLEAN_KEYS:
        if cleaned.lower() not in ("true", "false"):
            raise ConfigValidationError(f"Property '{key}' must be 'true' or 'false'.")
        return cleaned.lower()
    if lowered_key == "gamemode":
        if cleaned.lower() not in _GAMEMODE_VALUES:
            raise ConfigValidationError(f"Invalid gamemode '{raw_value}'.")
        return cleaned.lower()
    if lowered_key == "difficulty":
        if cleaned.lower() not in _DIFFICULTY_VALUES:
            raise ConfigValidationError(f"Invalid difficulty '{raw_value}'.")
        return cleaned.lower()
    if lowered_key in _INT_RANGES:
        min_v, max_v = _INT_RANGES[lowered_key]
        try:
            parsed = int(cleaned)
        except ValueError as exc:
            raise ConfigValidationError(f"Property '{key}' must be an integer.") from exc
        if not (min_v <= parsed <= max_v):
            raise ConfigValidationError(f"Property '{key}' must be between {min_v} and {max_v}.")
        return str(parsed)
    return raw_value


def validate_properties_update(
    updates: dict[str, str],
    remove_keys: list[str] | set[str] | None = None,
) -> tuple[dict[str, str], set[str]]:
    """Validate incoming property updates and removals, rejecting managed keys."""
    if len(updates) > MAX_PROPERTIES_COUNT:
        raise ConfigValidationError(f"At most {MAX_PROPERTIES_COUNT} properties can be updated.")

    validated_updates: dict[str, str] = {}
    seen_lower: set[str] = set()
    for raw_key, raw_value in updates.items():
        key = _validate_property_key(raw_key)
        lowered = key.lower()
        if lowered in seen_lower:
            raise ConfigValidationError(f"Duplicate property key '{key}'.")
        seen_lower.add(lowered)
        validated_updates[key] = _validate_property_value(key, raw_value)

    validated_remove: set[str] = set()
    for raw_key in remove_keys or ():
        key = _validate_property_key(raw_key)
        validated_remove.add(key.lower())

    return validated_updates, validated_remove


def _resolve_server_dir(data_dir: Path, server_id: str, *, create: bool) -> Path:
    clean_id = validate_server_id(server_id)
    servers_root = resolve_within_root(data_dir, "servers", allow_symlinks=False)
    if create:
        servers_root.mkdir(parents=True, exist_ok=True)
    server_dir = resolve_within_root(servers_root, clean_id, allow_symlinks=False)
    if create:
        server_dir.mkdir(parents=True, exist_ok=True)
    return server_dir


def _managed_defaults(rcon_password: str) -> dict[str, str]:
    return {
        "enable-rcon": "true",
        "rcon.port": "25575",
        "rcon.password": rcon_password,
        "server-port": "25565",
        "server-ip": "",
    }


def read_server_properties(data_dir: Path, server_id: str) -> ServerPropertiesData:
    """Read server.properties safely, stripping rcon.password and separating locked keys."""
    server_dir = _resolve_server_dir(data_dir, server_id, create=False)
    target = resolve_within_root(server_dir, "server.properties", allow_symlinks=False)
    if not target.exists():
        return ServerPropertiesData(exists=False, properties={}, locked_values={})
    if not target.is_file():
        raise ConfigValidationError("server.properties path is not a regular file.")

    text = target.read_text(encoding="utf-8", errors="replace")
    properties: dict[str, str] = {}
    locked_values: dict[str, str] = {}
    for line in text.splitlines():
        parsed = _parse_property_line(line)
        if parsed is None:
            continue
        raw_key, _sep, value = parsed
        lowered = raw_key.lower()
        if is_secret_property_key(lowered):
            continue
        if lowered in LOCKED_MANAGED_KEYS:
            locked_values[lowered] = value
            continue
        properties[raw_key] = value

    return ServerPropertiesData(exists=True, properties=properties, locked_values=locked_values)


def read_server_motd(data_dir: Path, server_id: str) -> str | None:
    """Safely read only the raw 'motd' property value from server.properties."""
    try:
        server_dir = _resolve_server_dir(data_dir, server_id, create=False)
        target = resolve_within_root(server_dir, "server.properties", allow_symlinks=False)
        if not target.exists() or not target.is_file():
            return None
        text = target.read_text(encoding="utf-8", errors="replace")
    except (PathSecurityError, OSError):
        return None

    motd: str | None = None
    for line in text.splitlines():
        parsed = _parse_property_line(line)
        if parsed is None:
            continue
        raw_key, _sep, value = parsed
        if raw_key.lower() == "motd":
            motd = value
    return motd


def write_server_properties(
    data_dir: Path,
    server_id: str,
    updates: dict[str, str],
    *,
    rcon_password: str,
    remove_keys: list[str] | set[str] | None = None,
) -> ServerPropertiesData:
    """Atomically update server.properties while preserving comments and managed keys."""
    validated_updates, validated_remove = validate_properties_update(updates, remove_keys)
    server_dir = _resolve_server_dir(data_dir, server_id, create=True)
    target = resolve_within_root(server_dir, "server.properties", allow_symlinks=False)

    existing_lines: list[str] = []
    if target.exists():
        if not target.is_file():
            raise ConfigValidationError("server.properties path is not a regular file.")
        existing_lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    else:
        existing_lines = ["#Minecraft server properties"]

    managed_values = _managed_defaults(rcon_password)
    updates_by_lower = {k.lower(): (k, v) for k, v in validated_updates.items()}
    written_lower: set[str] = set()
    output_lines: list[str] = []

    for line in existing_lines:
        parsed = _parse_property_line(line)
        if parsed is None:
            output_lines.append(line)
            continue
        raw_key, _sep, existing_val = parsed
        lowered = raw_key.lower()
        if lowered in managed_values:
            output_lines.append(f"{lowered}={managed_values[lowered]}")
            written_lower.add(lowered)
        elif is_secret_property_key(lowered):
            output_lines.append(line)
        elif lowered in validated_remove and lowered not in updates_by_lower:
            continue
        elif lowered in updates_by_lower:
            canonical_key, new_val = updates_by_lower[lowered]
            output_lines.append(f"{canonical_key}={new_val}")
            written_lower.add(lowered)
        else:
            output_lines.append(f"{raw_key}={existing_val}")

    for lowered, (canonical_key, new_val) in updates_by_lower.items():
        if lowered not in written_lower:
            output_lines.append(f"{canonical_key}={new_val}")
            written_lower.add(lowered)

    for managed_key, managed_val in managed_values.items():
        if managed_key not in written_lower:
            output_lines.append(f"{managed_key}={managed_val}")
            written_lower.add(managed_key)

    payload = "\n".join(output_lines) + "\n"
    tmp_name = f".voxelpod-server-properties.tmp.{secrets.token_hex(6)}"
    tmp_path = resolve_within_root(server_dir, tmp_name, allow_symlinks=False)
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    return read_server_properties(data_dir, server_id)


def write_initial_game_settings(
    data_dir: Path,
    server_id: str,
    game_settings: InitialGameSettings,
    *,
    rcon_password: str,
) -> ServerPropertiesData:
    """Write initial server.properties from Step-2 wizard settings and managed RCON keys."""
    updates: dict[str, str] = {
        "max-players": str(game_settings.max_players),
        "gamemode": game_settings.gamemode,
        "difficulty": game_settings.difficulty,
        "pvp": "true" if game_settings.pvp else "false",
        "motd": game_settings.motd,
        "level-seed": game_settings.level_seed,
        "view-distance": str(game_settings.view_distance),
    }
    return write_server_properties(
        data_dir,
        server_id,
        updates,
        rcon_password=rcon_password,
    )
