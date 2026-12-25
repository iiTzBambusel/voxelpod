"""Pydantic schemas for Discord webhook management and test delivery."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

WebhookScope = Literal["server", "system"]
WebhookDeliveryStatus = Literal["success", "failed", "rate_limited"]

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")


class WebhookEventOption(BaseModel):
    """Metadata describing an available Discord webhook event."""

    key: str
    label: str
    description: str


SERVER_WEBHOOK_EVENT_OPTIONS: tuple[WebhookEventOption, ...] = (
    WebhookEventOption(
        key="backup_failed",
        label="Backup / Rollback Failed",
        description="Triggered when a manual/scheduled backup or a background rollback fails.",
    ),
    WebhookEventOption(
        key="backup_succeeded",
        label="Backup Completed",
        description="Triggered when a manual or scheduled backup finishes successfully.",
    ),
    WebhookEventOption(
        key="server_crashed",
        label="Server Crashed",
        description="Triggered when the server container exits unexpectedly.",
    ),
    WebhookEventOption(
        key="server_started",
        label="Server Started",
        description="Triggered when the server is started.",
    ),
    WebhookEventOption(
        key="server_stopped",
        label="Server Stopped",
        description="Triggered when the server is stopped cleanly.",
    ),
    WebhookEventOption(
        key="server_restarted",
        label="Server Restarted",
        description="Triggered when the server is restarted.",
    ),
)

SYSTEM_WEBHOOK_EVENT_OPTIONS: tuple[WebhookEventOption, ...] = (
    WebhookEventOption(
        key="system_resources_critical",
        label="Host Disk / RAM Critical",
        description="Triggered when host data disk or RAM usage reaches the critical threshold.",
    ),
    WebhookEventOption(
        key="system_update_available",
        label="VoxelPod Update Available",
        description="Triggered once when a newer stable VoxelPod release is detected.",
    ),
    WebhookEventOption(
        key="security_alert",
        label="Security Alerts",
        description="Triggered on security events such as login rate-limit lockouts.",
    ),
)

SERVER_EVENT_KEYS: frozenset[str] = frozenset(opt.key for opt in SERVER_WEBHOOK_EVENT_OPTIONS)
SYSTEM_EVENT_KEYS: frozenset[str] = frozenset(opt.key for opt in SYSTEM_WEBHOOK_EVENT_OPTIONS)


def _clean_name(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Webhook name must not be empty.")
    if _CONTROL_CHAR_RE.search(cleaned):
        raise ValueError("Webhook name must not contain control characters.")
    if len(cleaned) > 100:
        raise ValueError("Webhook name must be 100 characters or fewer.")
    return cleaned


def _dedupe_events(events: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in events:
        key = raw.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(key)
    return result


class WebhookCreateRequest(BaseModel):
    """Payload for creating a new Discord webhook."""

    name: str = Field(min_length=1, max_length=100)
    url: str = Field(min_length=1, max_length=512)
    events: list[str] = Field(min_length=1, max_length=16)
    cooldown_seconds: int = Field(default=60, ge=0, le=86400)
    enabled: bool = True

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        return _clean_name(value)

    @field_validator("url")
    @classmethod
    def _validate_url_nonempty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Webhook URL must not be empty.")
        return cleaned

    @field_validator("events")
    @classmethod
    def _validate_events(cls, value: list[str]) -> list[str]:
        deduped = _dedupe_events(value)
        if not deduped:
            raise ValueError("Select at least one event.")
        return deduped


class WebhookUpdateRequest(BaseModel):
    """Payload for updating an existing Discord webhook (URL optional to preserve secret)."""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    url: str | None = Field(default=None, max_length=512)
    events: list[str] | None = Field(default=None, max_length=16)
    cooldown_seconds: int | None = Field(default=None, ge=0, le=86400)
    enabled: bool | None = None

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _clean_name(value)

    @field_validator("url")
    @classmethod
    def _clean_optional_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("events")
    @classmethod
    def _validate_events(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        deduped = _dedupe_events(value)
        if not deduped:
            raise ValueError("Select at least one event.")
        return deduped


class WebhookOut(BaseModel):
    """Public representation of a configured webhook (never contains the plaintext URL)."""

    id: str
    scope: WebhookScope
    server_id: str | None
    name: str
    url_masked: str
    events: list[str]
    cooldown_seconds: int
    enabled: bool
    last_triggered_at: datetime | None
    last_status: WebhookDeliveryStatus | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_orm_model(cls, row: Any) -> WebhookOut:
        """Convert a Webhook ORM row into an API response schema."""
        parsed_events: list[str] = []
        if row.events_json:
            try:
                loaded = json.loads(row.events_json)
                if isinstance(loaded, list):
                    parsed_events = [str(item) for item in loaded if isinstance(item, str)]
            except (ValueError, TypeError):
                parsed_events = []
        return cls(
            id=row.id,
            scope=row.scope,
            server_id=row.server_id,
            name=row.name,
            url_masked=row.url_masked,
            events=parsed_events,
            cooldown_seconds=row.cooldown_seconds,
            enabled=row.enabled,
            last_triggered_at=row.last_triggered_at,
            last_status=row.last_status,
            last_error=row.last_error,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


class WebhookListResponse(BaseModel):
    """List response containing webhooks, available events, and scope defaults."""

    items: list[WebhookOut]
    available_events: list[WebhookEventOption]
    max_webhooks: int
    default_cooldown_seconds: int


class WebhookTestResponse(BaseModel):
    """Result returned by the synchronous test delivery endpoint."""

    ok: bool
    status: WebhookDeliveryStatus
    http_status: int | None
    detail: str
    triggered_at: datetime
