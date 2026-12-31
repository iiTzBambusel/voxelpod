"""Application configuration using Pydantic v2 settings."""

from __future__ import annotations

import ipaddress
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.providers.base import validate_allowed_image
from app.security.paths import validate_host_data_dir

type IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


def _normalize_public_origin(raw_url: str) -> str:
    parsed = urlparse(raw_url)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("public_url must use http:// or https:// with a valid hostname.")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ValueError("public_url must not contain a path, query, or fragment.")
    host = parsed.hostname.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port = parsed.port
    if port is None or (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


class Settings(BaseSettings):
    """Runtime settings for VoxelPod."""

    model_config = SettingsConfigDict(
        env_prefix="VOXELPOD_",
        extra="ignore",
    )

    data_dir: Path = Path("/data")
    host_data_dir: str | None = None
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

    # Stage 1b: Encryption at rest, auth, sessions & reverse-proxy settings
    master_key: SecretStr | None = None
    master_key_file: Path | None = None
    trusted_proxies: str = ""
    public_url: str | None = None
    cookie_secure: Literal["auto", "true", "false"] = "auto"
    session_sliding_days: int = Field(default=7, ge=1, le=90)
    session_absolute_days: int = Field(default=30, ge=1, le=365)
    session_cookie_name: str = "voxelpod_session"

    # Stage 1c: Server lifecycle, port allocation & live console
    port_range: str = "25565-25665"
    stop_timeout_seconds: int = Field(default=30, ge=5, le=300)
    enable_docker_events: bool = True
    default_mc_image: str = "itzg/minecraft-server:latest"

    # Stage 3: Backups, rollback & server schedules
    backup_max_concurrency: int = Field(default=2, ge=1, le=8)
    backup_zstd_level: int = Field(default=3, ge=1, le=19)
    backup_min_free_bytes: int = Field(default=512 * 1024 * 1024, ge=0)
    backup_pre_rollback_retention: int = Field(default=5, ge=1, le=50)
    backup_pre_upgrade_retention: int = Field(default=3, ge=1, le=50)
    backup_rcon_flush_delay_seconds: float = Field(default=1.0, ge=0.0, le=10.0)
    backup_countdown_tick_seconds: float = Field(default=1.0, ge=0.0, le=5.0)
    backup_rcon_ready_timeout_seconds: float = Field(default=180.0, ge=1.0, le=600.0)
    backup_rcon_ready_poll_seconds: float = Field(default=2.0, ge=0.01, le=30.0)
    enable_backup_scheduler: bool = True

    # Stage 4a: Resource stats & RAM overcommit thresholds
    ram_warning_threshold_percent: int = Field(default=80, ge=50, le=100)
    ram_confirm_threshold_percent: int = Field(default=95, ge=50, le=100)

    # Stage 4d: Append-only security & administrative audit log
    audit_retention_days: int = Field(default=90, ge=1, le=3650)
    audit_max_rows: int = Field(default=50000, ge=1000, le=500000)

    # Stage 5a: Per-server file explorer
    file_max_upload_mb: int = Field(default=1024, ge=1, le=10240)
    file_max_zip_download_mb: int = Field(default=0, ge=0, le=1048576)
    file_zip_max_concurrency: int = Field(default=2, ge=1, le=8)

    # Stage 5b: Server & world archive import
    import_max_upload_mb: int = Field(default=16384, ge=0, le=1048576)
    import_max_extract_mb: int = Field(default=32768, ge=0, le=1048576)
    import_staging_ttl_minutes: int = Field(default=120, ge=5, le=1440)

    # Update notifications
    update_check_enabled: bool = True

    # Stage 5c/5d: Downloadable system logs
    system_log_max_mb: int = Field(default=5, ge=1, le=50)
    system_log_backup_count: int = Field(default=3, ge=1, le=10)
    system_log_retention_days: int = Field(default=30, ge=0, le=3650)

    # Stage 6a: Discord webhooks
    webhook_timeout_seconds: float = Field(default=6.0, ge=1.0, le=30.0)
    webhook_max_concurrency: int = Field(default=4, ge=1, le=16)
    webhook_resource_check_interval_seconds: int = Field(default=300, ge=60, le=3600)
    webhook_update_check_interval_seconds: int = Field(default=21600, ge=600, le=86400)
    webhook_disk_critical_percent: int = Field(default=90, ge=50, le=99)
    webhook_ram_critical_percent: int = Field(default=90, ge=50, le=99)

    # Stage 7b: Per-server mod browser & verified downloads
    mod_max_file_mb: int = Field(default=256, ge=1, le=1024)

    # Stage 7c: Per-server world datapack browser & verified downloads
    datapack_max_file_mb: int = Field(default=128, ge=1, le=512)

    # Stage 7d: Persistent server crash diagnostics & log snapshots
    crash_log_max_lines: int = Field(default=200, ge=50, le=1000)
    crash_log_max_kb: int = Field(default=128, ge=16, le=512)
    crash_history_max_per_server: int = Field(default=10, ge=3, le=50)

    @field_validator("host_data_dir", mode="before")
    @classmethod
    def _validate_host_data_dir(cls, value: object) -> str | None:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return validate_host_data_dir(str(value)).as_posix()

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

    @field_validator("master_key_file", mode="before")
    @classmethod
    def _empty_path_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("master_key", mode="before")
    @classmethod
    def _empty_secret_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("trusted_proxies")
    @classmethod
    def _validate_trusted_proxies(cls, value: str) -> str:
        entries = [item.strip() for item in value.split(",") if item.strip()]
        for entry in entries:
            ipaddress.ip_network(entry, strict=False)
        return ",".join(entries)

    @field_validator("public_url")
    @classmethod
    def _validate_public_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().rstrip("/")
        if not cleaned:
            return None
        return _normalize_public_origin(cleaned)

    @model_validator(mode="after")
    def _validate_session_lifetimes(self) -> Settings:
        if self.session_absolute_days < self.session_sliding_days:
            raise ValueError("session_absolute_days must be >= session_sliding_days.")
        if self.ram_confirm_threshold_percent < self.ram_warning_threshold_percent:
            raise ValueError(
                "ram_confirm_threshold_percent must be >= ram_warning_threshold_percent."
            )
        return self

    @field_validator("port_range")
    @classmethod
    def _validate_port_range(cls, value: str) -> str:
        cleaned = value.strip()
        parts = cleaned.split("-")
        if len(parts) != 2:
            raise ValueError("port_range must follow 'start-end' format (e.g. '25565-25665').")
        try:
            start = int(parts[0].strip())
            end = int(parts[1].strip())
        except ValueError as exc:
            raise ValueError("port_range bounds must be integers.") from exc
        if not (1024 <= start <= end <= 65535):
            raise ValueError("port_range must satisfy 1024 <= start <= end <= 65535.")
        return f"{start}-{end}"

    @field_validator("default_mc_image")
    @classmethod
    def _validate_default_mc_image(cls, value: str) -> str:
        return validate_allowed_image(value.strip())

    @property
    def port_range_bounds(self) -> tuple[int, int]:
        """Return parsed (start_port, end_port) tuple for automatic port allocation."""
        start_s, end_s = self.port_range.split("-", maxsplit=1)
        return int(start_s), int(end_s)

    @property
    def trusted_proxy_networks(self) -> tuple[IPNetwork, ...]:
        """Parsed trusted proxy IP/CIDR networks."""
        if not self.trusted_proxies:
            return ()
        return tuple(
            ipaddress.ip_network(entry, strict=False)
            for entry in self.trusted_proxies.split(",")
            if entry
        )

    @property
    def public_origin(self) -> str | None:
        """Normalized public origin (scheme://host[:port]) if configured."""
        return self.public_url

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

    @property
    def file_max_upload_bytes(self) -> int:
        """Maximum allowed upload size per file in bytes."""
        return self.file_max_upload_mb * 1024 * 1024

    @property
    def file_max_zip_download_bytes(self) -> int | None:
        """Optional maximum uncompressed/zipped download cap in bytes, or None if unlimited."""
        if self.file_max_zip_download_mb <= 0:
            return None
        return self.file_max_zip_download_mb * 1024 * 1024

    @property
    def import_max_upload_bytes(self) -> int | None:
        """Maximum import archive upload size in bytes, or None if unlimited."""
        if self.import_max_upload_mb <= 0:
            return None
        return self.import_max_upload_mb * 1024 * 1024

    @property
    def import_max_extract_bytes(self) -> int | None:
        """Maximum extracted import size in bytes, or None if unlimited."""
        if self.import_max_extract_mb <= 0:
            return None
        return self.import_max_extract_mb * 1024 * 1024

    @property
    def mod_max_file_bytes(self) -> int:
        """Maximum allowed single mod download size in bytes."""
        return self.mod_max_file_mb * 1024 * 1024

    @property
    def datapack_max_file_bytes(self) -> int:
        """Maximum allowed single datapack download size in bytes."""
        return self.datapack_max_file_mb * 1024 * 1024

    @property
    def crash_log_max_bytes(self) -> int:
        """Maximum allowed crash log snapshot size in bytes."""
        return self.crash_log_max_kb * 1024
