"""Tests for path-traversal, symlink, and secret-file security guards."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from app.security.paths import (
    PathSecurityError,
    ensure_data_directories,
    resolve_within_root,
    validate_host_data_dir,
    validate_server_id,
    write_secret_file,
)


def test_validate_host_data_dir_accepts_valid_path() -> None:
    result = validate_host_data_dir("/srv/voxelpod/data/")
    assert result.as_posix() == "/srv/voxelpod/data"


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "   ",
        "relative/path",
        "/srv/../etc",
        "/srv/voxelpod/\x00bad",
        "/",
        "/etc",
        "/var",
        "/usr",
        "/root",
    ],
)
def test_validate_host_data_dir_rejects_unsafe_paths(bad_path: str) -> None:
    with pytest.raises(PathSecurityError):
        validate_host_data_dir(bad_path)


@pytest.mark.parametrize("good_id", ["srv-01", "alpha_beta", "mc1"])
def test_validate_server_id_accepts_valid(good_id: str) -> None:
    assert validate_server_id(good_id) == good_id


@pytest.mark.parametrize("bad_id", ["", "a", "../evil", "UPPER", "srv/01", "srv 01"])
def test_validate_server_id_rejects_invalid(bad_id: str) -> None:
    with pytest.raises(PathSecurityError):
        validate_server_id(bad_id)


def test_resolve_within_root_blocks_traversal_and_symlinks(tmp_path: Path) -> None:
    root = tmp_path / "servers"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")

    with pytest.raises(PathSecurityError):
        resolve_within_root(root, "..", "outside.txt")

    with pytest.raises(PathSecurityError):
        resolve_within_root(root, "/etc/passwd")

    symlink_path = root / "escape"
    symlink_path.symlink_to(outside)
    with pytest.raises(PathSecurityError):
        resolve_within_root(root, "escape", allow_symlinks=False)

    valid = resolve_within_root(root, "srv_1", "server.properties")
    assert valid == (root / "srv_1" / "server.properties").resolve()


def test_ensure_data_directories_creates_layout(tmp_path: Path) -> None:
    dirs = ensure_data_directories(tmp_path / "vp")
    assert dirs["app"].is_dir()
    assert dirs["servers"].is_dir()
    assert dirs["backups"].is_dir()


def test_write_secret_file_enforces_0600_and_overwrites(tmp_path: Path) -> None:
    server_dir = tmp_path / "srv"
    server_dir.mkdir()

    secret_path = write_secret_file(server_dir, ".voxelpod-rcon-secret", "super-secret-1")
    assert secret_path.read_text(encoding="utf-8") == "super-secret-1"
    mode = stat.S_IMODE(os.stat(secret_path).st_mode)
    assert mode == 0o600

    write_secret_file(server_dir, ".voxelpod-rcon-secret", "super-secret-2")
    assert secret_path.read_text(encoding="utf-8") == "super-secret-2"
    assert stat.S_IMODE(os.stat(secret_path).st_mode) == 0o600
