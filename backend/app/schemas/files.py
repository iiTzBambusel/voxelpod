"""Pydantic v2 schemas for the per-server file explorer API."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ReadOnlyReason = Literal["managed_config_editor", "server_running", "server_busy"]


class FileBreadcrumb(BaseModel):
    """Single path segment in a directory breadcrumb trail."""

    name: str
    path: str


class FileEntryOut(BaseModel):
    """Single file or directory entry returned in a directory listing or mutation."""

    name: str
    path: str
    is_dir: bool
    size_bytes: int | None
    modified_at: datetime | None
    read_only: bool
    managed_hint: Literal["config_editor"] | None = None
    is_world_path: bool = False
    editable: bool = False


class FileListResponse(BaseModel):
    """Directory listing response for a server's data folder."""

    exists: bool
    current_path: str
    breadcrumbs: list[FileBreadcrumb]
    entries: list[FileEntryOut]
    truncated: bool
    max_upload_bytes: int
    max_edit_bytes: int
    world_name: str
    free_disk_bytes: int
    read_only_mode: bool
    runtime_state: str


class FileContentResponse(BaseModel):
    """Text file content response for the inline viewer/editor."""

    path: str
    name: str
    content: str
    size_bytes: int
    modified_at: datetime | None
    writable: bool
    read_only_reason: ReadOnlyReason | None = None
    managed_hint: Literal["config_editor"] | None = None


class FileContentUpdateRequest(BaseModel):
    """Request payload for saving edited text file content."""

    path: str = Field(min_length=1, max_length=500)
    content: str


class FileMkdirRequest(BaseModel):
    """Request payload for creating a new directory."""

    path: str = Field(default="", max_length=500)
    name: str = Field(min_length=1, max_length=255)


class FileRenameRequest(BaseModel):
    """Request payload for renaming a file or directory within its parent folder."""

    path: str = Field(min_length=1, max_length=500)
    new_name: str = Field(min_length=1, max_length=255)


class FileBulkPathsRequest(BaseModel):
    """Request payload for bulk ZIP download or bulk delete."""

    paths: list[str] = Field(min_length=1, max_length=500)


class FileBulkDeleteResponse(BaseModel):
    """Response payload summarizing deleted entries."""

    deleted_count: int
    deleted_paths: list[str]
