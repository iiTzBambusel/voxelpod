"""Path- and symlink-safe Vanilla <-> Paper world layout conversion helpers."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Literal

from app.security.paths import resolve_within_root, safe_remove_tree
from app.services.server_properties import _parse_property_line

WorldLayoutTarget = Literal["vanilla_integrated", "paper_split"]


def read_world_name_from_properties(server_dir: Path) -> str:
    """Safely read level-name from server.properties, defaulting to 'world'."""
    props_path = resolve_within_root(server_dir, "server.properties", allow_symlinks=False)
    if not props_path.is_file():
        return "world"
    try:
        text = props_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "world"
    for line in text.splitlines():
        parsed = _parse_property_line(line)
        if parsed is None:
            continue
        raw_key, _sep, value = parsed
        if raw_key.lower() == "level-name":
            cleaned = value.strip()
            if (
                cleaned
                and "/" not in cleaned
                and "\\" not in cleaned
                and ".." not in cleaned
                and cleaned not in (".", "..")
            ):
                return cleaned
    return "world"


def convert_world_layout(
    server_dir: Path,
    world_name: str,
    *,
    target_layout: WorldLayoutTarget,
) -> bool:
    """Convert dimensions losslessly between Vanilla integrated and Paper split layouts.

    Returns True if any dimension directory was moved.
    """
    if (
        not world_name
        or "/" in world_name
        or "\\" in world_name
        or world_name in (".", "..")
        or ".." in world_name
    ):
        raise ValueError(f"Unsafe world folder name: {world_name}")

    world_dir = resolve_within_root(server_dir, world_name, allow_symlinks=False)
    nether_name = f"{world_name}_nether"
    end_name = f"{world_name}_the_end"
    nether_dir = resolve_within_root(server_dir, nether_name, allow_symlinks=False)
    end_dir = resolve_within_root(server_dir, end_name, allow_symlinks=False)
    moved = False

    if target_layout == "vanilla_integrated":
        has_split_nether = nether_dir.is_dir()
        has_split_end = end_dir.is_dir()
        if not has_split_nether and not has_split_end:
            return False

        world_dir.mkdir(parents=True, exist_ok=True)
        if has_split_nether:
            src_dim = resolve_within_root(nether_dir, "DIM-1", allow_symlinks=False)
            dst_dim = resolve_within_root(world_dir, "DIM-1", allow_symlinks=False)
            if src_dim.is_dir() and not dst_dim.exists():
                shutil.move(str(src_dim), str(dst_dim))
                moved = True
            safe_remove_tree(server_dir, nether_name)

        if has_split_end:
            src_dim = resolve_within_root(end_dir, "DIM1", allow_symlinks=False)
            dst_dim = resolve_within_root(world_dir, "DIM1", allow_symlinks=False)
            if src_dim.is_dir() and not dst_dim.exists():
                shutil.move(str(src_dim), str(dst_dim))
                moved = True
            safe_remove_tree(server_dir, end_name)
        return moved

    if not world_dir.is_dir():
        return False

    src_nether = resolve_within_root(world_dir, "DIM-1", allow_symlinks=False)
    if src_nether.is_dir():
        nether_dir.mkdir(parents=True, exist_ok=True)
        dst_nether = resolve_within_root(nether_dir, "DIM-1", allow_symlinks=False)
        if not dst_nether.exists():
            shutil.move(str(src_nether), str(dst_nether))
            moved = True

    src_end = resolve_within_root(world_dir, "DIM1", allow_symlinks=False)
    if src_end.is_dir():
        end_dir.mkdir(parents=True, exist_ok=True)
        dst_end = resolve_within_root(end_dir, "DIM1", allow_symlinks=False)
        if not dst_end.exists():
            shutil.move(str(src_end), str(dst_end))
            moved = True

    return moved
