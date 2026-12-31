"""Pydantic schemas for per-server mod browsing, dependency planning, and management."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.files import ReadOnlyReason

ModPlatform = Literal["modrinth", "curseforge"]
ModSort = Literal["downloads", "updated", "newest", "relevance"]
ModEnvironmentSide = Literal["server_and_client", "server_only", "client_only", "unknown"]
ModDependencyType = Literal["required", "optional", "incompatible", "embedded"]
ModIneligibleReason = Literal["not_modloader", "modpack_managed"]
ModReleaseType = Literal["release", "beta", "alpha"]


class ModDependentRef(BaseModel):
    """Reference to an installed mod that depends on another mod."""

    mod_id: str
    name: str
    platform: ModPlatform
    project_id: str


class InstalledModOut(BaseModel):
    """Single installed mod entry (managed or unmanaged .jar/.jar.disabled)."""

    kind: Literal["managed", "unmanaged"]
    id: str | None = None
    filename: str
    disk_filename: str
    enabled: bool
    file_size_bytes: int
    modified_at: datetime | None = None
    platform: ModPlatform | None = None
    project_id: str | None = None
    slug: str | None = None
    name: str
    author: str | None = None
    icon_url: str | None = None
    website_url: str | None = None
    version_id: str | None = None
    version_name: str | None = None
    mc_version: str | None = None
    loader: str | None = None
    installed_as_dependency: bool = False
    installed_at: datetime | None = None
    updated_at: datetime | None = None
    dependents: list[ModDependentRef] = Field(default_factory=list)


class ServerModsListResponse(BaseModel):
    """Response for GET /api/servers/{server_id}/mods."""

    server_id: str
    eligible: bool
    ineligible_reason: ModIneligibleReason | None = None
    loader: str | None = None
    configured_mc_version: str
    resolved_mc_version: str | None = None
    version_unresolved: bool = False
    read_only: bool
    read_only_reason: ReadOnlyReason | None = None
    curseforge_configured: bool
    mods: list[InstalledModOut] = Field(default_factory=list)


class ModSearchItem(BaseModel):
    """Normalized mod search result."""

    platform: ModPlatform
    project_id: str
    slug: str
    name: str
    summary: str
    author: str | None = None
    icon_url: str | None = None
    website_url: str | None = None
    downloads: int
    environment_side: ModEnvironmentSide = "unknown"
    updated_at: datetime | None = None
    installed: bool = False
    installed_version_name: str | None = None


class ModSearchResponse(BaseModel):
    """Paginated mod search response."""

    platform: ModPlatform
    items: list[ModSearchItem]
    total: int
    page: int
    page_size: int
    total_pages: int
    curseforge_configured: bool = True
    client_side_filter_best_effort: bool = False


class ModVersionOut(BaseModel):
    """Single compatible version of a mod."""

    version_id: str
    version_name: str
    release_type: ModReleaseType = "release"
    published_at: datetime | None = None
    filename: str
    file_size_bytes: int
    download_allowed: bool = True
    mc_versions: list[str] = Field(default_factory=list)
    loaders: list[str] = Field(default_factory=list)


class ModDetailResponse(BaseModel):
    """Detailed mod metadata and compatible versions for a server."""

    platform: ModPlatform
    project_id: str
    slug: str
    name: str
    summary: str
    author: str | None = None
    icon_url: str | None = None
    website_url: str | None = None
    downloads: int
    environment_side: ModEnvironmentSide = "unknown"
    versions: list[ModVersionOut] = Field(default_factory=list)


class ModPlanItem(BaseModel):
    """Planned mod or required dependency for install/update preview."""

    platform: ModPlatform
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


class ModPlanHint(BaseModel):
    """Optional or incompatible dependency hint."""

    platform: ModPlatform
    project_id: str
    name: str
    dependency_type: ModDependencyType
    website_url: str | None = None
    already_installed: bool = False


class ModPlanRequest(BaseModel):
    """Request payload for previewing a mod install or update plan."""

    platform: ModPlatform
    project_id: str = Field(min_length=1, max_length=128)
    version_id: str | None = Field(default=None, max_length=128)


class ModPlanResponse(BaseModel):
    """Resolved install/update plan including required dependencies and warnings."""

    primary: ModPlanItem
    dependencies: list[ModPlanItem] = Field(default_factory=list)
    optional_dependencies: list[ModPlanHint] = Field(default_factory=list)
    incompatible_mods: list[ModPlanHint] = Field(default_factory=list)
    blocked_items: list[ModPlanItem] = Field(default_factory=list)
    can_install: bool = True


class ModInstallRequest(BaseModel):
    """Request payload for 1-click mod installation."""

    platform: ModPlatform
    project_id: str = Field(min_length=1, max_length=128)
    version_id: str | None = Field(default=None, max_length=128)


class ModInstallResponse(BaseModel):
    """Result of a completed mod installation batch."""

    installed: list[InstalledModOut]
    skipped_dependencies: list[str] = Field(default_factory=list)


class ModUpdateCandidate(BaseModel):
    """Single available mod update returned by check-updates."""

    mod_id: str
    name: str
    platform: ModPlatform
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


class ModUpdateCheckResponse(BaseModel):
    """Response for manual Check for Updates."""

    checked_at: datetime
    checked_count: int
    updates: list[ModUpdateCandidate] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ModUpdateRequest(BaseModel):
    """Request payload for updating a single managed mod."""

    version_id: str | None = Field(default=None, max_length=128)


class ModToggleRequest(BaseModel):
    """Request payload for enabling or disabling a managed or unmanaged mod."""

    mod_id: str | None = Field(default=None, max_length=48)
    filename: str | None = Field(default=None, max_length=255)
    enabled: bool
    force: bool = False
