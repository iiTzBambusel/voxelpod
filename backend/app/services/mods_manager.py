"""Per-server mod orchestration: eligibility, disk reconciliation, and atomic operations."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.models.mod import ServerMod
from app.models.server import Server
from app.schemas.files import ReadOnlyReason
from app.schemas.mods import (
    InstalledModOut,
    ModDependentRef,
    ModDetailResponse,
    ModIneligibleReason,
    ModInstallResponse,
    ModPlanResponse,
    ModPlatform,
    ModSearchResponse,
    ModSort,
    ModUpdateCheckResponse,
    ServerModsListResponse,
)
from app.security.downloads import (
    CURSEFORGE_CDN_HOSTS,
    MODRINTH_CDN_HOSTS,
    DownloadInsufficientSpaceError,
    DownloadSecurityError,
    sanitize_download_filename,
)
from app.security.paths import PathSecurityError, resolve_within_root, validate_mod_record_id
from app.services.content_downloader import (
    ContentDownloadError,
    StagedDownload,
    cleanup_staged_downloads,
    commit_staged_downloads,
    download_verified_file,
)
from app.services.mods_catalog import (
    ModsCatalogService,
    ResolvedModFile,
)

MODLOADER_TYPES: dict[str, str] = {
    "FABRIC": "fabric",
    "NEOFORGE": "neoforge",
    "FORGE": "forge",
}

StateChangeCallback = Callable[[str, dict[str, Any]], Awaitable[None]]
DiskMutatedCallback = Callable[[str], None]


class ModsManagerError(RuntimeError):
    """Base error for mod management operations."""


class ModsIneligibleError(ModsManagerError):
    """Raised when a server is not an eligible modloader server."""


class ModsVersionUnresolvedError(ModsManagerError):
    """Raised when a server's Minecraft version is unresolved Latest."""


class ModsServerBusyError(ModsManagerError):
    """Raised when another server operation is active."""


class ModsServerMustBeStoppedError(ModsManagerError):
    """Raised when attempting to modify mods while the server is running."""


class ModsConflictError(ModsManagerError):
    """Raised on filename collision or invalid state transition."""


class ModsDependentsError(ModsManagerError):
    """Raised when disabling or removing a mod still required by other managed mods."""

    def __init__(self, message: str, dependents: list[ModDependentRef]) -> None:
        super().__init__(message)
        self.dependents = dependents


class ModsNotFoundOnServerError(ModsManagerError):
    """Raised when a requested mod or unmanaged file does not exist on the server."""


class ModsDistributionBlockedError(ModsManagerError):
    """Raised when CurseForge third-party distribution is blocked for an item."""


class ModsInsufficientSpaceError(ModsManagerError):
    """Raised when disk space is insufficient for mod downloads."""


class ModsDownloadFailedError(ModsManagerError):
    """Raised when downloading or verifying a mod file fails."""


@dataclass(frozen=True, slots=True)
class _DiskModFile:
    canonical_filename: str
    disk_filename: str
    enabled: bool
    size_bytes: int
    modified_at: datetime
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


def _scan_mods_dir(mods_dir: Path) -> list[_DiskModFile]:
    if not mods_dir.exists() or not mods_dir.is_dir() or mods_dir.is_symlink():
        return []

    entries: list[_DiskModFile] = []
    for entry in mods_dir.iterdir():
        if entry.is_symlink():
            continue
        name = entry.name
        if name.startswith(".") or not entry.is_file():
            continue
        lowered = name.lower()
        if lowered.endswith(".jar"):
            canonical = name
            enabled = True
        elif lowered.endswith(".jar.disabled"):
            canonical = name[: -len(".disabled")]
            enabled = False
        else:
            continue
        try:
            sanitize_download_filename(canonical, allowed_extensions=(".jar",))
        except DownloadSecurityError:
            continue
        stat_res = entry.stat()
        entries.append(
            _DiskModFile(
                canonical_filename=canonical,
                disk_filename=name,
                enabled=enabled,
                size_bytes=stat_res.st_size,
                modified_at=datetime.fromtimestamp(stat_res.st_mtime, tz=UTC),
                path=entry,
            )
        )
    return entries


def _parse_required_deps(raw_json: str | None) -> list[dict[str, str]]:
    if not raw_json:
        return []
    try:
        loaded = json.loads(raw_json)
    except (ValueError, TypeError):
        return []
    if not isinstance(loaded, list):
        return []
    result: list[dict[str, str]] = []
    for item in loaded:
        if isinstance(item, dict) and item.get("platform") and item.get("project_id"):
            result.append(
                {
                    "platform": str(item["platform"]),
                    "project_id": str(item["project_id"]),
                    "name": str(item.get("name") or item["project_id"]),
                }
            )
    return result


def _status_payload(server: Server) -> dict[str, Any]:
    return {
        "type": "status",
        "server_id": server.id,
        "container_id": server.container_id,
        "runtime_state": server.runtime_state,
        "runtime_health": server.runtime_health,
        "last_exit_code": server.last_exit_code,
        "last_error": server.last_error,
        "active_operation": server.active_operation,
        "detected_mc_version": server.detected_mc_version,
        "jvm_flags_preset": server.jvm_flags_preset,
        "use_aikar_flags": server.use_aikar_flags,
        "pre_upgrade_backup_failed": server.pre_upgrade_backup_failed,
        "last_oom_killed": server.last_oom_killed,
        "last_crash_cause": server.last_crash_cause,
        "last_crash_at": server.last_crash_at.isoformat() if server.last_crash_at else None,
    }


def _evaluate_eligibility(
    server: Server,
) -> tuple[bool, ModIneligibleReason | None, str | None, str | None, bool]:
    if server.modpack_platform is not None:
        return False, "modpack_managed", None, None, False
    loader = MODLOADER_TYPES.get(server.mc_type.upper())
    if loader is None:
        return False, "not_modloader", None, None, False
    configured = server.mc_version.strip()
    if configured.upper() == "LATEST":
        resolved = server.detected_mc_version.strip() if server.detected_mc_version else None
        return True, None, loader, resolved, resolved is None
    return True, None, loader, configured, False


def _resolve_read_only(server: Server) -> tuple[bool, ReadOnlyReason | None]:
    if server.active_operation != "none":
        return True, "server_busy"
    if server.runtime_state not in ("stopped", "crashed"):
        return True, "server_running"
    return False, None


class ModsManager:
    """Coordinates per-server mod listing, reconciliation, installs, updates, and removals."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        catalog: ModsCatalogService,
        settings: Settings,
        on_state_change: StateChangeCallback | None = None,
        on_disk_mutated: DiskMutatedCallback | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._catalog = catalog
        self._settings = settings
        self._on_state_change = on_state_change
        self._on_disk_mutated = on_disk_mutated

    def _mods_dir(self, server_id: str) -> Path:
        servers_root = self._settings.data_dir.resolve() / "servers"
        return resolve_within_root(servers_root, server_id, "mods", allow_symlinks=False)

    def _notify_disk_mutated(self, server_id: str) -> None:
        if self._on_disk_mutated is not None:
            self._on_disk_mutated(server_id)

    async def _acquire_managing_lock(self, server_id: str) -> Server:
        now = datetime.now(UTC)
        async with self._session_factory() as db:
            stmt = (
                update(Server)
                .where(Server.id == server_id, Server.active_operation == "none")
                .values(active_operation="managing_mods", operation_started_at=now)
            )
            result = await db.execute(stmt)
            await db.commit()
            if (result.rowcount or 0) == 0:  # type: ignore[attr-defined]
                existing = await db.get(Server, server_id)
                if existing is None:
                    raise ModsNotFoundOnServerError(f"Server '{server_id}' not found.")
                raise ModsServerBusyError(
                    f"Server '{server_id}' is busy with operation '{existing.active_operation}'."
                )
            locked = await db.get(Server, server_id)
            if locked is None:
                raise ModsNotFoundOnServerError(f"Server '{server_id}' not found.")
            payload = _status_payload(locked)
        if self._on_state_change is not None:
            await self._on_state_change(server_id, payload)
        return locked

    async def _release_managing_lock(self, server_id: str) -> None:
        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is None:
                return
            if server.active_operation == "managing_mods":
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
    ) -> tuple[list[ServerMod], list[_DiskModFile], dict[str, _DiskModFile]]:
        mods_dir = self._mods_dir(server_id)
        disk_files = await asyncio.to_thread(_scan_mods_dir, mods_dir)
        disk_by_canonical = {item.canonical_filename: item for item in disk_files}

        rows = list(
            (
                await db.execute(
                    select(ServerMod)
                    .where(ServerMod.server_id == server_id)
                    .order_by(ServerMod.name)
                )
            )
            .scalars()
            .all()
        )
        valid_rows: list[ServerMod] = []
        changed = False
        for row in rows:
            disk_item = disk_by_canonical.get(row.filename)
            if disk_item is None or disk_item.size_bytes != row.file_size_bytes:
                await db.delete(row)
                changed = True
                continue
            actual_sha256 = await asyncio.to_thread(_sha256_file, disk_item.path)
            if actual_sha256 != row.file_sha256:
                await db.delete(row)
                changed = True
                continue
            valid_rows.append(row)

        if changed:
            await db.commit()

        return valid_rows, disk_files, disk_by_canonical

    def _build_installed_out(
        self,
        valid_rows: list[ServerMod],
        disk_files: list[_DiskModFile],
        disk_by_canonical: dict[str, _DiskModFile],
    ) -> list[InstalledModOut]:
        dependents_map: dict[tuple[str, str], list[ModDependentRef]] = {}
        for row in valid_rows:
            for dep in _parse_required_deps(row.required_dependencies_json):
                key = (dep["platform"], dep["project_id"])
                dependents_map.setdefault(key, []).append(
                    ModDependentRef(
                        mod_id=row.id,
                        name=row.name,
                        platform=row.platform,  # type: ignore[arg-type]
                        project_id=row.project_id,
                    )
                )

        managed_filenames = {row.filename for row in valid_rows}
        items: list[InstalledModOut] = []
        for row in valid_rows:
            disk_item = disk_by_canonical[row.filename]
            items.append(
                InstalledModOut(
                    kind="managed",
                    id=row.id,
                    filename=row.filename,
                    disk_filename=disk_item.disk_filename,
                    enabled=disk_item.enabled,
                    file_size_bytes=row.file_size_bytes,
                    modified_at=disk_item.modified_at,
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
                    loader=row.loader,
                    installed_as_dependency=row.installed_as_dependency,
                    installed_at=row.installed_at,
                    updated_at=row.updated_at,
                    dependents=dependents_map.get((row.platform, row.project_id), []),
                )
            )

        for disk_item in sorted(disk_files, key=lambda d: d.canonical_filename.lower()):
            if disk_item.canonical_filename in managed_filenames:
                continue
            items.append(
                InstalledModOut(
                    kind="unmanaged",
                    id=None,
                    filename=disk_item.canonical_filename,
                    disk_filename=disk_item.disk_filename,
                    enabled=disk_item.enabled,
                    file_size_bytes=disk_item.size_bytes,
                    modified_at=disk_item.modified_at,
                    name=disk_item.canonical_filename,
                    dependents=[],
                )
            )
        return items

    async def list_mods(
        self,
        server: Server,
        *,
        curseforge_configured: bool,
    ) -> ServerModsListResponse:
        """Reconcile and list managed + unmanaged mods for a server."""
        (
            eligible,
            ineligible_reason,
            loader,
            resolved_mc,
            version_unresolved,
        ) = _evaluate_eligibility(server)
        read_only, read_only_reason = _resolve_read_only(server)

        if not eligible:
            return ServerModsListResponse(
                server_id=server.id,
                eligible=False,
                ineligible_reason=ineligible_reason,
                loader=None,
                configured_mc_version=server.mc_version,
                resolved_mc_version=None,
                version_unresolved=False,
                read_only=read_only,
                read_only_reason=read_only_reason,
                curseforge_configured=curseforge_configured,
                mods=[],
            )

        async with self._session_factory() as db:
            valid_rows, disk_files, disk_by_canonical = await self._reconcile_rows(db, server.id)
        mods = self._build_installed_out(valid_rows, disk_files, disk_by_canonical)

        return ServerModsListResponse(
            server_id=server.id,
            eligible=True,
            ineligible_reason=None,
            loader=loader,
            configured_mc_version=server.mc_version,
            resolved_mc_version=resolved_mc,
            version_unresolved=version_unresolved,
            read_only=read_only,
            read_only_reason=read_only_reason,
            curseforge_configured=curseforge_configured,
            mods=mods,
        )

    def _require_eligible(self, server: Server) -> str:
        eligible, reason, loader, _resolved_mc, _unresolved = _evaluate_eligibility(server)
        if not eligible or loader is None:
            raise ModsIneligibleError(
                "Mods are only supported on Fabric, NeoForge, and Forge servers without a modpack."
                if reason in ("modpack_managed", "not_modloader")
                else "Server is not eligible for mod management."
            )
        return loader

    def _require_eligible_and_resolved(self, server: Server) -> tuple[str, str]:
        eligible, reason, loader, resolved_mc, version_unresolved = _evaluate_eligibility(server)
        if not eligible or loader is None:
            raise ModsIneligibleError(
                "Mods are only supported on Fabric, NeoForge, and Forge servers without a modpack."
                if reason == "modpack_managed" or reason == "not_modloader"
                else "Server is not eligible for mod management."
            )
        if version_unresolved or not resolved_mc:
            raise ModsVersionUnresolvedError(
                "Resolve the server's Minecraft version first by starting it once "
                "or selecting a fixed version."
            )
        return loader, resolved_mc

    def _require_stopped(self, server: Server) -> None:
        if server.active_operation != "none":
            raise ModsServerBusyError(
                f"Server is busy ({server.active_operation}). Wait until the operation finishes."
            )
        if server.runtime_state not in ("stopped", "crashed"):
            raise ModsServerMustBeStoppedError(
                "Mods can only be modified while the server is stopped or crashed."
            )

    async def search_for_server(
        self,
        server: Server,
        *,
        platform: ModPlatform,
        query: str,
        sort: ModSort,
        include_client_only: bool,
        page: int,
        page_size: int,
        cf_api_key: str | None,
    ) -> ModSearchResponse:
        """Search platform mods filtered to the server's loader and Minecraft version."""
        loader, mc_version = self._require_eligible_and_resolved(server)
        if platform == "curseforge" and not cf_api_key:
            return ModSearchResponse(
                platform="curseforge",
                items=[],
                total=0,
                page=page,
                page_size=page_size,
                total_pages=1,
                curseforge_configured=False,
                client_side_filter_best_effort=True,
            )

        res = await self._catalog.search(
            platform=platform,
            mc_version=mc_version,
            loader=loader,
            query=query,
            sort=sort,
            include_client_only=include_client_only,
            page=page,
            page_size=page_size,
            cf_api_key=cf_api_key,
        )
        async with self._session_factory() as db:
            valid_rows, _disk, _by_name = await self._reconcile_rows(db, server.id)
        installed_map = {(r.platform, r.project_id): r for r in valid_rows}
        annotated_items = []
        for item in res.items:
            match = installed_map.get((item.platform, item.project_id))
            annotated_items.append(
                item.model_copy(
                    update={
                        "installed": match is not None,
                        "installed_version_name": match.version_name if match else None,
                    }
                )
            )
        return res.model_copy(update={"items": annotated_items})

    async def get_detail_for_server(
        self,
        server: Server,
        *,
        platform: ModPlatform,
        project_id: str,
        cf_api_key: str | None,
    ) -> ModDetailResponse:
        """Fetch compatible versions for a mod on this server."""
        loader, mc_version = self._require_eligible_and_resolved(server)
        return await self._catalog.get_detail(
            platform=platform,
            project_id=project_id,
            mc_version=mc_version,
            loader=loader,
            cf_api_key=cf_api_key,
        )

    async def plan_install(
        self,
        server: Server,
        *,
        platform: ModPlatform,
        project_id: str,
        version_id: str | None,
        cf_api_key: str | None,
    ) -> ModPlanResponse:
        """Resolve an install/update dependency plan without mutating disk or DB."""
        loader, mc_version = self._require_eligible_and_resolved(server)
        async with self._session_factory() as db:
            valid_rows, _disk, _by_name = await self._reconcile_rows(db, server.id)
        installed_by_key = {(r.platform, r.project_id): r for r in valid_rows}
        batch = await self._catalog.resolve_install_plan(
            platform=platform,
            project_id=project_id,
            version_id=version_id,
            mc_version=mc_version,
            loader=loader,
            installed_by_key=installed_by_key,
            cf_api_key=cf_api_key,
        )
        return batch.plan

    async def _download_batch(
        self,
        *,
        mods_dir: Path,
        files_to_download: Sequence[ResolvedModFile],
        target_disk_names: dict[str, str] | None = None,
    ) -> list[StagedDownload]:
        staged: list[StagedDownload] = []
        try:
            for item in files_to_download:
                if not item.download_allowed or not item.download_url:
                    raise ModsDistributionBlockedError(
                        f"Mod '{item.name}' does not allow automated third-party downloads."
                    )
                allowed_hosts = (
                    MODRINTH_CDN_HOSTS if item.platform == "modrinth" else CURSEFORGE_CDN_HOSTS
                )
                dl = await download_verified_file(
                    client=self._catalog.http_client,
                    url=item.download_url,
                    allowed_hosts=allowed_hosts,
                    target_dir=mods_dir,
                    filename=item.filename,
                    expected_hashes=item.hashes,
                    max_bytes=self._settings.mod_max_file_bytes,
                    temp_prefix=".voxelpod-mod.tmp.",
                    target_disk_filename=(
                        target_disk_names.get(item.project_id) if target_disk_names else None
                    ),
                )
                staged.append(dl)
            return staged
        except DownloadInsufficientSpaceError as exc:
            await asyncio.to_thread(cleanup_staged_downloads, staged)
            raise ModsInsufficientSpaceError(str(exc)) from exc
        except (DownloadSecurityError, ContentDownloadError) as exc:
            await asyncio.to_thread(cleanup_staged_downloads, staged)
            raise ModsDownloadFailedError(str(exc)) from exc
        except Exception:
            await asyncio.to_thread(cleanup_staged_downloads, staged)
            raise

    async def install_mod(
        self,
        server: Server,
        *,
        platform: ModPlatform,
        project_id: str,
        version_id: str | None,
        cf_api_key: str | None,
    ) -> ModInstallResponse:
        """Install a mod and all missing required dependencies atomically."""
        loader, mc_version = self._require_eligible_and_resolved(server)
        self._require_stopped(server)

        locked_server = await self._acquire_managing_lock(server.id)
        try:
            self._require_stopped_locked(locked_server)
            async with self._session_factory() as db:
                valid_rows, disk_files, _by_name = await self._reconcile_rows(db, server.id)

            installed_by_key = {(r.platform, r.project_id): r for r in valid_rows}
            batch = await self._catalog.resolve_install_plan(
                platform=platform,
                project_id=project_id,
                version_id=version_id,
                mc_version=mc_version,
                loader=loader,
                installed_by_key=installed_by_key,
                cf_api_key=cf_api_key,
            )
            if not batch.plan.can_install or batch.plan.blocked_items:
                blocked_names = ", ".join(b.name for b in batch.plan.blocked_items)
                raise ModsDistributionBlockedError(
                    f"Third-party distribution is blocked on CurseForge for: {blocked_names}."
                )

            existing_filenames = {d.canonical_filename for d in disk_files}
            managed_filenames = {r.filename for r in valid_rows}
            for item in batch.files_to_download:
                existing_mod = installed_by_key.get((item.platform, item.project_id))
                if item.filename in existing_filenames and (
                    existing_mod is None or existing_mod.filename != item.filename
                ):
                    raise ModsConflictError(
                        f"A mod file named '{item.filename}' already exists in mods/."
                    )

            mods_dir = self._mods_dir(server.id)
            staged = await self._download_batch(
                mods_dir=mods_dir,
                files_to_download=batch.files_to_download,
            )
            try:
                await asyncio.to_thread(commit_staged_downloads, staged)
            except Exception as exc:
                await asyncio.to_thread(cleanup_staged_downloads, staged)
                raise ModsDownloadFailedError(f"Failed to place mod files: {exc}") from exc

            # Remove old file if an already-managed primary mod changed its filename
            old_primary = installed_by_key.get((platform, batch.plan.primary.project_id))
            if old_primary is not None and old_primary.filename != batch.plan.primary.filename:
                old_disk = next(
                    (d for d in disk_files if d.canonical_filename == old_primary.filename),
                    None,
                )
                if old_disk is not None and old_disk.canonical_filename in managed_filenames:
                    await asyncio.to_thread(old_disk.path.unlink, missing_ok=True)

            staged_by_name = {s.filename: s for s in staged}
            dep_name_map = {d.project_id: d.name for d in batch.plan.dependencies}
            primary_id = batch.plan.primary.project_id

            async with self._session_factory() as db:
                for item in batch.files_to_download:
                    dl = staged_by_name[item.filename]
                    req_refs = [
                        {
                            "platform": item.platform,
                            "project_id": dep_pid,
                            "name": dep_name_map.get(dep_pid, dep_pid),
                        }
                        for dep_pid, _dep_vid in item.required_deps
                    ]
                    existing_row = (
                        await db.execute(
                            select(ServerMod).where(
                                ServerMod.server_id == server.id,
                                ServerMod.platform == item.platform,
                                ServerMod.project_id == item.project_id,
                            )
                        )
                    ).scalar_one_or_none()

                    if existing_row is not None:
                        existing_row.slug = item.slug
                        existing_row.name = item.name
                        existing_row.author = item.author
                        existing_row.icon_url = item.icon_url
                        existing_row.website_url = item.website_url
                        existing_row.version_id = item.version_id
                        existing_row.version_name = item.version_name
                        existing_row.filename = dl.filename
                        existing_row.file_sha256 = dl.sha256
                        existing_row.file_sha512 = dl.sha512
                        existing_row.file_size_bytes = dl.size_bytes
                        existing_row.mc_version = mc_version
                        existing_row.loader = loader
                        existing_row.required_dependencies_json = json.dumps(req_refs)
                    else:
                        db.add(
                            ServerMod(
                                id=f"mod_{secrets.token_hex(6)}",
                                server_id=server.id,
                                platform=item.platform,
                                project_id=item.project_id,
                                slug=item.slug,
                                name=item.name,
                                author=item.author,
                                icon_url=item.icon_url,
                                website_url=item.website_url,
                                version_id=item.version_id,
                                version_name=item.version_name,
                                filename=dl.filename,
                                file_sha256=dl.sha256,
                                file_sha512=dl.sha512,
                                file_size_bytes=dl.size_bytes,
                                mc_version=mc_version,
                                loader=loader,
                                installed_as_dependency=item.project_id != primary_id,
                                required_dependencies_json=json.dumps(req_refs),
                            )
                        )
                await db.commit()
                valid_after, disk_after, by_name_after = await self._reconcile_rows(db, server.id)

            self._notify_disk_mutated(server.id)
            all_outs = self._build_installed_out(valid_after, disk_after, by_name_after)
            installed_keys = {(f.platform, f.project_id) for f in batch.files_to_download}
            installed_outs = [
                out
                for out in all_outs
                if out.kind == "managed" and (out.platform, out.project_id) in installed_keys
            ]
            skipped = [d.name for d in batch.plan.dependencies if d.already_installed]
            return ModInstallResponse(installed=installed_outs, skipped_dependencies=skipped)
        finally:
            await self._release_managing_lock(server.id)

    def _require_stopped_locked(self, server: Server) -> None:
        if server.runtime_state not in ("stopped", "crashed"):
            raise ModsServerMustBeStoppedError(
                "Mods can only be modified while the server is stopped or crashed."
            )

    async def check_updates(
        self,
        server: Server,
        *,
        cf_api_key: str | None,
    ) -> ModUpdateCheckResponse:
        """Check for available updates across all managed mods of the server."""
        loader, mc_version = self._require_eligible_and_resolved(server)
        async with self._session_factory() as db:
            valid_rows, _disk, _by_name = await self._reconcile_rows(db, server.id)

        updates, warnings = await self._catalog.check_updates(
            server_id=server.id,
            mods=valid_rows,
            mc_version=mc_version,
            loader=loader,
            cf_api_key=cf_api_key,
        )
        return ModUpdateCheckResponse(
            checked_at=datetime.now(UTC),
            checked_count=len(valid_rows),
            updates=updates,
            warnings=warnings,
        )

    async def update_mod(
        self,
        server: Server,
        *,
        mod_id: str,
        version_id: str | None,
        cf_api_key: str | None,
    ) -> InstalledModOut:
        """Update a single managed mod (and new required deps) preserving enabled state."""
        try:
            clean_mod_id = validate_mod_record_id(mod_id)
        except PathSecurityError as exc:
            raise ModsNotFoundOnServerError("Mod not found.") from exc

        loader, mc_version = self._require_eligible_and_resolved(server)
        self._require_stopped(server)

        locked_server = await self._acquire_managing_lock(server.id)
        try:
            self._require_stopped_locked(locked_server)
            async with self._session_factory() as db:
                valid_rows, disk_files, disk_by_canonical = await self._reconcile_rows(
                    db, server.id
                )

            target_row = next((r for r in valid_rows if r.id == clean_mod_id), None)
            if target_row is None:
                raise ModsNotFoundOnServerError(f"Managed mod '{clean_mod_id}' not found.")

            old_disk = disk_by_canonical[target_row.filename]
            was_enabled = old_disk.enabled

            installed_by_key = {(r.platform, r.project_id): r for r in valid_rows}
            batch = await self._catalog.resolve_install_plan(
                platform=target_row.platform,  # type: ignore[arg-type]
                project_id=target_row.project_id,
                version_id=version_id,
                mc_version=mc_version,
                loader=loader,
                installed_by_key=installed_by_key,
                cf_api_key=cf_api_key,
            )
            if not batch.plan.can_install or batch.plan.blocked_items:
                blocked_names = ", ".join(b.name for b in batch.plan.blocked_items)
                raise ModsDistributionBlockedError(
                    f"Third-party distribution is blocked on CurseForge for: {blocked_names}."
                )
            if not batch.files_to_download:
                # Already on the requested version
                all_outs = self._build_installed_out(valid_rows, disk_files, disk_by_canonical)
                current_out = next((o for o in all_outs if o.id == clean_mod_id), None)
                if current_out is None:
                    raise ModsNotFoundOnServerError(f"Managed mod '{clean_mod_id}' not found.")
                return current_out

            existing_filenames = {d.canonical_filename for d in disk_files}
            for item in batch.files_to_download:
                if item.project_id != target_row.project_id and item.filename in existing_filenames:
                    raise ModsConflictError(
                        f"A mod file named '{item.filename}' already exists in mods/."
                    )
                if (
                    item.project_id == target_row.project_id
                    and item.filename != target_row.filename
                    and item.filename in existing_filenames
                ):
                    raise ModsConflictError(
                        f"A mod file named '{item.filename}' already exists in mods/."
                    )

            target_disk_names: dict[str, str] = {}
            if not was_enabled:
                target_disk_names[target_row.project_id] = f"{batch.plan.primary.filename}.disabled"

            mods_dir = self._mods_dir(server.id)
            staged = await self._download_batch(
                mods_dir=mods_dir,
                files_to_download=batch.files_to_download,
                target_disk_names=target_disk_names,
            )
            try:
                await asyncio.to_thread(commit_staged_downloads, staged)
            except Exception as exc:
                await asyncio.to_thread(cleanup_staged_downloads, staged)
                raise ModsDownloadFailedError(f"Failed to place updated mod files: {exc}") from exc

            new_primary_disk_name = target_disk_names.get(
                target_row.project_id,
                batch.plan.primary.filename,
            )
            if old_disk.disk_filename != new_primary_disk_name:
                await asyncio.to_thread(old_disk.path.unlink, missing_ok=True)

            staged_by_name = {s.filename: s for s in staged}
            dep_name_map = {d.project_id: d.name for d in batch.plan.dependencies}

            async with self._session_factory() as db:
                for item in batch.files_to_download:
                    dl = staged_by_name[item.filename]
                    req_refs = [
                        {
                            "platform": item.platform,
                            "project_id": dep_pid,
                            "name": dep_name_map.get(dep_pid, dep_pid),
                        }
                        for dep_pid, _dep_vid in item.required_deps
                    ]
                    if item.project_id == target_row.project_id:
                        row = await db.get(ServerMod, target_row.id)
                        if row is not None:
                            row.slug = item.slug
                            row.name = item.name
                            row.author = item.author
                            row.icon_url = item.icon_url
                            row.website_url = item.website_url
                            row.version_id = item.version_id
                            row.version_name = item.version_name
                            row.filename = dl.filename
                            row.file_sha256 = dl.sha256
                            row.file_sha512 = dl.sha512
                            row.file_size_bytes = dl.size_bytes
                            row.mc_version = mc_version
                            row.loader = loader
                            row.required_dependencies_json = json.dumps(req_refs)
                    else:
                        db.add(
                            ServerMod(
                                id=f"mod_{secrets.token_hex(6)}",
                                server_id=server.id,
                                platform=item.platform,
                                project_id=item.project_id,
                                slug=item.slug,
                                name=item.name,
                                author=item.author,
                                icon_url=item.icon_url,
                                website_url=item.website_url,
                                version_id=item.version_id,
                                version_name=item.version_name,
                                filename=dl.filename,
                                file_sha256=dl.sha256,
                                file_sha512=dl.sha512,
                                file_size_bytes=dl.size_bytes,
                                mc_version=mc_version,
                                loader=loader,
                                installed_as_dependency=True,
                                required_dependencies_json=json.dumps(req_refs),
                            )
                        )
                await db.commit()
                valid_after, disk_after, by_name_after = await self._reconcile_rows(db, server.id)

            self._notify_disk_mutated(server.id)
            all_outs = self._build_installed_out(valid_after, disk_after, by_name_after)
            updated_out = next((o for o in all_outs if o.id == clean_mod_id), None)
            if updated_out is None:
                raise ModsNotFoundOnServerError(f"Managed mod '{clean_mod_id}' not found.")
            return updated_out
        finally:
            await self._release_managing_lock(server.id)

    async def toggle_mod(
        self,
        server: Server,
        *,
        mod_id: str | None,
        filename: str | None,
        enabled: bool,
        force: bool,
    ) -> InstalledModOut:
        """Enable or disable a managed or unmanaged mod (.jar <-> .jar.disabled)."""
        self._require_eligible(server)
        if not mod_id and not filename:
            raise ModsNotFoundOnServerError("Either mod_id or filename must be provided.")
        self._require_stopped(server)

        async with self._session_factory() as db:
            valid_rows, disk_files, disk_by_canonical = await self._reconcile_rows(db, server.id)

        target_row: ServerMod | None = None
        if mod_id:
            try:
                clean_mod_id = validate_mod_record_id(mod_id)
            except PathSecurityError as exc:
                raise ModsNotFoundOnServerError("Mod not found.") from exc
            target_row = next((r for r in valid_rows if r.id == clean_mod_id), None)
            if target_row is None:
                raise ModsNotFoundOnServerError(f"Managed mod '{clean_mod_id}' not found.")
            canonical = target_row.filename
        elif filename is not None:
            raw_canonical = (
                filename[: -len(".disabled")]
                if filename.lower().endswith(".jar.disabled")
                else filename
            )
            try:
                canonical = sanitize_download_filename(raw_canonical, allowed_extensions=(".jar",))
            except DownloadSecurityError as exc:
                raise ModsNotFoundOnServerError("Invalid mod filename.") from exc
            target_row = next((r for r in valid_rows if r.filename == canonical), None)

        disk_item = disk_by_canonical.get(canonical)
        if disk_item is None:
            raise ModsNotFoundOnServerError(f"Mod file '{canonical}' not found in mods/.")

        if target_row is not None and not enabled and not force:
            active_dependents: list[ModDependentRef] = []
            for other in valid_rows:
                if other.id == target_row.id:
                    continue
                other_disk = disk_by_canonical.get(other.filename)
                if other_disk is None or not other_disk.enabled:
                    continue
                deps = _parse_required_deps(other.required_dependencies_json)
                if any(
                    d["platform"] == target_row.platform
                    and d["project_id"] == target_row.project_id
                    for d in deps
                ):
                    active_dependents.append(
                        ModDependentRef(
                            mod_id=other.id,
                            name=other.name,
                            platform=other.platform,  # type: ignore[arg-type]
                            project_id=other.project_id,
                        )
                    )
            if active_dependents:
                raise ModsDependentsError(
                    f"Mod '{target_row.name}' is still required by active mods.",
                    active_dependents,
                )

        mods_dir = self._mods_dir(server.id)
        desired_name = canonical if enabled else f"{canonical}.disabled"
        if disk_item.disk_filename != desired_name:
            target_path = resolve_within_root(mods_dir, desired_name, allow_symlinks=False)
            if target_path.exists():
                raise ModsConflictError(f"Target file '{desired_name}' already exists.")
            await asyncio.to_thread(os.replace, disk_item.path, target_path)

        async with self._session_factory() as db:
            valid_after, disk_after, by_name_after = await self._reconcile_rows(db, server.id)
        all_outs = self._build_installed_out(valid_after, disk_after, by_name_after)
        result = next((o for o in all_outs if o.filename == canonical), None)
        if result is None:
            raise ModsNotFoundOnServerError(f"Mod file '{canonical}' not found in mods/.")
        return result

    async def remove_mod(
        self,
        server: Server,
        *,
        mod_id: str | None,
        filename: str | None,
        force: bool,
    ) -> str:
        """Remove a managed or unmanaged mod file (and DB metadata if managed)."""
        self._require_eligible(server)
        if not mod_id and not filename:
            raise ModsNotFoundOnServerError("Either mod_id or filename must be provided.")
        self._require_stopped(server)

        async with self._session_factory() as db:
            valid_rows, _disk_files, disk_by_canonical = await self._reconcile_rows(db, server.id)

            target_row: ServerMod | None = None
            if mod_id:
                try:
                    clean_mod_id = validate_mod_record_id(mod_id)
                except PathSecurityError as exc:
                    raise ModsNotFoundOnServerError("Mod not found.") from exc
                target_row = next((r for r in valid_rows if r.id == clean_mod_id), None)
                if target_row is None:
                    raise ModsNotFoundOnServerError(f"Managed mod '{clean_mod_id}' not found.")
                canonical = target_row.filename
            elif filename is not None:
                raw_canonical = (
                    filename[: -len(".disabled")]
                    if filename.lower().endswith(".jar.disabled")
                    else filename
                )
                try:
                    canonical = sanitize_download_filename(
                        raw_canonical, allowed_extensions=(".jar",)
                    )
                except DownloadSecurityError as exc:
                    raise ModsNotFoundOnServerError("Invalid mod filename.") from exc
                target_row = next((r for r in valid_rows if r.filename == canonical), None)

            disk_item = disk_by_canonical.get(canonical)
            if disk_item is None:
                raise ModsNotFoundOnServerError(f"Mod file '{canonical}' not found in mods/.")

            if target_row is not None and not force:
                dependents: list[ModDependentRef] = []
                for other in valid_rows:
                    if other.id == target_row.id:
                        continue
                    deps = _parse_required_deps(other.required_dependencies_json)
                    if any(
                        d["platform"] == target_row.platform
                        and d["project_id"] == target_row.project_id
                        for d in deps
                    ):
                        dependents.append(
                            ModDependentRef(
                                mod_id=other.id,
                                name=other.name,
                                platform=other.platform,  # type: ignore[arg-type]
                                project_id=other.project_id,
                            )
                        )
                if dependents:
                    raise ModsDependentsError(
                        f"Mod '{target_row.name}' is still required by other installed mods.",
                        dependents,
                    )

            display_name = target_row.name if target_row is not None else canonical
            await asyncio.to_thread(disk_item.path.unlink, missing_ok=True)
            if target_row is not None:
                await db.delete(target_row)
                await db.commit()

        self._notify_disk_mutated(server.id)
        return display_name
