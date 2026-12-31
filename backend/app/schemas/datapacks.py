"""Pydantic schemas for per-server world datapack browsing, dependency planning, and management."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.files import ReadOnlyReason

DatapackPlatform = Literal["modrinth", "curseforge"]
DatapackSort = Literal["downloads", "updated", "newest", "relevance"]
DatapackEntryType = Literal["archive", "directory"]
DatapackDependencyType = Literal["required", "optional", "incompatible", "embedded"]
DatapackReleaseType = Literal["release", "beta", "alpha"]


class DatapackDependentRef(BaseModel):
    """Reference to an installed datapack that depends on another datapack."""

    datapack_id: str
    name: str
    platform: DatapackPlatform
    project_id: str


class InstalledDatapackOut(BaseModel):
    """Single installed datapack entry (managed archive, unmanaged archive, or directory)."""

    kind: Literal["managed", "unmanaged"]
    entry_type: DatapackEntryType = "archive"
    can_toggle: bool = True
    id: str | None = None
    filename: str
    disk_filename: str
    enabled: bool
    file_size_bytes: int
    modified_at: datetime | None = None
    platform: DatapackPlatform | None = None
    project_id: str | None = None
    slug: str | None = None
    name: str
    author: str | None = None
    icon_url: str | None = None
    website_url: str | None = None
    version_id: str | None = None
    version_name: str | None = None
    mc_version: str | None = None
    installed_as_dependency: bool = False
    installed_at: datetime | None = None
    updated_at: datetime | None = None
    dependents: list[DatapackDependentRef] = Field(default_factory=list)


class ServerDatapacksListResponse(BaseModel):
    """Response for GET /api/servers/{server_id}/datapacks."""

    server_id: str
    world_name: str
    world_exists: bool
    configured_mc_version: str
    resolved_mc_version: str | None = None
    version_unresolved: bool = False
    read_only: bool
    read_only_reason: ReadOnlyReason | None = None
    curseforge_configured: bool
    datapacks: list[InstalledDatapackOut] = Field(default_factory=list)


class DatapackSearchItem(BaseModel):
    """Normalized datapack search result."""

    platform: DatapackPlatform
    project_id: str
    slug: str
    name: str
    summary: str
    author: str | None = None
    icon_url: str | None = None
    website_url: str | None = None
    downloads: int
    updated_at: datetime | None = None
    installed: bool = False
    installed_version_name: str | None = None


class DatapackSearchResponse(BaseModel):
    """Paginated datapack search response."""

    platform: DatapackPlatform
    items: list[DatapackSearchItem]
    total: int
    page: int
    page_size: int
    total_pages: int
    curseforge_configured: bool = True


class DatapackVersionOut(BaseModel):
    """Single compatible version of a datapack."""

    version_id: str
    version_name: str
    release_type: DatapackReleaseType = "release"
    published_at: datetime | None = None
    filename: str
    file_size_bytes: int
    download_allowed: bool = True
    mc_versions: list[str] = Field(default_factory=list)


class DatapackDetailResponse(BaseModel):
    """Detailed datapack metadata and compatible versions for a server."""

    platform: DatapackPlatform
    project_id: str
    slug: str
    name: str
    summary: str
    author: str | None = None
    icon_url: str | None = None
    website_url: str | None = None
    downloads: int
    versions: list[DatapackVersionOut] = Field(default_factory=list)


class DatapackPlanItem(BaseModel):
    """Planned datapack or required dependency for install/update preview."""

    platform: DatapackPlatform
    project_id: str
    slug: str
    name: str
    version_id: str
    version_name: str
    filename: str
    file_size_bytes: int
    icon_url: str | None = None
    website_url: str | None = None
    download_allowed: bool = True
    manual_download_url: str | None = None
    already_installed: bool = False
    is_primary: bool = False
    is_update: bool = False
    current_version_name: str | None = None


class DatapackPlanHint(BaseModel):
    """Optional or incompatible dependency hint."""

    platform: DatapackPlatform
    project_id: str
    name: str
    dependency_type: DatapackDependencyType
    website_url: str | None = None
    already_installed: bool = False


class DatapackPlanRequest(BaseModel):
    """Request payload for previewing a datapack install or update plan."""

    platform: DatapackPlatform
    project_id: str = Field(min_length=1, max_length=128)
    version_id: str | None = Field(default=None, max_length=128)


class DatapackPlanResponse(BaseModel):
    """Resolved install/update plan including required dependencies and warnings."""

    primary: DatapackPlanItem
    dependencies: list[DatapackPlanItem] = Field(default_factory=list)
    optional_dependencies: list[DatapackPlanHint] = Field(default_factory=list)
    incompatible_datapacks: list[DatapackPlanHint] = Field(default_factory=list)
    blocked_items: list[DatapackPlanItem] = Field(default_factory=list)
    can_install: bool = True


class DatapackInstallRequest(BaseModel):
    """Request payload for 1-click datapack installation."""

    platform: DatapackPlatform
    project_id: str = Field(min_length=1, max_length=128)
    version_id: str | None = Field(default=None, max_length=128)


class DatapackInstallResponse(BaseModel):
    """Result of a completed datapack installation batch."""

    installed: list[InstalledDatapackOut]
    skipped_dependencies: list[str] = Field(default_factory=list)


class DatapackUpdateCandidate(BaseModel):
    """Single available datapack update returned by check-updates."""

    datapack_id: str
    name: str
    platform: DatapackPlatform
    project_id: str
    current_version_id: str
    current_version_name: str
    latest_version_id: str
    latest_version_name: str
    latest_filename: str
    latest_file_size_bytes: int
    published_at: datetime | None = None
    download_allowed: bool = True
    manual_download_url: str | None = None


class DatapackUpdateCheckResponse(BaseModel):
    """Response for manual Check for Updates."""

    checked_at: datetime
    world_name: str
    updates: list[DatapackUpdateCandidate] = Field(default_factory=list)


class DatapackToggleRequest(BaseModel):
    """Request payload for enabling or disabling an archive datapack."""

    datapack_id: str | None = Field(default=None, max_length=48)
    filename: str | None = Field(default=None, max_length=255)
    enabled: bool
    force: bool = False


class DatapackUpdateRequest(BaseModel):
    """Request payload for updating a managed datapack."""

    version_id: str | None = Field(default=None, max_length=128)
