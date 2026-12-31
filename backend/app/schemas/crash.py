"""Pydantic schemas for persistent server crash diagnostics."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

CrashCauseCode = Literal[
    "container_oom",
    "java_heap_oom",
    "java_version_mismatch",
    "eula_not_accepted",
    "port_in_use",
    "world_corrupt",
    "mod_or_plugin_error",
    "startup_failed",
    "unknown",
]


class ServerCrashOut(BaseModel):
    """Serialized crash report summary (without full log snapshot)."""

    id: str
    server_id: str
    container_id: str | None = None
    occurred_at: datetime
    exit_code: int | None = None
    oom_killed: bool = False
    cause_code: CrashCauseCode
    cause_summary: str | None = None
    log_available: bool = False
    log_line_count: int = 0
    log_truncated: bool = False

    model_config = {"from_attributes": True}


class ServerCrashDetailOut(ServerCrashOut):
    """Serialized crash report including the persisted redacted log snapshot."""

    log_content: str = ""


class ServerCrashListResponse(BaseModel):
    """List of recorded crash reports for a server."""

    server_id: str
    items: list[ServerCrashOut] = Field(default_factory=list)
    total: int = 0
