"""Security-hardened server & world archive import, analysis, and layout conversion."""

from __future__ import annotations

import asyncio
import contextlib
import errno
import json
import os
import re
import secrets
import shutil
import stat
import tarfile
import zipfile
import zlib
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

import zstandard as zstd
from fastapi import Request

from app.schemas.imports import (
    ImportAnalysisResponse,
    ImportKind,
    ImportTargetMode,
    WorldLayout,
)
from app.schemas.server import ServerType
from app.security.paths import (
    PathSecurityError,
    resolve_within_root,
    safe_remove_tree,
    validate_import_id,
    validate_server_id,
)
from app.services.backup_archive import (
    ArchiveIntegrityError,
    InsufficientSpaceError,
    _validate_archive_member_path,
    apply_safe_mtime,
    check_free_space,
    get_free_disk_bytes,
)
from app.services.server_properties import (
    ALL_MANAGED_PROPERTY_KEYS,
    _parse_property_line,
    is_secret_property_key,
)

MAX_IMPORT_FILES = 250_000
MAX_IMPORT_DEPTH = 32
_CHUNK_SIZE = 65_536
_SUPPORTED_ARCHIVE_SUFFIXES = (".zip", ".tar.gz", ".tgz", ".tar.zst")
_UNSAFE_ROOT_EXTENSIONS = (".jar", ".sh", ".bat", ".cmd", ".ps1", ".command", ".exe", ".dll", ".so")
_PLAYER_LIST_FILES = frozenset(
    {
        "whitelist.json",
        "ops.json",
        "banned-players.json",
        "banned-ips.json",
        "usercache.json",
    }
)
_DISPLAY_PROPERTY_KEYS = frozenset(
    {
        "motd",
        "gamemode",
        "difficulty",
        "pvp",
        "max-players",
        "level-seed",
        "view-distance",
    }
)
_MODPACK_KEEP_FILES = frozenset(
    {
        "server.properties",
        "eula.txt",
        *_PLAYER_LIST_FILES,
    }
)


class ImportErrorBase(RuntimeError):
    """Base exception for server/world archive import errors."""


class ImportValidationError(ImportErrorBase):
    """Raised when the uploaded archive format or contents are invalid."""


class ImportNotFoundError(ImportErrorBase):
    """Raised when a staged import_id does not exist or has expired."""


class ImportTooLargeError(ImportErrorBase):
    """Raised when an archive exceeds upload, extraction, or free disk space limits."""


class ImportInsufficientSpaceError(ImportErrorBase):
    """Raised when the host filesystem lacks free disk space for upload or extraction."""


class ImportSecurityError(ImportErrorBase):
    """Raised when an archive contains path traversal, symlinks, or unsafe entries."""


def _detect_archive_kind(filename: str) -> str:
    lowered = filename.strip().lower()
    if lowered.endswith(".zip"):
        return "zip"
    if lowered.endswith(".tar.gz") or lowered.endswith(".tgz"):
        return "tar_gz"
    if lowered.endswith(".tar.zst"):
        return "tar_zst"
    raise ImportValidationError(
        "Unsupported archive format. Please upload a .zip, .tar.gz, .tgz, or .tar.zst file."
    )


def _should_skip_os_junk(rel_posix: str) -> bool:
    parts = PurePosixPath(rel_posix).parts
    return "__MACOSX" in parts or (len(parts) > 0 and parts[-1] == ".DS_Store")


def _validate_member_depth(rel_posix: str) -> None:
    if len(PurePosixPath(rel_posix).parts) > MAX_IMPORT_DEPTH:
        raise ImportSecurityError(
            f"Archive path exceeds maximum nesting depth ({MAX_IMPORT_DEPTH})."
        )


def _format_storage_size(num_bytes: int) -> str:
    if num_bytes >= 1024**3:
        return f"{num_bytes / (1024**3):.2f} GiB"
    return f"{num_bytes / (1024**2):.1f} MiB"


def _ensure_import_free_space(
    target_dir: Path,
    required_bytes: int,
    min_free_bytes: int,
    *,
    stage: str,
) -> None:
    try:
        check_free_space(target_dir, required_bytes, min_free_bytes)
    except InsufficientSpaceError as exc:
        free_bytes = get_free_disk_bytes(target_dir)
        needed_bytes = max(0, required_bytes) + max(0, min_free_bytes)
        raise ImportInsufficientSpaceError(
            f"Insufficient disk space to {stage} archive: "
            f"{_format_storage_size(free_bytes)} free, "
            f"at least {_format_storage_size(needed_bytes)} required "
            "(temporary upload and extracted files coexist during import)."
        ) from exc


def _open_temp_upload_fd(tmp_path: Path) -> int:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    return os.open(tmp_path, flags, 0o600)


def _zip_info_mtime(info: zipfile.ZipInfo) -> float | None:
    try:
        year, month, day, hour, minute, second = info.date_time
        return datetime(year, month, day, hour, minute, second, tzinfo=UTC).timestamp()
    except (TypeError, ValueError, OverflowError):
        return None


def _extract_zip_to_staging(
    archive_path: Path,
    payload_dir: Path,
    *,
    max_extract_bytes: int | None,
    min_free_bytes: int = 0,
) -> tuple[int, int]:
    total_bytes = 0
    file_count = 0
    try:
        zf_ctx = zipfile.ZipFile(archive_path, mode="r")
    except zipfile.BadZipFile as exc:
        raise ImportValidationError("Uploaded .zip archive is corrupted or invalid.") from exc

    with zf_ctx as zf:
        entries = zf.infolist()
        declared_uncompressed = sum(max(0, info.file_size) for info in entries if not info.is_dir())
        effective_required = (
            min(declared_uncompressed, max_extract_bytes)
            if max_extract_bytes is not None
            else declared_uncompressed
        )
        _ensure_import_free_space(
            payload_dir,
            effective_required,
            min_free_bytes,
            stage="extract",
        )

        try:
            for info in entries:
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise ImportSecurityError(
                        f"Symlinks are forbidden in import archives: {info.filename}"
                    )

                try:
                    rel_posix = _validate_archive_member_path(info.filename)
                except ArchiveIntegrityError as exc:
                    raise ImportSecurityError(str(exc)) from exc
                if not rel_posix or _should_skip_os_junk(rel_posix):
                    continue

                _validate_member_depth(rel_posix)
                target = resolve_within_root(payload_dir, rel_posix, allow_symlinks=False)

                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue

                file_count += 1
                if file_count > MAX_IMPORT_FILES:
                    raise ImportTooLargeError(
                        f"Archive exceeds maximum entry count ({MAX_IMPORT_FILES})."
                    )

                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, mode="r") as src, open(target, "wb") as dst:
                    while chunk := src.read(_CHUNK_SIZE):
                        total_bytes += len(chunk)
                        if max_extract_bytes is not None and total_bytes > max_extract_bytes:
                            raise ImportTooLargeError(
                                "Archive exceeds the maximum allowed extracted size."
                            )
                        dst.write(chunk)
                apply_safe_mtime(target, _zip_info_mtime(info))
        except (ImportErrorBase, PathSecurityError):
            raise
        except OSError as exc:
            if exc.errno == errno.ENOSPC:
                raise ImportInsufficientSpaceError(
                    "Insufficient disk space on the host while extracting this archive. "
                    "Free up disk space and try again."
                ) from exc
            raise ImportValidationError(
                f"Failed to extract .zip archive: {exc.strerror or exc}"
            ) from exc
        except (zipfile.BadZipFile, zlib.error, EOFError) as exc:
            raise ImportValidationError("Uploaded .zip archive is corrupted or invalid.") from exc
        except NotImplementedError as exc:
            raise ImportValidationError(
                "Uploaded .zip archive uses an unsupported compression method. "
                "Re-pack using standard Deflate (.zip), .tar.gz, or .tar.zst."
            ) from exc
        except RuntimeError as exc:
            raise ImportValidationError(
                "Uploaded .zip archive is encrypted or cannot be extracted."
            ) from exc
    return file_count, total_bytes


def _extract_tar_stream_to_staging(
    tar: tarfile.TarFile,
    payload_dir: Path,
    *,
    max_extract_bytes: int | None,
) -> tuple[int, int]:
    total_bytes = 0
    file_count = 0
    for member in tar:
        if member.issym() or member.islnk():
            raise ImportSecurityError(f"Links are forbidden in import archives: {member.name}")
        if member.isfifo() or member.ischr() or member.isblk() or member.isdev():
            raise ImportSecurityError(f"Special device entries are forbidden: {member.name}")
        if not (member.isdir() or member.isreg()):
            raise ImportSecurityError(f"Unsupported archive entry type: {member.name}")

        try:
            rel_posix = _validate_archive_member_path(member.name)
        except ArchiveIntegrityError as exc:
            raise ImportSecurityError(str(exc)) from exc
        if not rel_posix or _should_skip_os_junk(rel_posix):
            continue

        _validate_member_depth(rel_posix)
        target = resolve_within_root(payload_dir, rel_posix, allow_symlinks=False)

        if member.isdir():
            target.mkdir(parents=True, exist_ok=True)
            continue

        file_count += 1
        if file_count > MAX_IMPORT_FILES:
            raise ImportTooLargeError(f"Archive exceeds maximum entry count ({MAX_IMPORT_FILES}).")

        target.parent.mkdir(parents=True, exist_ok=True)
        extracted = tar.extractfile(member)
        if extracted is None:
            continue
        with extracted, open(target, "wb") as dst:
            while chunk := extracted.read(_CHUNK_SIZE):
                total_bytes += len(chunk)
                if max_extract_bytes is not None and total_bytes > max_extract_bytes:
                    raise ImportTooLargeError("Archive exceeds the maximum allowed extracted size.")
                dst.write(chunk)
        apply_safe_mtime(target, member.mtime)
    return file_count, total_bytes


def _extract_archive_to_staging(
    archive_path: Path,
    payload_dir: Path,
    *,
    archive_kind: str,
    max_extract_bytes: int | None,
    min_free_bytes: int,
) -> tuple[int, int]:
    if archive_kind == "zip":
        return _extract_zip_to_staging(
            archive_path,
            payload_dir,
            max_extract_bytes=max_extract_bytes,
            min_free_bytes=min_free_bytes,
        )

    _ensure_import_free_space(
        payload_dir,
        archive_path.stat().st_size,
        min_free_bytes,
        stage="extract",
    )

    if archive_kind == "tar_gz":
        try:
            with tarfile.open(archive_path, mode="r:gz") as tar:
                return _extract_tar_stream_to_staging(
                    tar,
                    payload_dir,
                    max_extract_bytes=max_extract_bytes,
                )
        except (tarfile.TarError, EOFError, OSError) as exc:
            if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
                raise ImportInsufficientSpaceError(
                    "Insufficient disk space on the host while extracting this archive. "
                    "Free up disk space and try again."
                ) from exc
            raise ImportValidationError(
                "Uploaded .tar.gz archive is corrupted or invalid."
            ) from exc

    try:
        with open(archive_path, "rb") as raw_handle:
            decompressor = zstd.ZstdDecompressor()
            with decompressor.stream_reader(raw_handle, closefd=False) as zst_stream:
                with tarfile.open(fileobj=zst_stream, mode="r|") as tar:
                    return _extract_tar_stream_to_staging(
                        tar,
                        payload_dir,
                        max_extract_bytes=max_extract_bytes,
                    )
    except (tarfile.TarError, zstd.ZstdError, EOFError, OSError) as exc:
        if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
            raise ImportInsufficientSpaceError(
                "Insufficient disk space on the host while extracting this archive. "
                "Free up disk space and try again."
            ) from exc
        raise ImportValidationError("Uploaded .tar.zst archive is corrupted or invalid.") from exc


def _unwrap_single_root_dir(payload_dir: Path) -> None:
    """Strip a single wrapper folder when the archive contains only one directory at root."""
    for _ in range(3):
        children = [
            item for item in payload_dir.iterdir() if item.name not in (".DS_Store", "__MACOSX")
        ]
        if len(children) != 1 or not children[0].is_dir():
            return
        wrapper = children[0]
        # Only unwrap if wrapper itself does not look like an already-valid world directory
        # sitting inside a full_server root (i.e. if wrapper has level.dat and nothing else, unwrap
        # so world_only is detected cleanly; if wrapper contains server.properties/world, unwrap).
        temp_wrapper = payload_dir / f".unwrap-{secrets.token_hex(4)}"
        wrapper.rename(temp_wrapper)
        for inner in list(temp_wrapper.iterdir()):
            shutil.move(str(inner), str(payload_dir / inner.name))
        temp_wrapper.rmdir()


def _read_safe_properties(props_path: Path) -> tuple[str | None, dict[str, str]]:
    level_name: str | None = None
    detected: dict[str, str] = {}
    if not props_path.is_file():
        return level_name, detected

    text = props_path.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        parsed = _parse_property_line(line)
        if parsed is None:
            continue
        raw_key, _sep, value = parsed
        lowered = raw_key.lower()
        if is_secret_property_key(lowered) or lowered in ALL_MANAGED_PROPERTY_KEYS:
            continue
        if lowered == "level-name":
            cleaned = value.strip()
            if cleaned and "/" not in cleaned and "\\" not in cleaned and ".." not in cleaned:
                level_name = cleaned
        elif lowered in _DISPLAY_PROPERTY_KEYS:
            detected[lowered] = value
    return level_name, detected


def _count_files_in_dir(directory: Path) -> int:
    if not directory.is_dir():
        return 0
    count = 0
    for _root, _dirs, files in os.walk(directory, followlinks=False):
        count += len(files)
    return count


def _detect_world_layout(
    payload_dir: Path, world_name: str, import_kind: ImportKind
) -> WorldLayout:
    if import_kind == "world_only":
        has_integrated = (payload_dir / "DIM-1").is_dir() or (payload_dir / "DIM1").is_dir()
        return "vanilla_integrated" if has_integrated else "single_dimension"

    world_dir = payload_dir / world_name
    has_integrated = (world_dir / "DIM-1").is_dir() or (world_dir / "DIM1").is_dir()
    has_split = (payload_dir / f"{world_name}_nether").is_dir() or (
        payload_dir / f"{world_name}_the_end"
    ).is_dir()
    if has_integrated and has_split:
        return "mixed"
    if has_split:
        return "paper_split"
    if has_integrated:
        return "vanilla_integrated"
    return "single_dimension"


def _suggest_server_name(filename: str, world_name: str) -> str:
    stem = filename.strip()
    for suffix in _SUPPORTED_ARCHIVE_SUFFIXES:
        if stem.lower().endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    candidate = re.sub(r"[^A-Za-z0-9 _-]", " ", stem).strip()
    candidate = re.sub(r"\s+", " ", candidate)
    if candidate and candidate.lower() not in {"world", "backup", "server", "archive"}:
        return candidate[:64]
    if world_name and world_name.lower() != "world":
        return world_name[:64]
    return "Imported Server"


def _analyze_staging(
    staging_dir: Path,
    payload_dir: Path,
    *,
    import_id: str,
    filename: str,
    file_count: int,
    extracted_bytes: int,
) -> ImportAnalysisResponse:
    has_server_properties = (payload_dir / "server.properties").is_file()
    root_has_level_dat = (payload_dir / "level.dat").is_file()
    mods_count = _count_files_in_dir(payload_dir / "mods")
    plugins_count = _count_files_in_dir(payload_dir / "plugins")
    has_kubejs = (payload_dir / "kubejs").is_dir()
    has_player_lists = any((payload_dir / name).is_file() for name in _PLAYER_LIST_FILES)

    world_dirs = [
        entry.name
        for entry in sorted(payload_dir.iterdir(), key=lambda p: p.name.lower())
        if entry.is_dir() and (entry / "level.dat").is_file()
    ]

    if root_has_level_dat and not has_server_properties and not world_dirs:
        import_kind: ImportKind = "world_only"
        world_name = "world"
        detected_properties: dict[str, str] = {}
        datapacks_count = _count_files_in_dir(payload_dir / "datapacks")
    else:
        prop_level_name, detected_properties = _read_safe_properties(
            payload_dir / "server.properties"
        )
        if not has_server_properties and not world_dirs and mods_count == 0 and plugins_count == 0:
            raise ImportValidationError(
                "Archive does not contain a recognizable Minecraft world (level.dat) or server."
            )
        import_kind = "full_server"
        if prop_level_name and (payload_dir / prop_level_name).is_dir():
            world_name = prop_level_name
        elif world_dirs:
            world_name = world_dirs[0]
        else:
            world_name = prop_level_name or "world"
        datapacks_count = _count_files_in_dir(payload_dir / world_name / "datapacks")

    source_layout = _detect_world_layout(payload_dir, world_name, import_kind)

    ignored_files: list[str] = []
    for item in sorted(payload_dir.iterdir(), key=lambda p: p.name.lower()):
        if not item.is_file():
            continue
        lowered = item.name.lower()
        if (
            lowered.endswith(_UNSAFE_ROOT_EXTENSIONS)
            or lowered == "session.lock"
            or lowered.startswith(".voxelpod-")
            or lowered.startswith(".rcon-cli.")
        ):
            ignored_files.append(item.name)

    warnings: list[str] = []
    if ignored_files:
        warnings.append(
            f"{len(ignored_files)} root executable/script file(s) will be removed for security."
        )
    if source_layout == "mixed":
        warnings.append(
            "Both integrated (DIM-1/DIM1) and split (_nether/_the_end) dimension folders were "
            "detected; automatic conversion will preserve existing target dimensions."
        )
    if mods_count > 0:
        warnings.append(
            f"Detected {mods_count} mod file(s). Select Forge/NeoForge/Fabric in Base Server mode, "
            "or switch to Modpack mode to install a managed modpack."
        )
    if plugins_count > 0:
        warnings.append(
            f"Detected {plugins_count} plugin file(s) in plugins/. Paper is recommended."
        )

    meta = {
        "import_id": import_id,
        "filename": filename,
        "import_kind": import_kind,
        "world_name": world_name,
        "source_world_layout": source_layout,
        "created_at": datetime.now(UTC).isoformat(),
    }
    (staging_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")

    return ImportAnalysisResponse(
        import_id=import_id,
        filename=filename,
        import_kind=import_kind,
        world_name=world_name,
        source_world_layout=source_layout,
        file_count=file_count,
        extracted_bytes=extracted_bytes,
        has_server_properties=has_server_properties,
        mods_count=mods_count,
        plugins_count=plugins_count,
        datapacks_count=datapacks_count,
        has_kubejs=has_kubejs,
        has_player_lists=has_player_lists,
        ignored_files=ignored_files[:20],
        detected_properties=detected_properties,
        suggested_name=_suggest_server_name(filename, world_name),
        warnings=warnings,
    )


async def save_and_extract_import_upload(
    request: Request,
    data_dir: Path,
    *,
    filename: str,
    max_upload_bytes: int | None,
    max_extract_bytes: int | None,
    min_free_bytes: int,
) -> ImportAnalysisResponse:
    """Stream an archive upload to a temporary file, extract safely, and analyze contents."""
    archive_kind = _detect_archive_kind(filename)
    imports_root = resolve_within_root(data_dir, "imports", allow_symlinks=False)
    imports_root.mkdir(parents=True, exist_ok=True)

    raw_content_length = request.headers.get("content-length")
    content_length: int | None = None
    if raw_content_length is not None:
        try:
            content_length = int(raw_content_length)
            if max_upload_bytes is not None and content_length > max_upload_bytes:
                raise ImportTooLargeError("Uploaded archive exceeds the maximum upload size.")
        except ValueError:
            content_length = None

    _ensure_import_free_space(
        imports_root,
        content_length if content_length is not None and content_length > 0 else 0,
        min_free_bytes,
        stage="upload",
    )

    import_id = f"imp_{secrets.token_hex(8)}"
    tmp_archive = resolve_within_root(
        imports_root, f".upload-{import_id}.tmp", allow_symlinks=False
    )
    staging_dir = resolve_within_root(imports_root, import_id, allow_symlinks=False)
    payload_dir = resolve_within_root(staging_dir, "payload", allow_symlinks=False)
    staging_dir.mkdir(parents=True, exist_ok=False)
    payload_dir.mkdir(parents=True, exist_ok=False)

    total_uploaded = 0
    fd = await asyncio.to_thread(_open_temp_upload_fd, tmp_archive)
    try:
        try:
            with os.fdopen(fd, "wb") as handle:
                async for chunk in request.stream():
                    if not chunk:
                        continue
                    total_uploaded += len(chunk)
                    if max_upload_bytes is not None and total_uploaded > max_upload_bytes:
                        raise ImportTooLargeError(
                            "Uploaded archive exceeds the maximum upload size."
                        )
                    await asyncio.to_thread(handle.write, chunk)
                await asyncio.to_thread(handle.flush)
                await asyncio.to_thread(os.fsync, handle.fileno())
        except OSError as exc:
            if exc.errno == errno.ENOSPC:
                raise ImportInsufficientSpaceError(
                    "Insufficient disk space on the host while uploading this archive. "
                    "Free up disk space and try again."
                ) from exc
            raise

        def _extract_and_analyze() -> ImportAnalysisResponse:
            file_count, extracted_bytes = _extract_archive_to_staging(
                tmp_archive,
                payload_dir,
                archive_kind=archive_kind,
                max_extract_bytes=max_extract_bytes,
                min_free_bytes=min_free_bytes,
            )
            _unwrap_single_root_dir(payload_dir)
            return _analyze_staging(
                staging_dir,
                payload_dir,
                import_id=import_id,
                filename=filename,
                file_count=file_count,
                extracted_bytes=extracted_bytes,
            )

        return await asyncio.to_thread(_extract_and_analyze)
    except Exception:
        with contextlib.suppress(OSError, PathSecurityError):
            safe_remove_tree(imports_root, import_id)
        raise
    finally:
        with contextlib.suppress(OSError):
            tmp_archive.unlink(missing_ok=True)


def _convert_world_layout(
    payload_dir: Path,
    world_name: str,
    *,
    target_layout: str,
) -> None:
    world_dir = payload_dir / world_name
    nether_dir = payload_dir / f"{world_name}_nether"
    end_dir = payload_dir / f"{world_name}_the_end"

    if target_layout == "vanilla_integrated":
        world_dir.mkdir(parents=True, exist_ok=True)
        if nether_dir.is_dir():
            src_dim = nether_dir / "DIM-1"
            dst_dim = world_dir / "DIM-1"
            if src_dim.is_dir() and not dst_dim.exists():
                shutil.move(str(src_dim), str(dst_dim))
            safe_remove_tree(payload_dir, nether_dir.name)
        if end_dir.is_dir():
            src_dim = end_dir / "DIM1"
            dst_dim = world_dir / "DIM1"
            if src_dim.is_dir() and not dst_dim.exists():
                shutil.move(str(src_dim), str(dst_dim))
            safe_remove_tree(payload_dir, end_dir.name)
    elif target_layout == "paper_split" and world_dir.is_dir():
        src_nether = world_dir / "DIM-1"
        if src_nether.is_dir():
            nether_dir.mkdir(parents=True, exist_ok=True)
            dst_nether = nether_dir / "DIM-1"
            if not dst_nether.exists():
                shutil.move(str(src_nether), str(dst_nether))
        src_end = world_dir / "DIM1"
        if src_end.is_dir():
            end_dir.mkdir(parents=True, exist_ok=True)
            dst_end = end_dir / "DIM1"
            if not dst_end.exists():
                shutil.move(str(src_end), str(dst_end))


def _prune_for_modpack_import(
    payload_dir: Path,
    world_name: str,
    *,
    keep_config_overrides: bool,
) -> None:
    keep_dirs = {world_name}
    if keep_config_overrides:
        keep_dirs.update({"config", "defaultconfigs"})

    for item in list(payload_dir.iterdir()):
        if item.is_dir():
            if item.name not in keep_dirs:
                safe_remove_tree(payload_dir, item.name)
        elif item.name not in _MODPACK_KEEP_FILES:
            item.unlink(missing_ok=True)


def _prune_base_import_unsafe_files(payload_dir: Path) -> None:
    for item in list(payload_dir.iterdir()):
        if item.is_file():
            lowered = item.name.lower()
            if (
                lowered.endswith(_UNSAFE_ROOT_EXTENSIONS)
                or lowered == "session.lock"
                or lowered.startswith(".voxelpod-")
                or lowered.startswith(".rcon-cli.")
            ):
                item.unlink(missing_ok=True)

    for root, _dirs, files in os.walk(payload_dir, followlinks=False):
        current = Path(root)
        for fname in files:
            lowered_fname = fname.lower()
            if (
                fname == "session.lock"
                or lowered_fname.startswith(".voxelpod-")
                or lowered_fname.startswith(".rcon-cli.")
            ):
                (current / fname).unlink(missing_ok=True)


def _harden_imported_server_properties(
    payload_dir: Path,
    *,
    world_name: str,
    rcon_password: str,
) -> None:
    props_path = resolve_within_root(payload_dir, "server.properties", allow_symlinks=False)
    existing_lines: list[str] = []
    if props_path.is_file():
        existing_lines = props_path.read_text(encoding="utf-8", errors="replace").splitlines()
    else:
        existing_lines = ["#Minecraft server properties"]

    managed_values = {
        "enable-rcon": "true",
        "rcon.port": "25575",
        "rcon.password": rcon_password,
        "server-port": "25565",
        "server-ip": "",
    }
    written_lower: set[str] = set()
    output_lines: list[str] = []
    has_level_name = False

    for line in existing_lines:
        parsed = _parse_property_line(line)
        if parsed is None:
            output_lines.append(line)
            continue
        raw_key, _sep, existing_val = parsed
        lowered = raw_key.lower()
        if lowered in managed_values:
            output_lines.append(f"{lowered}={managed_values[lowered]}")
            written_lower.add(lowered)
        elif is_secret_property_key(lowered):
            continue
        else:
            if lowered == "level-name":
                has_level_name = True
            output_lines.append(f"{raw_key}={existing_val}")

    if not has_level_name:
        output_lines.append(f"level-name={world_name}")
    for key, val in managed_values.items():
        if key not in written_lower:
            output_lines.append(f"{key}={val}")

    tmp_path = resolve_within_root(
        payload_dir,
        f".server.properties.tmp.{secrets.token_hex(4)}",
        allow_symlinks=False,
    )
    payload = "\n".join(output_lines) + "\n"
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, props_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def finalize_staging_to_server_dir(
    data_dir: Path,
    *,
    import_id: str,
    server_id: str,
    target_mode: ImportTargetMode,
    mc_type: ServerType,
    keep_config_overrides: bool,
    rcon_password: str,
) -> dict[str, Any]:
    """Convert, sanitize, harden, and atomically move a staged import into servers/<server_id>."""
    clean_import_id = validate_import_id(import_id)
    clean_server_id = validate_server_id(server_id)

    imports_root = resolve_within_root(data_dir, "imports", allow_symlinks=False)
    staging_dir = resolve_within_root(imports_root, clean_import_id, allow_symlinks=False)
    payload_dir = resolve_within_root(staging_dir, "payload", allow_symlinks=False)
    meta_path = resolve_within_root(staging_dir, "meta.json", allow_symlinks=False)

    if not payload_dir.is_dir() or not meta_path.is_file():
        raise ImportNotFoundError("Staged import archive was not found or has expired.")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    import_kind = str(meta.get("import_kind", "full_server"))
    world_name = str(meta.get("world_name", "world"))

    if import_kind == "world_only":
        world_dir = payload_dir / "world"
        world_dir.mkdir(exist_ok=True)
        for item in list(payload_dir.iterdir()):
            if item.name != "world":
                shutil.move(str(item), str(world_dir / item.name))
        world_name = "world"

    target_layout = (
        "paper_split" if target_mode == "base" and mc_type == "PAPER" else "vanilla_integrated"
    )
    _convert_world_layout(payload_dir, world_name, target_layout=target_layout)

    if target_mode == "modpack":
        _prune_for_modpack_import(
            payload_dir,
            world_name,
            keep_config_overrides=keep_config_overrides,
        )
    else:
        _prune_base_import_unsafe_files(payload_dir)

    _harden_imported_server_properties(
        payload_dir,
        world_name=world_name,
        rcon_password=rcon_password,
    )

    servers_root = resolve_within_root(data_dir, "servers", allow_symlinks=False)
    servers_root.mkdir(parents=True, exist_ok=True)
    server_dir = resolve_within_root(servers_root, clean_server_id, allow_symlinks=False)
    if server_dir.exists():
        raise ImportValidationError(f"Target server directory '{clean_server_id}' already exists.")

    os.replace(payload_dir, server_dir)
    safe_remove_tree(imports_root, clean_import_id)

    return {
        "import_kind": import_kind,
        "world_name": world_name,
        "target_layout": target_layout,
    }


def discard_import(data_dir: Path, import_id: str) -> bool:
    """Remove a staged import directory immediately."""
    clean_id = validate_import_id(import_id)
    imports_root = resolve_within_root(data_dir, "imports", allow_symlinks=False)
    if not imports_root.is_dir():
        return False
    return safe_remove_tree(imports_root, clean_id)


def cleanup_expired_imports(data_dir: Path, ttl_minutes: int) -> int:
    """Remove orphaned import staging directories and temp upload files older than ttl_minutes."""
    imports_root = resolve_within_root(data_dir, "imports", allow_symlinks=False)
    if not imports_root.is_dir():
        return 0

    cutoff = datetime.now(UTC) - timedelta(minutes=ttl_minutes)
    removed = 0
    for entry in list(imports_root.iterdir()):
        try:
            mtime = datetime.fromtimestamp(entry.stat(follow_symlinks=False).st_mtime, tz=UTC)
        except OSError:
            continue
        if mtime > cutoff:
            continue
        try:
            if entry.is_symlink() or entry.is_file():
                entry.unlink(missing_ok=True)
                removed += 1
            elif entry.is_dir():
                if safe_remove_tree(imports_root, entry.name):
                    removed += 1
        except (OSError, PathSecurityError):
            continue
    return removed
