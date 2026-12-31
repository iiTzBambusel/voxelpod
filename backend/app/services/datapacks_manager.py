"""Per-server world-scoped datapack orchestration: disk reconciliation and atomic ops."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import secrets
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.models.datapack import ServerDatapack
from app.models.server import Server
from app.schemas.datapacks import (
    DatapackDependentRef,
    DatapackDetailResponse,
    DatapackEntryType,
    DatapackInstallResponse,
    DatapackPlanResponse,
    DatapackPlatform,
    DatapackSearchResponse,
    DatapackSort,
    DatapackUpdateCheckResponse,
    InstalledDatapackOut,
    ServerDatapacksListResponse,
)
from app.schemas.files import ReadOnlyReason
from app.security.downloads import (
    CURSEFORGE_CDN_HOSTS,
    MODRINTH_CDN_HOSTS,
    DownloadInsufficientSpaceError,
    DownloadSecurityError,
    sanitize_download_filename,
)
from app.security.paths import (
    PathSecurityError,
    resolve_within_root,
    safe_remove_tree,
    validate_datapack_record_id,
)
from app.services.content_downloader import (
    ContentDownloadError,
    StagedDownload,
    cleanup_staged_downloads,
    commit_staged_downloads,
    download_verified_file,
)
from app.services.datapacks_catalog import (
    DatapacksCatalogService,
    ResolvedDatapackFile,
)
from app.services.file_explorer import is_hidden_internal_name
from app.services.server_properties import _parse_property_line

StateChangeCallback = Callable[[str, dict[str, Any]], Awaitable[None]]
DiskMutatedCallback = Callable[[str], None]

_SAFE_WORLD_NAME_RE = re.compile(r"^[A-Za-z0-9._() -]{1,128}$")
_MAX_DIR_SCAN_FILES = 5_000


class DatapacksManagerError(RuntimeError):
    """Base error for datapack management operations."""


class DatapacksVersionUnresolvedError(DatapacksManagerError):
    """Raised when a server's Minecraft version is unresolved Latest."""


class DatapacksInvalidWorldError(DatapacksManagerError):
    """Raised when level-name in server.properties is unsafe or points to a symlink."""


class DatapacksServerBusyError(DatapacksManagerError):
    """Raised when another server operation is active."""


class DatapacksServerMustBeStoppedError(DatapacksManagerError):
    """Raised when attempting to modify datapacks while the server is running."""


class DatapacksConflictError(DatapacksManagerError):
    """Raised on filename collision or invalid state transition."""


class DatapacksDependentsError(DatapacksManagerError):
    """Raised when disabling or removing a datapack still required by other datapacks."""

    def __init__(self, message: str, dependents: list[DatapackDependentRef]) -> None:
        super().__init__(message)
        self.dependents = dependents


class DatapacksNotFoundOnServerError(DatapacksManagerError):
    """Raised when a requested datapack or unmanaged entry does not exist on the server."""


class DatapacksDistributionBlockedError(DatapacksManagerError):
    """Raised when CurseForge third-party distribution is blocked for an item."""


class DatapacksInsufficientSpaceError(DatapacksManagerError):
    """Raised when disk space is insufficient for datapack downloads."""


class DatapacksDownloadFailedError(DatapacksManagerError):
    """Raised when downloading or verifying a datapack file fails."""


class DatapacksValidationRequestError(DatapacksManagerError):
    """Raised when an invalid datapack operation is requested (e.g. toggling a directory)."""


@dataclass(frozen=True, slots=True)
class _DiskDatapackEntry:
    entry_type: DatapackEntryType
    can_toggle: bool
    canonical_filename: str
    disk_filename: str
    enabled: bool
    size_bytes: int
    modified_at: datetime | None
    path: Path


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(65_536)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def _dir_size_bytes(root: Path) -> int:
    total = 0
    count = 0
    stack: list[Path] = [root]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if entry.is_symlink():
                        continue
                    if entry.is_file(follow_symlinks=False):
                        count += 1
                        if count > _MAX_DIR_SCAN_FILES:
                            return total
                        try:
                            total += entry.stat(follow_symlinks=False).st_size
                        except OSError:
                            continue
                    elif entry.is_dir(follow_symlinks=False):
                        stack.append(Path(entry.path))
        except OSError:
            continue
    return total


def resolve_world_name_strict(server_dir: Path) -> str:
    """Read and strictly validate level-name from server.properties (default 'world')."""
    try:
        props_path = resolve_within_root(server_dir, "server.properties", allow_symlinks=False)
    except PathSecurityError as exc:
        raise DatapacksInvalidWorldError(str(exc)) from exc

    if not props_path.exists():
        return "world"
    if props_path.is_symlink() or not props_path.is_file():
        raise DatapacksInvalidWorldError("server.properties must be a regular file.")

    try:
        text = props_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise DatapacksInvalidWorldError(f"Failed to read server.properties: {exc}") from exc

    for line in text.splitlines():
        parsed = _parse_property_line(line)
        if parsed is None:
            continue
        raw_key, _sep, value = parsed
        if raw_key.lower() != "level-name":
            continue
        cleaned = value.strip()
        if not cleaned:
            return "world"
        if (
            "\x00" in cleaned
            or "/" in cleaned
            or "\\" in cleaned
            or ":" in cleaned
            or ".." in cleaned
            or cleaned.startswith(".")
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned)
            or not _SAFE_WORLD_NAME_RE.fullmatch(cleaned)
        ):
            raise DatapacksInvalidWorldError(f"Unsafe level-name '{cleaned}' in server.properties.")
        return cleaned

    return "world"


def _scan_datapacks_dir(datapacks_dir: Path) -> list[_DiskDatapackEntry]:
    if datapacks_dir.is_symlink():
        raise DatapacksInvalidWorldError("Datapacks directory must not be a symlink.")
    if not datapacks_dir.exists() or not datapacks_dir.is_dir():
        return []

    entries: list[_DiskDatapackEntry] = []
    for entry in datapacks_dir.iterdir():
        if entry.is_symlink():
            continue
        name = entry.name
        if is_hidden_internal_name(name):
            continue

        if entry.is_file():
            lowered = name.lower()
            if lowered.endswith(".zip"):
                canonical = name
                enabled = True
            elif lowered.endswith(".zip.disabled"):
                canonical = name[: -len(".disabled")]
                enabled = False
            else:
                continue

            try:
                sanitize_download_filename(canonical, allowed_extensions=(".zip",))
                st = entry.stat(follow_symlinks=False)
            except (DownloadSecurityError, OSError):
                continue

            entries.append(
                _DiskDatapackEntry(
                    entry_type="archive",
                    can_toggle=True,
                    canonical_filename=canonical,
                    disk_filename=name,
                    enabled=enabled,
                    size_bytes=st.st_size,
                    modified_at=datetime.fromtimestamp(st.st_mtime, tz=UTC),
                    path=entry,
                )
            )
        elif entry.is_dir():
            if name.startswith(".") or ".." in name or "/" in name or "\\" in name:
                continue
            try:
                pack_meta = resolve_within_root(entry, "pack.mcmeta", allow_symlinks=False)
                if not pack_meta.is_file() or pack_meta.is_symlink():
                    continue
                st = entry.stat(follow_symlinks=False)
            except (PathSecurityError, OSError):
                continue

            entries.append(
                _DiskDatapackEntry(
                    entry_type="directory",
                    can_toggle=False,
                    canonical_filename=name,
                    disk_filename=name,
                    enabled=True,
                    size_bytes=_dir_size_bytes(entry),
                    modified_at=datetime.fromtimestamp(st.st_mtime, tz=UTC),
                    path=entry,
                )
            )

    entries.sort(key=lambda item: item.canonical_filename.lower())
    return entries


def _resolve_read_only_reason(server: Server) -> tuple[bool, ReadOnlyReason | None]:
    if server.active_operation != "none":
        return True, "server_busy"
    if server.runtime_state not in ("stopped", "crashed"):
        return True, "server_running"
    return False, None


def _resolve_mc_version(server: Server) -> str | None:
    raw = (server.mc_version or "").strip()
    if raw and raw.upper() != "LATEST":
        return raw
    if server.detected_mc_version and server.detected_mc_version.strip():
        return server.detected_mc_version.strip()
    return None


def _status_payload(server: Server) -> dict[str, Any]:
    return {
        "type": "status",
        "server_id": server.id,
        "runtime_state": server.runtime_state,
        "runtime_health": server.runtime_health,
        "active_operation": server.active_operation,
        "last_exit_code": server.last_exit_code,
        "last_error": server.last_error,
        "detected_mc_version": server.detected_mc_version,
        "last_oom_killed": server.last_oom_killed,
        "last_crash_cause": server.last_crash_cause,
        "last_crash_at": server.last_crash_at.isoformat() if server.last_crash_at else None,
    }


def _parse_required_deps(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(item) for item in parsed if isinstance(item, str) and item.strip()]
    except (ValueError, TypeError):
        return []
    return []


def _to_installed_out(
    row: ServerDatapack,
    disk: _DiskDatapackEntry,
    dependents: list[DatapackDependentRef],
) -> InstalledDatapackOut:
    return InstalledDatapackOut(
        kind="managed",
        entry_type="archive",
        can_toggle=True,
        id=row.id,
        filename=row.filename,
        disk_filename=disk.disk_filename,
        enabled=disk.enabled,
        file_size_bytes=disk.size_bytes,
        modified_at=disk.modified_at,
        platform=row.platform,  # type: ignore[arg-type]
        project_id=row.project_id,
        slug=row.slug,
        name=row.name,
        author=row.author,
        icon_url=row.icon_url,
        website_url=row.website_url,
        version_id=row.version_id,
        version_name=row.version_name,
        mc_version=row.mc_version,
        installed_as_dependency=row.installed_as_dependency,
        installed_at=row.installed_at,
        updated_at=row.updated_at,
        dependents=dependents,
    )


def _to_unmanaged_out(disk: _DiskDatapackEntry) -> InstalledDatapackOut:
    return InstalledDatapackOut(
        kind="unmanaged",
        entry_type=disk.entry_type,
        can_toggle=disk.can_toggle,
        id=None,
        filename=disk.canonical_filename,
        disk_filename=disk.disk_filename,
        enabled=disk.enabled,
        file_size_bytes=disk.size_bytes,
        modified_at=disk.modified_at,
        name=disk.canonical_filename,
        dependents=[],
    )


class DatapacksManager:
    """Orchestrates per-server world datapack listing, browsing, and atomic mutations."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        catalog: DatapacksCatalogService,
        settings: Settings,
        on_state_change: StateChangeCallback | None = None,
        on_disk_mutated: DiskMutatedCallback | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._catalog = catalog
        self._settings = settings
        self._on_state_change = on_state_change
        self._on_disk_mutated = on_disk_mutated

    def _server_dir(self, server_id: str) -> Path:
        servers_root = self._settings.data_dir.resolve() / "servers"
        return resolve_within_root(servers_root, server_id, allow_symlinks=False)

    def _resolve_world_paths(self, server_id: str) -> tuple[str, Path, Path, bool]:
        try:
            server_dir = self._server_dir(server_id)
            world_name = resolve_world_name_strict(server_dir)
            world_dir = resolve_within_root(server_dir, world_name, allow_symlinks=False)
            datapacks_dir = resolve_within_root(world_dir, "datapacks", allow_symlinks=False)
            level_dat = resolve_within_root(world_dir, "level.dat", allow_symlinks=False)
        except PathSecurityError as exc:
            raise DatapacksInvalidWorldError(str(exc)) from exc

        if world_dir.is_symlink() or datapacks_dir.is_symlink():
            raise DatapacksInvalidWorldError("World or datapacks directory must not be a symlink.")

        world_exists = (
            world_dir.is_dir()
            and not world_dir.is_symlink()
            and level_dat.is_file()
            and not level_dat.is_symlink()
        )
        return world_name, world_dir, datapacks_dir, world_exists

    def _notify_disk_mutated(self, server_id: str) -> None:
        if self._on_disk_mutated is not None:
            self._on_disk_mutated(server_id)

    async def _acquire_managing_lock(self, server_id: str) -> Server:
        now = datetime.now(UTC)
        async with self._session_factory() as db:
            stmt = (
                update(Server)
                .where(Server.id == server_id, Server.active_operation == "none")
                .values(active_operation="managing_datapacks", operation_started_at=now)
            )
            result = await db.execute(stmt)
            await db.commit()
            if (result.rowcount or 0) == 0:  # type: ignore[attr-defined]
                existing = await db.get(Server, server_id)
                if existing is None:
                    raise DatapacksNotFoundOnServerError(f"Server '{server_id}' not found.")
                raise DatapacksServerBusyError(
                    f"Server '{server_id}' is busy with operation '{existing.active_operation}'."
                )
            locked = await db.get(Server, server_id)
            if locked is None:
                raise DatapacksNotFoundOnServerError(f"Server '{server_id}' not found.")
            payload = _status_payload(locked)
        if self._on_state_change is not None:
            await self._on_state_change(server_id, payload)
        return locked

    async def _release_managing_lock(self, server_id: str) -> None:
        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is None:
                return
            if server.active_operation == "managing_datapacks":
                server.active_operation = "none"
                server.operation_started_at = None
                await db.commit()
                await db.refresh(server)
                payload = _status_payload(server)
            else:
                return
        if self._on_state_change is not None:
            await self._on_state_change(server_id, payload)

    async def _reconcile_rows(
        self,
        db: AsyncSession,
        server_id: str,
        world_name: str,
        datapacks_dir: Path,
    ) -> tuple[list[ServerDatapack], list[_DiskDatapackEntry], dict[str, _DiskDatapackEntry]]:
        disk_entries = await asyncio.to_thread(_scan_datapacks_dir, datapacks_dir)
        disk_archives = {
            item.canonical_filename: item for item in disk_entries if item.entry_type == "archive"
        }

        rows = list(
            (
                await db.execute(
                    select(ServerDatapack)
                    .where(
                        ServerDatapack.server_id == server_id,
                        ServerDatapack.world_name == world_name,
                    )
                    .order_by(ServerDatapack.name)
                )
            )
            .scalars()
            .all()
        )

        valid_rows: list[ServerDatapack] = []
        dirty = False
        for row in rows:
            disk = disk_archives.get(row.filename)
            if disk is None:
                await db.delete(row)
                dirty = True
                continue
            disk_hash = await asyncio.to_thread(_sha256_file, disk.path)
            if disk_hash != row.file_sha256:
                await db.delete(row)
                dirty = True
                continue
            valid_rows.append(row)

        if dirty:
            await db.commit()

        return valid_rows, disk_entries, disk_archives

    def _compute_dependents_map(
        self,
        rows: Sequence[ServerDatapack],
    ) -> dict[str, list[DatapackDependentRef]]:
        dependents: dict[str, list[DatapackDependentRef]] = {row.id: [] for row in rows}
        by_project: dict[tuple[str, str], ServerDatapack] = {
            (row.platform, row.project_id): row for row in rows
        }
        for consumer in rows:
            req_pids = _parse_required_deps(consumer.required_dependencies_json)
            for req_pid in req_pids:
                target = by_project.get((consumer.platform, req_pid))
                if target is not None and target.id != consumer.id:
                    dependents[target.id].append(
                        DatapackDependentRef(
                            datapack_id=consumer.id,
                            name=consumer.name,
                            platform=consumer.platform,  # type: ignore[arg-type]
                            project_id=consumer.project_id,
                        )
                    )
        return dependents

    def _require_stopped_for_mutation(self, server: Server) -> None:
        if server.runtime_state not in ("stopped", "crashed"):
            raise DatapacksServerMustBeStoppedError(
                "Datapacks can only be modified while the server is stopped or crashed."
            )
        if server.active_operation != "none":
            raise DatapacksServerBusyError(
                f"Server is currently busy with '{server.active_operation}'."
            )

    def _require_resolved_version(self, server: Server) -> str:
        resolved_mc = _resolve_mc_version(server)
        if resolved_mc is None:
            raise DatapacksVersionUnresolvedError(
                "Server Minecraft version is 'Latest' and has not been resolved yet."
            )
        return resolved_mc

    async def list_datapacks(
        self,
        server: Server,
        *,
        curseforge_configured: bool,
    ) -> ServerDatapacksListResponse:
        """List managed and unmanaged datapacks for the server's active world."""
        resolved_mc = _resolve_mc_version(server)
        read_only, read_only_reason = _resolve_read_only_reason(server)
        world_name, _world_dir, datapacks_dir, world_exists = await asyncio.to_thread(
            self._resolve_world_paths,
            server.id,
        )

        async with self._session_factory() as db:
            valid_rows, disk_entries, _ = await self._reconcile_rows(
                db, server.id, world_name, datapacks_dir
            )

        dependents_map = self._compute_dependents_map(valid_rows)
        managed_by_filename = {row.filename: row for row in valid_rows}

        items: list[InstalledDatapackOut] = []
        for disk in disk_entries:
            if disk.entry_type == "archive":
                row = managed_by_filename.get(disk.canonical_filename)
                if row is not None:
                    items.append(_to_installed_out(row, disk, dependents_map.get(row.id, [])))
                    continue
            items.append(_to_unmanaged_out(disk))

        items.sort(
            key=lambda item: (
                0 if item.kind == "managed" else 1,
                item.name.lower(),
            )
        )

        return ServerDatapacksListResponse(
            server_id=server.id,
            world_name=world_name,
            world_exists=world_exists,
            configured_mc_version=server.mc_version,
            resolved_mc_version=resolved_mc,
            version_unresolved=resolved_mc is None,
            read_only=read_only,
            read_only_reason=read_only_reason,
            curseforge_configured=curseforge_configured,
            datapacks=items,
        )

    async def search_datapacks(
        self,
        server: Server,
        *,
        platform: DatapackPlatform,
        query: str = "",
        sort: DatapackSort = "downloads",
        page: int = 1,
        page_size: int = 12,
        cf_api_key: str | None = None,
    ) -> DatapackSearchResponse:
        """Search compatible datapacks and annotate which ones are already installed."""
        resolved_mc = self._require_resolved_version(server)
        world_name, _world_dir, datapacks_dir, _world_exists = await asyncio.to_thread(
            self._resolve_world_paths,
            server.id,
        )

        result = await self._catalog.search(
            platform=platform,
            mc_version=resolved_mc,
            query=query,
            sort=sort,
            page=page,
            page_size=page_size,
            cf_api_key=cf_api_key,
        )

        async with self._session_factory() as db:
            valid_rows, _, _ = await self._reconcile_rows(db, server.id, world_name, datapacks_dir)
        installed_by_project = {(row.platform, row.project_id): row for row in valid_rows}

        annotated = []
        for item in result.items:
            existing = installed_by_project.get((item.platform, item.project_id))
            annotated.append(
                item.model_copy(
                    update={
                        "installed": existing is not None,
                        "installed_version_name": existing.version_name if existing else None,
                    }
                )
            )
        return result.model_copy(
            update={
                "items": annotated,
                "curseforge_configured": cf_api_key is not None,
            }
        )

    async def get_datapack_detail(
        self,
        server: Server,
        *,
        platform: DatapackPlatform,
        project_id: str,
        cf_api_key: str | None = None,
    ) -> DatapackDetailResponse:
        """Get datapack details and compatible versions for this server."""
        resolved_mc = self._require_resolved_version(server)
        return await self._catalog.get_detail(
            platform=platform,
            project_id=project_id,
            mc_version=resolved_mc,
            cf_api_key=cf_api_key,
        )

    async def plan_install(
        self,
        server: Server,
        *,
        platform: DatapackPlatform,
        project_id: str,
        version_id: str | None = None,
        cf_api_key: str | None = None,
    ) -> DatapackPlanResponse:
        """Resolve an install/update plan with required datapack dependencies."""
        resolved_mc = self._require_resolved_version(server)
        world_name, _world_dir, datapacks_dir, _world_exists = await asyncio.to_thread(
            self._resolve_world_paths,
            server.id,
        )
        async with self._session_factory() as db:
            valid_rows, _, _ = await self._reconcile_rows(db, server.id, world_name, datapacks_dir)
        installed_by_project = {(row.platform, row.project_id): row for row in valid_rows}

        batch = await self._catalog.resolve_install_batch(
            platform=platform,
            project_id=project_id,
            mc_version=resolved_mc,
            installed_by_project=installed_by_project,
            version_id=version_id,
            cf_api_key=cf_api_key,
        )
        return batch.plan

    async def install_datapack(
        self,
        server_id: str,
        *,
        platform: DatapackPlatform,
        project_id: str,
        version_id: str | None = None,
        cf_api_key: str | None = None,
    ) -> DatapackInstallResponse:
        """Download, verify (hash + pack.mcmeta), and atomically install datapack + deps."""
        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is None:
                raise DatapacksNotFoundOnServerError(f"Server '{server_id}' not found.")
            self._require_stopped_for_mutation(server)
            resolved_mc = self._require_resolved_version(server)

        world_name, _world_dir, datapacks_dir, _world_exists = await asyncio.to_thread(
            self._resolve_world_paths,
            server_id,
        )
        await self._acquire_managing_lock(server_id)
        staged: list[StagedDownload] = []
        try:
            async with self._session_factory() as db:
                valid_rows, _, disk_by_canonical = await self._reconcile_rows(
                    db, server_id, world_name, datapacks_dir
                )
            installed_by_project = {(row.platform, row.project_id): row for row in valid_rows}

            batch = await self._catalog.resolve_install_batch(
                platform=platform,
                project_id=project_id,
                mc_version=resolved_mc,
                installed_by_project=installed_by_project,
                version_id=version_id,
                cf_api_key=cf_api_key,
            )
            if not batch.plan.can_install or batch.plan.blocked_items:
                raise DatapacksDistributionBlockedError(
                    "CurseForge blocks automated third-party downloads for one or more files."
                )

            existing_primary = installed_by_project.get((platform, batch.plan.primary.project_id))
            for item in batch.files_to_download:
                collision = disk_by_canonical.get(item.filename)
                if collision is not None:
                    if (
                        existing_primary is not None
                        and item.project_id == existing_primary.project_id
                        and collision.canonical_filename == existing_primary.filename
                    ):
                        continue
                    raise DatapacksConflictError(
                        f"A file named '{item.filename}' already exists in datapacks/."
                    )

            allowed_hosts = MODRINTH_CDN_HOSTS if platform == "modrinth" else CURSEFORGE_CDN_HOSTS
            staged_pairs: list[tuple[ResolvedDatapackFile, StagedDownload]] = []
            for file_desc in batch.files_to_download:
                if not file_desc.download_url:
                    raise DatapacksDistributionBlockedError(
                        f"Missing download URL for '{file_desc.name}'."
                    )
                disk_name = file_desc.filename
                if (
                    existing_primary is not None
                    and file_desc.project_id == existing_primary.project_id
                ):
                    old_disk = disk_by_canonical.get(existing_primary.filename)
                    if old_disk is not None and not old_disk.enabled:
                        disk_name = f"{file_desc.filename}.disabled"

                try:
                    downloaded = await download_verified_file(
                        client=self._catalog.http_client,
                        url=file_desc.download_url,
                        allowed_hosts=allowed_hosts,
                        target_dir=datapacks_dir,
                        filename=file_desc.filename,
                        target_disk_filename=disk_name,
                        expected_hashes=file_desc.hashes,
                        max_bytes=self._settings.datapack_max_file_bytes,
                        temp_prefix=".voxelpod-datapack.tmp.",
                        allowed_extensions=(".zip",),
                        verify_datapack_zip=True,
                    )
                except DownloadInsufficientSpaceError as exc:
                    raise DatapacksInsufficientSpaceError(str(exc)) from exc
                except (DownloadSecurityError, ContentDownloadError) as exc:
                    raise DatapacksDownloadFailedError(str(exc)) from exc

                staged.append(downloaded)
                staged_pairs.append((file_desc, downloaded))

            await asyncio.to_thread(commit_staged_downloads, staged)

            if (
                existing_primary is not None
                and batch.plan.primary.filename != existing_primary.filename
            ):
                old_disk = disk_by_canonical.get(existing_primary.filename)
                if old_disk is not None:
                    await asyncio.to_thread(old_disk.path.unlink, missing_ok=True)

            installed_rows: list[ServerDatapack] = []
            async with self._session_factory() as db:
                for file_desc, downloaded in staged_pairs:
                    req_json = json.dumps([dep_pid for dep_pid, _ in file_desc.required_deps])
                    existing_row = await db.scalar(
                        select(ServerDatapack).where(
                            ServerDatapack.server_id == server_id,
                            ServerDatapack.world_name == world_name,
                            ServerDatapack.platform == file_desc.platform,
                            ServerDatapack.project_id == file_desc.project_id,
                        )
                    )
                    if existing_row is not None:
                        existing_row.slug = file_desc.slug
                        existing_row.name = file_desc.name
                        existing_row.author = file_desc.author
                        existing_row.icon_url = file_desc.icon_url
                        existing_row.website_url = file_desc.website_url
                        existing_row.version_id = file_desc.version_id
                        existing_row.version_name = file_desc.version_name
                        existing_row.filename = downloaded.filename
                        existing_row.file_sha256 = downloaded.sha256
                        existing_row.file_sha512 = downloaded.sha512
                        existing_row.file_size_bytes = downloaded.size_bytes
                        existing_row.mc_version = resolved_mc
                        existing_row.required_dependencies_json = req_json
                        installed_rows.append(existing_row)
                    else:
                        new_row = ServerDatapack(
                            id=f"dpk_{secrets.token_hex(6)}",
                            server_id=server_id,
                            world_name=world_name,
                            platform=file_desc.platform,
                            project_id=file_desc.project_id,
                            slug=file_desc.slug,
                            name=file_desc.name,
                            author=file_desc.author,
                            icon_url=file_desc.icon_url,
                            website_url=file_desc.website_url,
                            version_id=file_desc.version_id,
                            version_name=file_desc.version_name,
                            filename=downloaded.filename,
                            file_sha256=downloaded.sha256,
                            file_sha512=downloaded.sha512,
                            file_size_bytes=downloaded.size_bytes,
                            mc_version=resolved_mc,
                            installed_as_dependency=(
                                file_desc.project_id != batch.plan.primary.project_id
                            ),
                            required_dependencies_json=req_json,
                        )
                        db.add(new_row)
                        installed_rows.append(new_row)
                await db.commit()
                for row in installed_rows:
                    await db.refresh(row)

                all_rows, _, final_disk = await self._reconcile_rows(
                    db, server_id, world_name, datapacks_dir
                )
                dependents_map = self._compute_dependents_map(all_rows)

            self._notify_disk_mutated(server_id)
            skipped = [dep.name for dep in batch.plan.dependencies if dep.already_installed]
            out_items: list[InstalledDatapackOut] = []
            for row in installed_rows:
                disk = final_disk.get(row.filename)
                if disk is not None:
                    out_items.append(_to_installed_out(row, disk, dependents_map.get(row.id, [])))
            return DatapackInstallResponse(installed=out_items, skipped_dependencies=skipped)
        except Exception:
            await asyncio.to_thread(cleanup_staged_downloads, staged)
            raise
        finally:
            await self._release_managing_lock(server_id)

    async def check_updates(
        self,
        server: Server,
        *,
        cf_api_key: str | None = None,
    ) -> DatapackUpdateCheckResponse:
        """Manually check for newer compatible versions of managed datapacks."""
        resolved_mc = self._require_resolved_version(server)
        world_name, _world_dir, datapacks_dir, _world_exists = await asyncio.to_thread(
            self._resolve_world_paths,
            server.id,
        )
        async with self._session_factory() as db:
            valid_rows, _, _ = await self._reconcile_rows(db, server.id, world_name, datapacks_dir)

        updates = await self._catalog.check_updates(
            server_id=server.id,
            world_name=world_name,
            mc_version=resolved_mc,
            installed_datapacks=valid_rows,
            cf_api_key=cf_api_key,
        )
        return DatapackUpdateCheckResponse(
            checked_at=datetime.now(UTC),
            world_name=world_name,
            updates=updates,
        )

    async def update_datapack(
        self,
        server_id: str,
        *,
        datapack_id: str,
        version_id: str | None = None,
        cf_api_key: str | None = None,
    ) -> InstalledDatapackOut:
        """Update a single managed datapack (preserving enabled/disabled state)."""
        try:
            clean_dp_id = validate_datapack_record_id(datapack_id)
        except PathSecurityError as exc:
            raise DatapacksNotFoundOnServerError(str(exc)) from exc

        world_name, _world_dir, datapacks_dir, _world_exists = await asyncio.to_thread(
            self._resolve_world_paths,
            server_id,
        )
        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is None:
                raise DatapacksNotFoundOnServerError(f"Server '{server_id}' not found.")
            self._require_stopped_for_mutation(server)
            self._require_resolved_version(server)
            row = await db.scalar(
                select(ServerDatapack).where(
                    ServerDatapack.id == clean_dp_id,
                    ServerDatapack.server_id == server_id,
                    ServerDatapack.world_name == world_name,
                )
            )
            if row is None:
                raise DatapacksNotFoundOnServerError("Datapack not found on this server world.")
            platform: DatapackPlatform = row.platform  # type: ignore[assignment]
            project_id = row.project_id

        result = await self.install_datapack(
            server_id,
            platform=platform,
            project_id=project_id,
            version_id=version_id,
            cf_api_key=cf_api_key,
        )
        updated = next((item for item in result.installed if item.id == clean_dp_id), None)
        if updated is not None:
            return updated
        if result.installed:
            return result.installed[0]

        async with self._session_factory() as db:
            rows, _, disk_by_canonical = await self._reconcile_rows(
                db, server_id, world_name, datapacks_dir
            )
            refreshed = next((r for r in rows if r.id == clean_dp_id), None)
            if refreshed is None or refreshed.filename not in disk_by_canonical:
                raise DatapacksNotFoundOnServerError("Datapack not found after update.")
            deps = self._compute_dependents_map(rows)
            return _to_installed_out(
                refreshed, disk_by_canonical[refreshed.filename], deps.get(refreshed.id, [])
            )

    async def toggle_datapack(
        self,
        server_id: str,
        *,
        datapack_id: str | None = None,
        filename: str | None = None,
        enabled: bool,
        force: bool = False,
    ) -> InstalledDatapackOut:
        """Enable or disable a managed or unmanaged .zip datapack (.zip <-> .zip.disabled)."""
        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is None:
                raise DatapacksNotFoundOnServerError(f"Server '{server_id}' not found.")
            self._require_stopped_for_mutation(server)

        world_name, _world_dir, datapacks_dir, _world_exists = await asyncio.to_thread(
            self._resolve_world_paths,
            server_id,
        )
        await self._acquire_managing_lock(server_id)
        try:
            async with self._session_factory() as db:
                rows, disk_entries, disk_archives = await self._reconcile_rows(
                    db, server_id, world_name, datapacks_dir
                )
                dependents_map = self._compute_dependents_map(rows)

                target_row: ServerDatapack | None = None
                target_disk: _DiskDatapackEntry | None = None
                if datapack_id:
                    try:
                        clean_dp_id = validate_datapack_record_id(datapack_id)
                    except PathSecurityError as exc:
                        raise DatapacksNotFoundOnServerError(str(exc)) from exc
                    target_row = next((r for r in rows if r.id == clean_dp_id), None)
                    if target_row is None:
                        raise DatapacksNotFoundOnServerError("Datapack not found.")
                    target_disk = disk_archives.get(target_row.filename)
                elif filename:
                    clean_input = filename.strip()
                    dir_entry = next(
                        (
                            item
                            for item in disk_entries
                            if item.entry_type == "directory"
                            and item.canonical_filename == clean_input
                        ),
                        None,
                    )
                    if dir_entry is not None:
                        raise DatapacksValidationRequestError(
                            "Directory datapacks cannot be disabled; remove the folder instead."
                        )
                    canonical = (
                        clean_input[: -len(".disabled")]
                        if clean_input.lower().endswith(".disabled")
                        else clean_input
                    )
                    try:
                        sanitize_download_filename(canonical, allowed_extensions=(".zip",))
                    except DownloadSecurityError as exc:
                        raise DatapacksNotFoundOnServerError(str(exc)) from exc
                    target_disk = disk_archives.get(canonical)
                    target_row = next((r for r in rows if r.filename == canonical), None)
                else:
                    raise DatapacksNotFoundOnServerError("Either datapack_id or filename required.")

                if target_disk is None:
                    raise DatapacksNotFoundOnServerError("Datapack file not found on disk.")

                if not enabled and target_row is not None:
                    deps = [
                        d
                        for d in dependents_map.get(target_row.id, [])
                        if (row_d := next((r for r in rows if r.id == d.datapack_id), None))
                        is not None
                        and (disk_d := disk_archives.get(row_d.filename)) is not None
                        and disk_d.enabled
                    ]
                    if deps and not force:
                        raise DatapacksDependentsError(
                            "Other enabled datapacks depend on this datapack.",
                            deps,
                        )

                desired_disk_name = (
                    target_disk.canonical_filename
                    if enabled
                    else f"{target_disk.canonical_filename}.disabled"
                )
                if target_disk.disk_filename != desired_disk_name:
                    dest_path = resolve_within_root(
                        datapacks_dir,
                        desired_disk_name,
                        allow_symlinks=False,
                    )
                    if dest_path.exists():
                        raise DatapacksConflictError(
                            f"Target file '{desired_disk_name}' already exists."
                        )
                    await asyncio.to_thread(os.replace, target_disk.path, dest_path)

                _, _, refreshed_archives = await self._reconcile_rows(
                    db, server_id, world_name, datapacks_dir
                )
                final_disk = refreshed_archives.get(target_disk.canonical_filename)
                if final_disk is None:
                    raise DatapacksNotFoundOnServerError("Datapack missing after toggle.")

                if target_row is not None:
                    return _to_installed_out(
                        target_row,
                        final_disk,
                        dependents_map.get(target_row.id, []),
                    )
                return _to_unmanaged_out(final_disk)
        finally:
            await self._release_managing_lock(server_id)

    async def remove_datapack(
        self,
        server_id: str,
        *,
        datapack_id: str | None = None,
        filename: str | None = None,
        force: bool = False,
    ) -> str:
        """Remove a managed datapack, unmanaged .zip archive, or unmanaged directory."""
        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is None:
                raise DatapacksNotFoundOnServerError(f"Server '{server_id}' not found.")
            self._require_stopped_for_mutation(server)

        world_name, _world_dir, datapacks_dir, _world_exists = await asyncio.to_thread(
            self._resolve_world_paths,
            server_id,
        )
        await self._acquire_managing_lock(server_id)
        try:
            async with self._session_factory() as db:
                rows, disk_entries, disk_archives = await self._reconcile_rows(
                    db, server_id, world_name, datapacks_dir
                )
                dependents_map = self._compute_dependents_map(rows)

                target_row: ServerDatapack | None = None
                target_entry: _DiskDatapackEntry | None = None
                if datapack_id:
                    try:
                        clean_dp_id = validate_datapack_record_id(datapack_id)
                    except PathSecurityError as exc:
                        raise DatapacksNotFoundOnServerError(str(exc)) from exc
                    target_row = next((r for r in rows if r.id == clean_dp_id), None)
                    if target_row is None:
                        raise DatapacksNotFoundOnServerError("Datapack not found.")
                    target_entry = disk_archives.get(target_row.filename)
                elif filename:
                    clean_input = filename.strip()
                    dir_entry = next(
                        (
                            item
                            for item in disk_entries
                            if item.entry_type == "directory"
                            and item.canonical_filename == clean_input
                        ),
                        None,
                    )
                    if dir_entry is not None:
                        target_entry = dir_entry
                    else:
                        canonical = (
                            clean_input[: -len(".disabled")]
                            if clean_input.lower().endswith(".disabled")
                            else clean_input
                        )
                        try:
                            sanitize_download_filename(canonical, allowed_extensions=(".zip",))
                        except DownloadSecurityError as exc:
                            raise DatapacksNotFoundOnServerError(str(exc)) from exc
                        target_entry = disk_archives.get(canonical)
                        target_row = next((r for r in rows if r.filename == canonical), None)
                else:
                    raise DatapacksNotFoundOnServerError("Either datapack_id or filename required.")

                if target_row is not None:
                    deps = dependents_map.get(target_row.id, [])
                    if deps and not force:
                        raise DatapacksDependentsError(
                            "Other managed datapacks depend on this datapack.",
                            deps,
                        )

                label = (
                    target_row.name
                    if target_row is not None
                    else (target_entry.canonical_filename if target_entry else "unknown")
                )
                if target_entry is not None:
                    if target_entry.entry_type == "directory":
                        await asyncio.to_thread(
                            safe_remove_tree,
                            datapacks_dir,
                            target_entry.disk_filename,
                        )
                    else:
                        await asyncio.to_thread(target_entry.path.unlink, missing_ok=True)
                elif target_row is None:
                    raise DatapacksNotFoundOnServerError("Datapack file not found on disk.")

                if target_row is not None:
                    await db.delete(target_row)
                    await db.commit()

            self._notify_disk_mutated(server_id)
            return label
        finally:
            await self._release_managing_lock(server_id)
