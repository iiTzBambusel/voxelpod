"""Pydantic schemas and strict input validators for Minecraft player management."""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.providers.base import RuntimeState

MC_USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{1,16}$")
MAX_REASON_LENGTH = 256

PlayerActionMode = Literal["live_rcon", "offline_files"]


def validate_mc_username(raw: str) -> str:
    """Validate a Minecraft Java username (1-16 alphanumeric/underscore characters)."""
    cleaned = raw.strip()
    if not MC_USERNAME_RE.fullmatch(cleaned):
        raise ValueError(
            "Minecraft username must be 1-16 characters using only letters, digits, and '_'."
        )
    return cleaned


def validate_mc_reason(raw: str | None) -> str | None:
    """Validate an optional kick/ban reason without control characters."""
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_REASON_LENGTH:
        raise ValueError(f"Reason must be at most {MAX_REASON_LENGTH} characters.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise ValueError("Reason must not contain control characters or newlines.")
    return cleaned


def normalize_mc_uuid(raw: str) -> str:
    """Normalize a 32-hex or dashed UUID string to canonical lowercase hyphenated format."""
    cleaned = raw.strip().lower()
    hex_only = cleaned.replace("-", "")
    if len(hex_only) != 32 or not all(ch in "0123456789abcdef" for ch in hex_only):
        raise ValueError("Invalid Minecraft player UUID.")
    if "-" in cleaned and len(cleaned) != 36:
        raise ValueError("Invalid Minecraft player UUID.")
    return str(uuid.UUID(hex=hex_only))


def compute_offline_uuid(username: str) -> str:
    """Compute Minecraft's deterministic OfflinePlayer UUIDv3 for offline-mode servers."""
    digest = bytearray(
        hashlib.md5(
            f"OfflinePlayer:{username}".encode(),
            usedforsecurity=False,
        ).digest()
    )
    digest[6] = (digest[6] & 0x0F) | 0x30
    digest[8] = (digest[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(digest)))


class PlayerRecord(BaseModel):
    """Merged player state from live RCON and server JSON/data/stats files."""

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
    avatar_url: str | None = None


class ServerPlayersResponse(BaseModel):
    """Full player overview and whitelist/mode metadata for a server."""

    server_id: str
    runtime_state: RuntimeState
    live_rcon_available: bool
    rcon_warning: str | None = None
    online_mode: bool
    whitelist_enabled: bool
    enforce_whitelist: bool
    online_count: int = Field(ge=0)
    max_players: int = Field(ge=1)
    players: list[PlayerRecord]


class PlayerTargetRequest(BaseModel):
    """Request targeting a Minecraft player by username and optional UUID."""

    username: str
    uuid: str | None = None

    @field_validator("username")
    @classmethod
    def _validate_username(cls, value: str) -> str:
        return validate_mc_username(value)

    @field_validator("uuid")
    @classmethod
    def _validate_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        return normalize_mc_uuid(cleaned)


class PlayerReasonRequest(BaseModel):
    """Request targeting a Minecraft player with an optional moderation reason."""

    username: str
    reason: str | None = None

    @field_validator("username")
    @classmethod
    def _validate_username(cls, value: str) -> str:
        return validate_mc_username(value)

    @field_validator("reason")
    @classmethod
    def _validate_reason(cls, value: str | None) -> str | None:
        return validate_mc_reason(value)


class WhitelistToggleRequest(BaseModel):
    """Toggle server whitelist on or off."""

    enabled: bool


class PlayerActionResponse(BaseModel):
    """Result of a player moderation or whitelist action."""

    mode: PlayerActionMode
    message: str
    players_state: ServerPlayersResponse
