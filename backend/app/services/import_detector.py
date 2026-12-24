"""Automatic non-binding metadata detection for imported server and world archives (BL-027)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal, cast

from app.providers.base import ModpackSpec
from app.schemas.imports import ImportKind, ImportSuggestion, WorldLayout
from app.schemas.server import ServerType
from app.security.paths import PathSecurityError, resolve_within_root
from app.services.backup_metadata import BACKUP_META_FILENAME, parse_backup_metadata_bytes
from app.services.modpacks import recommend_java_image
from app.services.nbt_reader import read_level_dat_mc_version

MAX_MANIFEST_BYTES = 512 * 1024  # 512 KiB
_MC_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")


def _read_bounded_json(root: Path, rel_path: str) -> dict[str, Any] | None:
    try:
        target = resolve_within_root(root, rel_path, allow_symlinks=False)
        if not target.is_file():
            return None
        size = target.stat(follow_symlinks=False).st_size
        if size <= 0 or size > MAX_MANIFEST_BYTES:
            return None
        raw = target.read_bytes()
        parsed = json.loads(raw.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, PathSecurityError):
        return None


def _clean_version(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if _MC_VERSION_RE.fullmatch(cleaned):
        return cleaned
    return None


def _clean_text(raw: object, max_len: int = 128) -> str | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned or any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        return None
    return cleaned[:max_len]


def _detect_from_voxelpod_meta(payload_dir: Path) -> ImportSuggestion | None:
    try:
        meta_path = resolve_within_root(payload_dir, BACKUP_META_FILENAME, allow_symlinks=False)
        if not meta_path.is_file():
            return None
        if meta_path.stat(follow_symlinks=False).st_size > 16_384:
            return None
        meta = parse_backup_metadata_bytes(meta_path.read_bytes())
    except (OSError, PathSecurityError):
        return None
    if meta is None:
        return None

    effective_mc_ver = (
        meta.detected_mc_version
        if meta.mc_version.upper() == "LATEST" and meta.detected_mc_version
        else meta.mc_version
    )
    if meta.modpack_platform is not None and meta.modpack_project_id:
        return ImportSuggestion(
            target_mode="modpack",
            mc_version=effective_mc_ver,
            image=meta.image,
            modpack_platform=meta.modpack_platform,
            modpack_project_id=meta.modpack_project_id,
            modpack_slug=meta.modpack_slug,
            modpack_name=meta.modpack_name,
            modpack_version_id=meta.modpack_version_id,
            modpack_version_name=meta.modpack_version_name,
            source="voxelpod_backup",
            source_label="Detected from VoxelPod backup metadata",
            confidence="high",
        )

    mc_type: ServerType | None = (
        cast(ServerType, meta.mc_type)
        if meta.mc_type in ("VANILLA", "PAPER", "FORGE", "NEOFORGE", "FABRIC")
        else None
    )
    return ImportSuggestion(
        target_mode="base",
        mc_type=mc_type,
        mc_version=effective_mc_ver,
        image=meta.image,
        source="voxelpod_backup",
        source_label="Detected from VoxelPod backup metadata",
        confidence="high",
    )


def _loader_to_server_type(loader_name: str | None) -> ServerType | None:
    if not loader_name:
        return None
    lowered = loader_name.lower()
    if "neoforge" in lowered:
        return "NEOFORGE"
    if "forge" in lowered:
        return "FORGE"
    if "fabric" in lowered or "quilt" in lowered:
        return "FABRIC"
    return None


def _detect_from_manifests(payload_dir: Path) -> ImportSuggestion | None:
    # 1. Modrinth index
    for rel in ("modrinth.index.json", ".modrinth.index.json"):
        data = _read_bounded_json(payload_dir, rel)
        if data is None:
            continue
        deps = data.get("dependencies")
        mc_ver = _clean_version(deps.get("minecraft")) if isinstance(deps, dict) else None
        loader_type: ServerType | None = None
        if isinstance(deps, dict):
            for key in deps:
                loader_type = _loader_to_server_type(str(key))
                if loader_type:
                    break
        pack_name = _clean_text(data.get("name"))
        ver_id = _clean_text(data.get("versionId"), 64)
        return ImportSuggestion(
            target_mode="base",
            mc_type=loader_type or "FABRIC",
            mc_version=mc_ver,
            image=recommend_java_image(mc_ver) if mc_ver else None,
            modpack_platform="modrinth",
            modpack_name=pack_name,
            modpack_version_name=ver_id,
            source="modpack_manifest",
            source_label="Detected from Modrinth manifest",
            confidence="medium",
        )

    # 2. CurseForge manifest
    cf_data = _read_bounded_json(payload_dir, "manifest.json")
    if cf_data is not None and (
        cf_data.get("manifestType") == "minecraftModpack"
        or isinstance(cf_data.get("minecraft"), dict)
    ):
        mc_obj = cf_data.get("minecraft")
        mc_ver = _clean_version(mc_obj.get("version")) if isinstance(mc_obj, dict) else None
        loader_type = None
        if isinstance(mc_obj, dict) and isinstance(mc_obj.get("modLoaders"), list):
            for ml in mc_obj["modLoaders"]:
                if isinstance(ml, dict) and ml.get("id"):
                    loader_type = _loader_to_server_type(str(ml["id"]))
                    if loader_type:
                        break
        pack_name = _clean_text(cf_data.get("name"))
        pack_ver = _clean_text(cf_data.get("version"), 64)
        return ImportSuggestion(
            target_mode="base",
            mc_type=loader_type or "FORGE",
            mc_version=mc_ver,
            image=recommend_java_image(mc_ver) if mc_ver else None,
            modpack_platform="curseforge",
            modpack_name=pack_name,
            modpack_version_name=pack_ver,
            source="modpack_manifest",
            source_label="Detected from CurseForge manifest",
            confidence="medium",
        )

    # 3. FTB version manifest
    for rel in ("version.json", ".ftba-manifest.json"):
        ftb_data = _read_bounded_json(payload_dir, rel)
        if ftb_data is None or not isinstance(ftb_data.get("targets"), list):
            continue
        mc_ver = None
        loader_type = None
        for target in ftb_data["targets"]:
            if not isinstance(target, dict):
                continue
            t_type = str(target.get("type") or "").lower()
            t_name = str(target.get("name") or "")
            t_ver = target.get("version")
            if t_type == "game" and t_name.lower() == "minecraft":
                mc_ver = _clean_version(t_ver)
            elif t_type == "modloader":
                loader_type = _loader_to_server_type(t_name)

        raw_parent = ftb_data.get("parent")
        raw_vid = ftb_data.get("id")
        project_id = str(raw_parent) if isinstance(raw_parent, int) and raw_parent > 0 else None
        version_id = str(raw_vid) if isinstance(raw_vid, int) and raw_vid > 0 else None
        valid_modpack = False
        if project_id:
            try:
                ModpackSpec(
                    platform="ftb",
                    project_id=project_id,
                    version_id=version_id,
                )
                valid_modpack = True
            except ValueError:
                valid_modpack = False

        return ImportSuggestion(
            target_mode="modpack" if valid_modpack else "base",
            mc_type=loader_type or "FORGE",
            mc_version=mc_ver,
            image=recommend_java_image(mc_ver) if mc_ver else None,
            modpack_platform="ftb" if valid_modpack else None,
            modpack_project_id=project_id if valid_modpack else None,
            modpack_name=_clean_text(ftb_data.get("name")),
            modpack_version_id=version_id if valid_modpack else None,
            modpack_version_name=_clean_text(ftb_data.get("name"), 64),
            source="modpack_manifest",
            source_label="Detected from FTB modpack manifest",
            confidence="medium",
        )

    return None


def _exists_safe(payload_dir: Path, rel_path: str, *, expect_dir: bool = False) -> bool:
    try:
        target = resolve_within_root(payload_dir, rel_path, allow_symlinks=False)
        return target.is_dir() if expect_dir else target.is_file()
    except (OSError, PathSecurityError):
        return False


def _detect_loader_from_files(
    payload_dir: Path,
    *,
    source_layout: WorldLayout,
    mods_count: int,
    plugins_count: int,
) -> tuple[ServerType, bool]:
    if (
        plugins_count > 0
        or source_layout == "paper_split"
        or _exists_safe(payload_dir, "config/paper-global.yml")
        or _exists_safe(payload_dir, "paper.yml")
        or _exists_safe(payload_dir, "spigot.yml")
        or _exists_safe(payload_dir, "bukkit.yml")
    ):
        return "PAPER", True

    if (
        _exists_safe(payload_dir, ".fabric", expect_dir=True)
        or _exists_safe(payload_dir, "config/fabric_loader.json")
        or _exists_safe(payload_dir, "fabric-server-launcher.properties")
    ):
        return "FABRIC", True

    if _exists_safe(payload_dir, "config/neoforge-server.toml") or _exists_safe(
        payload_dir, "libraries/net/neoforged", expect_dir=True
    ):
        return "NEOFORGE", True

    if (
        _exists_safe(payload_dir, "config/fml.toml")
        or _exists_safe(payload_dir, "libraries/net/minecraftforge", expect_dir=True)
        or mods_count > 0
    ):
        return "FORGE", True

    return "VANILLA", False


def detect_import_suggestion(
    payload_dir: Path,
    *,
    world_name: str,
    import_kind: ImportKind,
    source_layout: WorldLayout,
    mods_count: int,
    plugins_count: int,
) -> ImportSuggestion | None:
    """Detect a non-binding server/modpack suggestion from staged import contents."""
    from_meta = _detect_from_voxelpod_meta(payload_dir)
    if from_meta is not None:
        return from_meta

    from_manifest = _detect_from_manifests(payload_dir)
    if from_manifest is not None:
        return from_manifest

    try:
        level_dat = (
            resolve_within_root(payload_dir, "level.dat", allow_symlinks=False)
            if import_kind == "world_only"
            else resolve_within_root(payload_dir, f"{world_name}/level.dat", allow_symlinks=False)
        )
    except PathSecurityError:
        level_dat = None

    mc_version = read_level_dat_mc_version(level_dat) if level_dat is not None else None
    mc_type, has_loader_marker = _detect_loader_from_files(
        payload_dir,
        source_layout=source_layout,
        mods_count=mods_count,
        plugins_count=plugins_count,
    )

    if mc_version is None and not has_loader_marker:
        return None

    if mc_version is not None and has_loader_marker:
        source_label = "Detected from world (level.dat) and server files"
        source: Literal["world_and_loader", "heuristics"] = "world_and_loader"
        confidence: Literal["medium", "low"] = "medium"
    elif mc_version is not None:
        source_label = f"Detected Minecraft {mc_version} from world (level.dat)"
        source = "world_and_loader"
        confidence = "medium"
    else:
        source_label = "Detected server type from existing files"
        source = "heuristics"
        confidence = "low"

    return ImportSuggestion(
        target_mode="base",
        mc_type=mc_type,
        mc_version=mc_version,
        image=recommend_java_image(mc_version) if mc_version else None,
        source=source,
        source_label=source_label,
        confidence=confidence,
    )
