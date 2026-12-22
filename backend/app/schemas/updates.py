"""Pydantic v2 schemas for VoxelPod release update checks."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

DeploymentMode = Literal["docker", "native"]


class UpdateCheckResponse(BaseModel):
    """Cached release status comparing the running version with GitHub Releases."""

    enabled: bool
    current_version: str
    deployment_mode: DeploymentMode = "docker"
    running_image_tag: str | None = None
    latest_version: str | None = None
    update_available: bool = False
    release_name: str | None = None
    release_url: str | None = None
    release_notes: str | None = None
    published_at: datetime | None = None
    checked_at: datetime | None = None
    check_failed: bool = False
