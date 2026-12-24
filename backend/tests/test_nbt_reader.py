"""Security and functional tests for the hardened read-only level.dat NBT reader."""

from __future__ import annotations

import gzip
import struct
from pathlib import Path

from app.services.nbt_reader import (
    MAX_COMPRESSED_LEVEL_DAT_BYTES,
    MAX_NBT_DEPTH,
    MAX_UNCOMPRESSED_LEVEL_DAT_BYTES,
    read_level_dat_mc_version,
)


def _nbt_string(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack(">H", len(raw)) + raw


def _nbt_tag(tag_type: int, name: str, payload: bytes) -> bytes:
    return bytes([tag_type]) + _nbt_string(name) + payload


def _build_level_dat_nbt(version_name: str | None) -> bytes:
    data_children = bytearray()
    data_children.extend(_nbt_tag(4, "RandomSeed", struct.pack(">q", 123456789)))
    if version_name is not None:
        ver_compound = bytearray()
        ver_compound.extend(_nbt_tag(3, "Id", struct.pack(">i", 4189)))
        ver_compound.extend(_nbt_tag(8, "Name", _nbt_string(version_name)))
        ver_compound.append(0)
        data_children.extend(_nbt_tag(10, "Version", bytes(ver_compound)))
    data_children.append(0)

    root = bytearray()
    root.extend(_nbt_tag(10, "Data", bytes(data_children)))
    root.append(0)
    return bytes(_nbt_tag(10, "", bytes(root)))


def test_read_gzipped_and_uncompressed_level_dat(tmp_path: Path) -> None:
    gz_path = tmp_path / "level.dat"
    gz_path.write_bytes(gzip.compress(_build_level_dat_nbt("1.21.4")))
    assert read_level_dat_mc_version(gz_path) == "1.21.4"

    raw_path = tmp_path / "level_raw.dat"
    raw_path.write_bytes(_build_level_dat_nbt("26.1"))
    assert read_level_dat_mc_version(raw_path) == "26.1"


def test_read_level_dat_without_version_tag_returns_none(tmp_path: Path) -> None:
    path = tmp_path / "level.dat"
    path.write_bytes(gzip.compress(_build_level_dat_nbt(None)))
    assert read_level_dat_mc_version(path) is None


def test_rejects_gzip_bomb_and_oversized_file(tmp_path: Path) -> None:
    bomb_path = tmp_path / "bomb.dat"
    bomb_payload = b"\x00" * (MAX_UNCOMPRESSED_LEVEL_DAT_BYTES + 4096)
    bomb_path.write_bytes(gzip.compress(bomb_payload))
    assert read_level_dat_mc_version(bomb_path) is None

    big_path = tmp_path / "oversized.dat"
    big_path.write_bytes(b"x" * (MAX_COMPRESSED_LEVEL_DAT_BYTES + 1))
    assert read_level_dat_mc_version(big_path) is None


def test_rejects_deeply_nested_and_corrupted_nbt(tmp_path: Path) -> None:
    # Build nesting > MAX_NBT_DEPTH before Data
    nested = bytearray()
    for i in range(MAX_NBT_DEPTH + 5):
        nested.extend(bytes([10]) + _nbt_string(f"d{i}"))
    nested.extend(b"\x00" * (MAX_NBT_DEPTH + 5))
    root = bytes([10]) + _nbt_string("") + bytes(nested) + b"\x00"
    deep_path = tmp_path / "deep.dat"
    deep_path.write_bytes(gzip.compress(root))
    assert read_level_dat_mc_version(deep_path) is None

    # Corrupted huge string length header
    corrupt = bytes([10]) + _nbt_string("") + bytes([8]) + struct.pack(">H", 60000) + b"abc"
    corrupt_path = tmp_path / "corrupt.dat"
    corrupt_path.write_bytes(corrupt)
    assert read_level_dat_mc_version(corrupt_path) is None

    # Symlink rejected
    target = tmp_path / "real.dat"
    target.write_bytes(gzip.compress(_build_level_dat_nbt("1.21.4")))
    sym = tmp_path / "sym.dat"
    sym.symlink_to(target)
    assert read_level_dat_mc_version(sym) is None
