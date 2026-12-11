"""Application configuration using Pydantic v2 settings."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.security.paths import validate_host_data_dir


class Settings(BaseSettings):
    """Runtime settings for VoxelPod."""

    model_config = SettingsConfigDict(
        env_prefix="VOXELPOD_",
        extra="ignore",
    )

    data_dir: Path = Path("/data")
    host_data_dir: str = "/data"
    uid: int = 1000
    gid: int = 1000
    docker_proxy_url: str = Field(
        default="http://socket-proxy:2375",
        validation_alias=AliasChoices("DOCKER_PROXY_URL", "VOXELPOD_DOCKER_PROXY_URL"),
    )
    rcon_address_mode: Literal["dns", "bridge_ip"] = "dns"
    mc_bind_address: str = "0.0.0.0"  # noqa: S104 - intentional default per ADR 0005
    mc_network: str = "voxelpod-mc"
    static_dir: Path | None = None

    @field_validator("host_data_dir")
    @classmethod
    def _validate_host_data_dir(cls, value: str) -> str:
        return validate_host_data_dir(value).as_posix()

    @field_validator("uid", "gid")
    @classmethod
    def _validate_non_root_id(cls, value: int) -> int:
        if not (1 <= value <= 65534):
            raise ValueError("UID/GID must be between 1 and 65534 (non-root).")
        return value

    @field_validator("docker_proxy_url")
    @classmethod
    def _validate_proxy_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
            raise ValueError("docker_proxy_url must use http:// or https://.")
        return cleaned

    @property
    def database_url(self) -> str:
        """Async SQLite connection URL."""
        db_path = self.data_dir.resolve() / "app" / "voxelpod.db"
        return f"sqlite+aiosqlite:///{db_path.as_posix()}"

    @property
    def sync_database_url(self) -> str:
        """Synchronous SQLite connection URL for Alembic migrations."""
        db_path = self.data_dir.resolve() / "app" / "voxelpod.db"
        return f"sqlite:///{db_path.as_posix()}"
