"""Secret-free server metadata embedded in VoxelPod backups (.voxelpod-meta.json)."""

from __future__ import annotations

import json
import re
import tarfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast

import zstandard as zstd
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator

from app import __version__
from app.models.server import Server
from app.providers.base import (
    ALL_MC_TYPES,
    ModpackPlatform,
    ModpackSpec,
    ProviderError,
    validate_allowed_image,
)

BACKUP_META_FILENAME = ".voxelpod-meta.json"
BACKUP_META_SCHEMA_VERSION = 1
MAX_BACKUP_META_BYTES = 16_384

_MC_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")


class BackupServerMetadata(BaseModel):
    """Validated, secret-free server metadata stored inside backup archives and SQLite."""

    model_config = ConfigDict(extra="ignore")

    schema_version: Literal[1] = 1
    voxelpod_version: str = __version__
    created_at: str
    mc_type: str
    mc_version: str
    detected_mc_version: str | None = None
    image: str
    modpack_platform: ModpackPlatform | None = None
    modpack_project_id: str | None = None
    modpack_slug: str | None = None
    modpack_name: str | None = None
    modpack_version_id: str | None = None
    modpack_version_name: str | None = None

    @field_validator("mc_type")
    @classmethod
    def _validate_mc_type(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned not in ALL_MC_TYPES:
            raise ValueError(f"Unsupported mc_type '{value}'.")
        return cleaned

    @field_validator("mc_version")
    @classmethod
    def _validate_mc_version(cls, value: str) -> str:
        cleaned = value.strip()
        if not _MC_VERSION_RE.fullmatch(cleaned):
            raise ValueError("Invalid mc_version.")
        return cleaned

    @field_validator("detected_mc_version")
    @classmethod
    def _validate_detected_mc_version(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if not _MC_VERSION_RE.fullmatch(cleaned):
            raise ValueError("Invalid detected_mc_version.")
        return cleaned

    @field_validator("image")
    @classmethod
    def _validate_image(cls, value: str) -> str:
        try:
            return validate_allowed_image(value.strip())
        except ProviderError as exc:
            raise ValueError(str(exc)) from exc

    @field_validator(
        "voxelpod_version",
        "created_at",
        "modpack_project_id",
        "modpack_slug",
        "modpack_name",
        "modpack_version_id",
        "modpack_version_name",
    )
    @classmethod
    def _clean_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
            raise ValueError("Metadata fields must not contain control characters.")
        return cleaned[:160]

    @model_validator(mode="after")
    def _validate_modpack_consistency(self) -> BackupServerMetadata:
        if self.modpack_platform is not None:
            if not self.modpack_project_id:
                raise ValueError("modpack_project_id is required when modpack_platform is set.")
            ModpackSpec(
                platform=self.modpack_platform,
                project_id=self.modpack_project_id,
                slug=self.modpack_slug,
                version_id=self.modpack_version_id,
            )
            expected_type_map: dict[ModpackPlatform, str] = {
                "modrinth": "MODRINTH",
                "curseforge": "AUTO_CURSEFORGE",
                "ftb": "FTBA",
            }
            if self.mc_type != expected_type_map[self.modpack_platform]:
                raise ValueError("mc_type does not match modpack_platform.")
        return self


def build_backup_metadata_from_server(server: Server) -> BackupServerMetadata:
    """Create validated BackupServerMetadata from a Server ORM instance."""
    platform: ModpackPlatform | None = None
    if server.modpack_platform in ("modrinth", "curseforge", "ftb"):
        platform = cast(ModpackPlatform, server.modpack_platform)

    return BackupServerMetadata(
        schema_version=1,
        voxelpod_version=__version__,
        created_at=datetime.now(UTC).isoformat(),
        mc_type=server.mc_type,
        mc_version=server.mc_version,
        detected_mc_version=server.detected_mc_version,
        image=server.image,
        modpack_platform=platform,
        modpack_project_id=server.modpack_project_id,
        modpack_slug=server.modpack_slug,
        modpack_name=server.modpack_name,
        modpack_version_id=server.modpack_version_id,
        modpack_version_name=server.modpack_version_name,
    )


def serialize_backup_metadata(meta: BackupServerMetadata) -> bytes:
    """Serialize BackupServerMetadata to deterministic UTF-8 JSON bytes."""
    return json.dumps(meta.model_dump(mode="json"), sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def parse_backup_metadata_bytes(raw: bytes) -> BackupServerMetadata | None:
    """Safely parse and validate untrusted .voxelpod-meta.json bytes."""
    if not raw or len(raw) > MAX_BACKUP_META_BYTES:
        return None
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    try:
        return BackupServerMetadata.model_validate(payload)
    except (ValidationError, ValueError):
        return None


def parse_backup_metadata_json(raw: str | None) -> BackupServerMetadata | None:
    """Safely parse stored server_metadata_json column text."""
    if not raw or not raw.strip():
        return None
    encoded = raw.encode("utf-8", errors="ignore")
    return parse_backup_metadata_bytes(encoded)


def extract_backup_metadata_from_tar_zst(archive_path: Path) -> BackupServerMetadata | None:
    """Stream a .tar.zst backup archive and extract .voxelpod-meta.json if present."""
    if archive_path.is_symlink() or not archive_path.is_file():
        return None
    try:
        with open(archive_path, "rb") as raw_handle:
            decompressor = zstd.ZstdDecompressor()
            with decompressor.stream_reader(raw_handle, closefd=False) as zst_stream:
                with tarfile.open(fileobj=zst_stream, mode="r|") as tar:
                    for member in tar:
                        if not member.isreg() or member.issym() or member.islnk():
                            continue
                        cleaned_name = member.name.removeprefix("./").lstrip("/")
                        if cleaned_name != BACKUP_META_FILENAME:
                            continue
                        if member.size <= 0 or member.size > MAX_BACKUP_META_BYTES:
                            return None
                        extracted = tar.extractfile(member)
                        if extracted is None:
                            return None
                        with extracted:
                            raw_bytes = extracted.read(MAX_BACKUP_META_BYTES + 1)
                        return parse_backup_metadata_bytes(raw_bytes)
    except (OSError, tarfile.TarError, zstd.ZstdError):
        return None
    return None
