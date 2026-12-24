"""Hardened read-only NBT reader to extract Minecraft version from untrusted level.dat files."""

from __future__ import annotations

import gzip
import io
import re
import struct
from pathlib import Path

MAX_COMPRESSED_LEVEL_DAT_BYTES = 1 * 1024 * 1024  # 1 MiB
MAX_UNCOMPRESSED_LEVEL_DAT_BYTES = 4 * 1024 * 1024  # 4 MiB
MAX_NBT_DEPTH = 32
MAX_NBT_TAGS = 100_000
MAX_NBT_STRING_BYTES = 65_536

_TAG_END = 0
_TAG_BYTE = 1
_TAG_SHORT = 2
_TAG_INT = 3
_TAG_LONG = 4
_TAG_FLOAT = 5
_TAG_DOUBLE = 6
_TAG_BYTE_ARRAY = 7
_TAG_STRING = 8
_TAG_LIST = 9
_TAG_COMPOUND = 10
_TAG_INT_ARRAY = 11
_TAG_LONG_ARRAY = 12

_FIXED_SIZES: dict[int, int] = {
    _TAG_BYTE: 1,
    _TAG_SHORT: 2,
    _TAG_INT: 4,
    _TAG_LONG: 8,
    _TAG_FLOAT: 4,
    _TAG_DOUBLE: 8,
}

_MC_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")


class _NbtParseAbort(Exception):
    """Internal abort signal when untrusted NBT data exceeds safety limits or is malformed."""


class _NbtCursor:
    """Bounds-checked Big-Endian NBT cursor with depth and tag-count guards."""

    def __init__(self, data: bytes) -> None:
        self._buf = memoryview(data)
        self._pos = 0
        self._len = len(data)
        self._tags_seen = 0

    def count_tag(self) -> None:
        self._tags_seen += 1
        if self._tags_seen > MAX_NBT_TAGS:
            raise _NbtParseAbort("Exceeded maximum NBT tag count.")

    def read_u8(self) -> int:
        if self._pos + 1 > self._len:
            raise _NbtParseAbort("Unexpected EOF reading u8.")
        val = self._buf[self._pos]
        self._pos += 1
        return val

    def read_u16(self) -> int:
        if self._pos + 2 > self._len:
            raise _NbtParseAbort("Unexpected EOF reading u16.")
        (val,) = struct.unpack_from(">H", self._buf, self._pos)
        self._pos += 2
        return int(val)

    def read_i32(self) -> int:
        if self._pos + 4 > self._len:
            raise _NbtParseAbort("Unexpected EOF reading i32.")
        (val,) = struct.unpack_from(">i", self._buf, self._pos)
        self._pos += 4
        return int(val)

    def skip(self, count: int) -> None:
        if count < 0 or self._pos + count > self._len:
            raise _NbtParseAbort("Invalid skip length.")
        self._pos += count

    def read_string(self) -> str:
        length = self.read_u16()
        if length > MAX_NBT_STRING_BYTES or self._pos + length > self._len:
            raise _NbtParseAbort("Invalid NBT string length.")
        raw = bytes(self._buf[self._pos : self._pos + length])
        self._pos += length
        return raw.decode("utf-8", errors="replace")

    def skip_payload(self, tag_type: int, depth: int) -> None:
        if depth > MAX_NBT_DEPTH:
            raise _NbtParseAbort("Exceeded maximum NBT nesting depth.")

        fixed = _FIXED_SIZES.get(tag_type)
        if fixed is not None:
            self.skip(fixed)
            return

        if tag_type == _TAG_STRING:
            length = self.read_u16()
            if length > MAX_NBT_STRING_BYTES:
                raise _NbtParseAbort("NBT string exceeds max length.")
            self.skip(length)
            return

        if tag_type == _TAG_BYTE_ARRAY:
            count = self.read_i32()
            self.skip(count)
            return

        if tag_type == _TAG_INT_ARRAY:
            count = self.read_i32()
            if count < 0 or count > self._len // 4:
                raise _NbtParseAbort("Invalid int array count.")
            self.skip(count * 4)
            return

        if tag_type == _TAG_LONG_ARRAY:
            count = self.read_i32()
            if count < 0 or count > self._len // 8:
                raise _NbtParseAbort("Invalid long array count.")
            self.skip(count * 8)
            return

        if tag_type == _TAG_LIST:
            elem_type = self.read_u8()
            count = self.read_i32()
            if count < 0:
                raise _NbtParseAbort("Negative NBT list count.")
            if elem_type == _TAG_END:
                if count > 0:
                    raise _NbtParseAbort("Non-empty list of TAG_End.")
                return
            for _ in range(count):
                self.count_tag()
                self.skip_payload(elem_type, depth + 1)
            return

        if tag_type == _TAG_COMPOUND:
            while True:
                child_type = self.read_u8()
                self.count_tag()
                if child_type == _TAG_END:
                    return
                _ = self.read_string()
                self.skip_payload(child_type, depth + 1)

        raise _NbtParseAbort(f"Unknown NBT tag type: {tag_type}")


def _decompress_level_dat(raw_bytes: bytes) -> bytes | None:
    if len(raw_bytes) < 3:
        return None
    if raw_bytes[:2] == b"\x1f\x8b":
        out = bytearray()
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(raw_bytes), mode="rb") as gz:
                while chunk := gz.read(65_536):
                    if len(out) + len(chunk) > MAX_UNCOMPRESSED_LEVEL_DAT_BYTES:
                        return None
                    out.extend(chunk)
        except (OSError, EOFError):
            return None
        return bytes(out)

    if len(raw_bytes) > MAX_UNCOMPRESSED_LEVEL_DAT_BYTES:
        return None
    return raw_bytes


def _find_version_name_in_version_compound(cursor: _NbtCursor, depth: int) -> str | None:
    if depth > MAX_NBT_DEPTH:
        raise _NbtParseAbort("Exceeded max depth.")
    while True:
        tag_type = cursor.read_u8()
        cursor.count_tag()
        if tag_type == _TAG_END:
            return None
        name = cursor.read_string()
        if name == "Name" and tag_type == _TAG_STRING:
            return cursor.read_string()
        cursor.skip_payload(tag_type, depth + 1)


def _find_version_in_data_compound(cursor: _NbtCursor, depth: int) -> str | None:
    if depth > MAX_NBT_DEPTH:
        raise _NbtParseAbort("Exceeded max depth.")
    while True:
        tag_type = cursor.read_u8()
        cursor.count_tag()
        if tag_type == _TAG_END:
            return None
        name = cursor.read_string()
        if name == "Version" and tag_type == _TAG_COMPOUND:
            return _find_version_name_in_version_compound(cursor, depth + 1)
        cursor.skip_payload(tag_type, depth + 1)


def read_level_dat_mc_version(level_dat_path: Path) -> str | None:
    """Safely extract Data.Version.Name from an untrusted Minecraft level.dat file."""
    try:
        if level_dat_path.is_symlink() or not level_dat_path.is_file():
            return None
        st = level_dat_path.stat(follow_symlinks=False)
        if st.st_size <= 0 or st.st_size > MAX_COMPRESSED_LEVEL_DAT_BYTES:
            return None
        raw_bytes = level_dat_path.read_bytes()
    except OSError:
        return None

    uncompressed = _decompress_level_dat(raw_bytes)
    if not uncompressed:
        return None

    try:
        cursor = _NbtCursor(uncompressed)
        root_type = cursor.read_u8()
        cursor.count_tag()
        if root_type != _TAG_COMPOUND:
            return None
        _ = cursor.read_string()

        while True:
            tag_type = cursor.read_u8()
            cursor.count_tag()
            if tag_type == _TAG_END:
                return None
            name = cursor.read_string()
            if name == "Data" and tag_type == _TAG_COMPOUND:
                found = _find_version_in_data_compound(cursor, 2)
                if found is None:
                    return None
                cleaned = found.strip()
                if _MC_VERSION_RE.fullmatch(cleaned):
                    return cleaned
                return None
            cursor.skip_payload(tag_type, 2)
    except _NbtParseAbort:
        return None
