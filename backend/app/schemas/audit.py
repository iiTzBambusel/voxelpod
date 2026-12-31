"""Pydantic schemas for append-only audit log queries and retention settings."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

AuditCategory = Literal[
    "auth",
    "server",
    "console",
    "config",
    "backup",
    "schedule",
    "player",
    "files",
    "mods",
    "datapacks",
    "webhook",
    "settings",
    "security",
]

AuditOutcome = Literal["success", "failure", "denied"]

AuditActorType = Literal["user", "cli", "scheduler", "system", "anonymous"]


class AuditLogOut(BaseModel):
    """Single sanitized audit log entry returned by the API."""

    id: int
    created_at: datetime
    category: str
    action: str
    outcome: str
    actor_type: str
    actor_id: str | None
    actor_name: str | None
    server_id: str | None
    target_type: str | None
    target_id: str | None
    target_label: str | None
    ip_address: str | None
    summary: str
    details: dict[str, Any] | None

    @classmethod
    def from_orm_model(cls, row: Any) -> AuditLogOut:
        """Convert an AuditLog ORM model into an API response schema."""
        parsed_details: dict[str, Any] | None = None
        if row.details_json:
            try:
                loaded = json.loads(row.details_json)
                if isinstance(loaded, dict):
                    parsed_details = loaded
            except (ValueError, TypeError):
                parsed_details = None
        return cls(
            id=row.id,
            created_at=row.created_at,
            category=row.category,
            action=row.action,
            outcome=row.outcome,
            actor_type=row.actor_type,
            actor_id=row.actor_id,
            actor_name=row.actor_name,
            server_id=row.server_id,
            target_type=row.target_type,
            target_id=row.target_id,
            target_label=row.target_label,
            ip_address=row.ip_address,
            summary=row.summary,
            details=parsed_details,
        )


class AuditLogListResponse(BaseModel):
    """Paginated audit log query response."""

    items: list[AuditLogOut]
    total: int
    page: int
    page_size: int
    retention_days: int
    retention_override: bool
    default_retention_days: int
    max_rows: int


class AuditSettingsOut(BaseModel):
    """Current audit log retention configuration."""

    retention_days: int
    default_retention_days: int
    is_override: bool
    max_rows: int


class AuditSettingsUpdateRequest(BaseModel):
    """Request payload for updating or resetting audit log retention days."""

    retention_days: int | None = Field(default=None, ge=1, le=3650)
