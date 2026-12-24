"""Pydantic v2 schemas for backup configurations, backups, rollbacks, and server schedules."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.security.paths import PathSecurityError
from app.services.backup_archive import validate_exclude_paths
from app.services.backup_metadata import parse_backup_metadata_json

if TYPE_CHECKING:
    from app.models.backup import Backup, BackupConfig

BackupMode = Literal["live", "cold"]
BackupArchiveMode = Literal["live", "cold", "offline"]
BackupTrigger = Literal["manual", "scheduled", "pre_rollback", "pre_upgrade"]
BackupStatus = Literal["running", "completed", "failed"]

ScheduleAction = Literal[
    "start_server",
    "restart_server",
    "shutdown_server",
    "backup_server",
    "custom_command",
]
ScheduleType = Literal["interval", "daily", "every_x_days", "weekly"]
IntervalUnit = Literal["minutes", "hours", "days"]

_TIME_OF_DAY_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
MAX_COMMAND_ITEMS = 20
MAX_COMMAND_LENGTH = 500


def _validate_command_list(commands: list[str]) -> list[str]:
    if len(commands) > MAX_COMMAND_ITEMS:
        raise ValueError(f"At most {MAX_COMMAND_ITEMS} commands are allowed.")
    cleaned: list[str] = []
    for raw in commands:
        item = raw.strip()
        if not item:
            continue
        if len(item) > MAX_COMMAND_LENGTH:
            raise ValueError(f"Command exceeds {MAX_COMMAND_LENGTH} characters.")
        if "\x00" in item or "\r" in item or "\n" in item:
            raise ValueError("Commands must not contain newline or null-byte characters.")
        cleaned.append(item)
    return cleaned


def _validate_excludes(patterns: list[str]) -> list[str]:
    try:
        return validate_exclude_paths(patterns)
    except PathSecurityError as exc:
        raise ValueError(str(exc)) from exc


class BackupConfigCreateRequest(BaseModel):
    """Payload to create a named backup configuration for a server."""

    name: str = Field(min_length=1, max_length=100)
    mode: BackupMode = "live"
    max_backups: int = Field(default=10, ge=1, le=100)
    exclude_paths: list[str] = Field(default_factory=list)
    before_commands: list[str] = Field(default_factory=list)
    after_commands: list[str] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Backup config name must not be empty.")
        return cleaned

    @field_validator("exclude_paths")
    @classmethod
    def _clean_excludes(cls, value: list[str]) -> list[str]:
        return _validate_excludes(value)

    @field_validator("before_commands", "after_commands")
    @classmethod
    def _clean_commands(cls, value: list[str]) -> list[str]:
        return _validate_command_list(value)


class BackupConfigUpdateRequest(BaseModel):
    """Payload to update a named backup configuration."""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    mode: BackupMode | None = None
    max_backups: int | None = Field(default=None, ge=1, le=100)
    exclude_paths: list[str] | None = None
    before_commands: list[str] | None = None
    after_commands: list[str] | None = None

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Backup config name must not be empty.")
        return cleaned

    @field_validator("exclude_paths")
    @classmethod
    def _clean_excludes(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return _validate_excludes(value)

    @field_validator("before_commands", "after_commands")
    @classmethod
    def _clean_commands(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return _validate_command_list(value)


class BackupConfigOut(BaseModel):
    """Serialized backup configuration."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    server_id: str
    name: str
    mode: str
    max_backups: int
    exclude_paths: list[str]
    before_commands: list[str]
    after_commands: list[str]
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_orm_model(cls, model: BackupConfig) -> BackupConfigOut:
        """Build BackupConfigOut decoding JSON list columns."""
        return cls(
            id=model.id,
            server_id=model.server_id,
            name=model.name,
            mode=model.mode,
            max_backups=model.max_backups,
            exclude_paths=list(json.loads(model.exclude_paths_json or "[]")),
            before_commands=list(json.loads(model.before_commands_json or "[]")),
            after_commands=list(json.loads(model.after_commands_json or "[]")),
            created_at=model.created_at,
            updated_at=model.updated_at,
        )


class BackupCreateRequest(BaseModel):
    """Payload to trigger a manual backup (with optional BackupConfig profile)."""

    config_id: str | None = Field(default=None, min_length=3, max_length=48)
    note: str | None = Field(default=None, max_length=200)
    skip_countdown: bool = False

    @field_validator("note")
    @classmethod
    def _clean_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class BackupRestoreRequest(BaseModel):
    """Payload to trigger an atomic one-click rollback."""

    create_pre_rollback_backup: bool = True
    restart_after_restore: bool = True


class BackupServerMetadataOut(BaseModel):
    """Secret-free server metadata recorded with a backup archive."""

    mc_type: str
    mc_version: str
    detected_mc_version: str | None = None
    image: str
    modpack_platform: str | None = None
    modpack_project_id: str | None = None
    modpack_slug: str | None = None
    modpack_name: str | None = None
    modpack_version_id: str | None = None
    modpack_version_name: str | None = None


class BackupOut(BaseModel):
    """Serialized backup archive record."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    server_id: str
    config_id: str | None
    config_name: str | None
    filename: str
    trigger: str
    mode: str
    status: str
    restart_after: bool
    note: str | None
    size_bytes: int | None
    uncompressed_bytes: int | None
    sha256: str | None
    server_metadata: BackupServerMetadataOut | None = None
    error_message: str | None
    created_at: datetime
    completed_at: datetime | None

    @classmethod
    def from_orm_model(cls, model: Backup) -> BackupOut:
        """Build BackupOut decoding stored server metadata JSON safely."""
        parsed_meta = parse_backup_metadata_json(model.server_metadata_json)
        meta_out = (
            BackupServerMetadataOut(
                mc_type=parsed_meta.mc_type,
                mc_version=parsed_meta.mc_version,
                detected_mc_version=parsed_meta.detected_mc_version,
                image=parsed_meta.image,
                modpack_platform=parsed_meta.modpack_platform,
                modpack_project_id=parsed_meta.modpack_project_id,
                modpack_slug=parsed_meta.modpack_slug,
                modpack_name=parsed_meta.modpack_name,
                modpack_version_id=parsed_meta.modpack_version_id,
                modpack_version_name=parsed_meta.modpack_version_name,
            )
            if parsed_meta is not None
            else None
        )
        return cls(
            id=model.id,
            server_id=model.server_id,
            config_id=model.config_id,
            config_name=model.config_name,
            filename=model.filename,
            trigger=model.trigger,
            mode=model.mode,
            status=model.status,
            restart_after=model.restart_after,
            note=model.note,
            size_bytes=model.size_bytes,
            uncompressed_bytes=model.uncompressed_bytes,
            sha256=model.sha256,
            server_metadata=meta_out,
            error_message=model.error_message,
            created_at=model.created_at,
            completed_at=model.completed_at,
        )


class BackupListResponse(BaseModel):
    """Backup history list plus free space on the backup filesystem."""

    items: list[BackupOut]
    free_disk_bytes: int


class FileTreeNode(BaseModel):
    """Directory or file entry returned for interactive backup exclusions."""

    name: str
    path: str
    is_dir: bool
    has_children: bool = False
    size_bytes: int | None = None
    children: list[FileTreeNode] | None = None


class ServerFileTreeResponse(BaseModel):
    """Server directory tree slice for the backup exclusion picker."""

    exists: bool
    base_path: str
    entries: list[FileTreeNode]
    truncated: bool = False


def _normalize_days_of_week(
    days_of_week: list[int] | None,
    day_of_week: int | None,
) -> list[int] | None:
    raw = (
        days_of_week
        if days_of_week is not None
        else ([day_of_week] if day_of_week is not None else None)
    )
    if raw is None:
        return None
    seen: set[int] = set()
    cleaned: list[int] = []
    for day in raw:
        if not (0 <= day <= 6):
            raise ValueError("days_of_week values must be between 0 (Monday) and 6 (Sunday).")
        if day not in seen:
            seen.add(day)
            cleaned.append(day)
    cleaned.sort()
    return cleaned


def _validate_schedule_fields(
    *,
    action: str,
    backup_config_id: str | None,
    custom_command: str | None,
    schedule_type: str,
    interval_value: int | None,
    interval_unit: str | None,
    time_of_day: str | None,
    day_of_week: int | None,
    days_of_week: list[int] | None = None,
) -> list[int] | None:
    if action == "backup_server" and not backup_config_id:
        raise ValueError("backup_config_id is required when action is 'backup_server'.")
    if action == "custom_command":
        if not custom_command or not custom_command.strip():
            raise ValueError("custom_command is required when action is 'custom_command'.")
        if "\x00" in custom_command or "\r" in custom_command or "\n" in custom_command:
            raise ValueError("custom_command must not contain newline or null-byte characters.")

    normalized_days: list[int] | None = None
    if schedule_type == "interval":
        if interval_value is None or not (1 <= interval_value <= 10080):
            raise ValueError("interval_value must be between 1 and 10080.")
        if interval_unit not in ("minutes", "hours", "days"):
            raise ValueError("interval_unit must be 'minutes', 'hours', or 'days'.")
    elif schedule_type == "daily":
        if not time_of_day or not _TIME_OF_DAY_RE.fullmatch(time_of_day):
            raise ValueError("time_of_day must follow 'HH:MM' (00:00-23:59) format.")
    elif schedule_type == "every_x_days":
        if interval_value is None or not (1 <= interval_value <= 365):
            raise ValueError("interval_value must be between 1 and 365 for 'every_x_days'.")
        if not time_of_day or not _TIME_OF_DAY_RE.fullmatch(time_of_day):
            raise ValueError("time_of_day must follow 'HH:MM' (00:00-23:59) format.")
    elif schedule_type == "weekly":
        if not time_of_day or not _TIME_OF_DAY_RE.fullmatch(time_of_day):
            raise ValueError("time_of_day must follow 'HH:MM' (00:00-23:59) format.")
        normalized_days = _normalize_days_of_week(days_of_week, day_of_week)
        if not normalized_days:
            raise ValueError("At least one day of the week must be selected for weekly schedules.")

    return normalized_days


class ServerScheduleCreateRequest(BaseModel):
    """Payload to create a scheduled server task."""

    name: str = Field(min_length=1, max_length=100)
    action: ScheduleAction
    backup_config_id: str | None = Field(default=None, min_length=3, max_length=48)
    custom_command: str | None = Field(default=None, max_length=500)
    schedule_type: ScheduleType
    interval_value: int | None = Field(default=None, ge=1, le=10080)
    interval_unit: IntervalUnit | None = None
    time_of_day: str | None = Field(default=None, max_length=5)
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    days_of_week: list[int] | None = None
    enabled: bool = True
    delete_after_execution: bool = False

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Schedule name must not be empty.")
        return cleaned

    @field_validator("custom_command")
    @classmethod
    def _clean_cmd(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> ServerScheduleCreateRequest:
        normalized_days = _validate_schedule_fields(
            action=self.action,
            backup_config_id=self.backup_config_id,
            custom_command=self.custom_command,
            schedule_type=self.schedule_type,
            interval_value=self.interval_value,
            interval_unit=self.interval_unit,
            time_of_day=self.time_of_day,
            day_of_week=self.day_of_week,
            days_of_week=self.days_of_week,
        )
        if self.schedule_type == "weekly" and normalized_days is not None:
            self.days_of_week = normalized_days
            self.day_of_week = normalized_days[0]
        return self


class ServerScheduleUpdateRequest(BaseModel):
    """Payload to update an existing server schedule."""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    action: ScheduleAction | None = None
    backup_config_id: str | None = Field(default=None, min_length=3, max_length=48)
    custom_command: str | None = Field(default=None, max_length=500)
    schedule_type: ScheduleType | None = None
    interval_value: int | None = Field(default=None, ge=1, le=10080)
    interval_unit: IntervalUnit | None = None
    time_of_day: str | None = Field(default=None, max_length=5)
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    days_of_week: list[int] | None = None
    enabled: bool | None = None
    delete_after_execution: bool | None = None

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Schedule name must not be empty.")
        return cleaned

    @field_validator("custom_command")
    @classmethod
    def _clean_cmd(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ServerScheduleOut(BaseModel):
    """Serialized server schedule including computed next execution time."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    server_id: str
    name: str
    action: str
    backup_config_id: str | None
    backup_config_name: str | None = None
    custom_command: str | None
    schedule_type: str
    interval_value: int | None
    interval_unit: str | None
    time_of_day: str | None
    day_of_week: int | None
    days_of_week: list[int] | None = None
    enabled: bool
    delete_after_execution: bool
    last_run_at: datetime | None
    last_status: str | None
    last_error: str | None
    next_run_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
