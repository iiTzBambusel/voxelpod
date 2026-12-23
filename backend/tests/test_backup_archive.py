"""Unit and security tests for the .tar.zst backup and atomic rollback archive engine."""

from __future__ import annotations

import io
import os
import tarfile
import time
from pathlib import Path

import pytest
import zstandard as zstd

from app.security.paths import PathSecurityError
from app.services.backup_archive import (
    ArchiveIntegrityError,
    InsufficientSpaceError,
    apply_safe_mtime,
    atomic_directory_swap,
    create_tar_zst_archive,
    extract_tar_zst_archive,
    inject_server_properties_rcon_password,
    validate_exclude_paths,
)


def _write_malicious_tar_zst(path: Path, build_fn: object) -> None:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        assert callable(build_fn)
        build_fn(tar)
    compressed = zstd.ZstdCompressor(level=3).compress(buf.getvalue())
    path.write_bytes(compressed)


def test_archive_roundtrip_excludes_secrets_and_sanitizes_server_properties(
    tmp_path: Path,
) -> None:
    servers_root = tmp_path / "servers"
    backups_root = tmp_path / "backups"
    server_dir = servers_root / "srv_demo01"
    backup_dir = backups_root / "srv_demo01"
    (server_dir / "world").mkdir(parents=True)
    (server_dir / "logs").mkdir(parents=True)

    (server_dir / "world" / "level.dat").write_bytes(b"nbt-world-data")
    (server_dir / "world" / "session.lock").write_bytes(b"lock")
    (server_dir / "logs" / "latest.log").write_text("log-line\n", encoding="utf-8")
    (server_dir / ".voxelpod-rcon-secret").write_text("top-secret-rcon", encoding="utf-8")
    (server_dir / ".voxelpod-cf-api-key").write_text("top-secret-cf", encoding="utf-8")
    (server_dir / ".voxelpod-rcon-secret.tmp.999").write_text("tmp-secret", encoding="utf-8")
    (server_dir / ".rcon-cli.env").write_text("RCON_PASSWORD=top-secret-rcon\n", encoding="utf-8")
    (server_dir / ".rcon-cli.yaml").write_text("password: top-secret-rcon\n", encoding="utf-8")
    (server_dir / "server.properties").write_text(
        "# Minecraft server properties\n"
        "motd=VoxelPod\n"
        "rcon.password=top-secret-rcon\n"
        "management-server-secret=top-secret-mgmt\n"
        "management-server-tls-keystore-password=top-secret-keystore\n"
        "server-port=25565\n",
        encoding="utf-8",
    )

    result = create_tar_zst_archive(
        server_dir,
        backup_dir,
        "test.tar.zst",
        exclude_paths=["logs", ".voxelpod-rcon-secret"],
    )
    assert result.size_bytes > 0
    assert result.uncompressed_bytes > 0
    assert len(result.sha256) == 64

    # Live server.properties must remain untouched.
    assert "rcon.password=top-secret-rcon" in (server_dir / "server.properties").read_text(
        encoding="utf-8"
    )

    staging = extract_tar_zst_archive(
        backup_dir / "test.tar.zst",
        servers_root,
        "srv_demo01",
        expected_sha256=result.sha256,
    )
    assert (staging / "world" / "level.dat").read_bytes() == b"nbt-world-data"
    assert not (staging / "world" / "session.lock").exists()
    assert not (staging / "logs").exists()
    assert not (staging / ".voxelpod-rcon-secret").exists()
    assert not (staging / ".voxelpod-cf-api-key").exists()
    assert not (staging / ".voxelpod-rcon-secret.tmp.999").exists()
    assert not (staging / ".rcon-cli.env").exists()
    assert not (staging / ".rcon-cli.yaml").exists()

    extracted_props = (staging / "server.properties").read_text(encoding="utf-8")
    assert "top-secret-rcon" not in extracted_props
    assert "top-secret-mgmt" not in extracted_props
    assert "top-secret-keystore" not in extracted_props
    assert "rcon.password=\n" in extracted_props
    assert "management-server-secret=\n" in extracted_props
    assert "management-server-tls-keystore-password=\n" in extracted_props
    assert "motd=VoxelPod" in extracted_props

    inject_server_properties_rcon_password(staging, "rotated-rcon-secret")
    reinjected = (staging / "server.properties").read_text(encoding="utf-8")
    assert "rcon.password=rotated-rcon-secret\n" in reinjected


def test_exclude_paths_rejects_traversal_and_absolute_paths() -> None:
    assert validate_exclude_paths(["logs/", "crash-reports", "dynmap/web"]) == [
        "logs",
        "crash-reports",
        "dynmap/web",
    ]
    for bad in ["../secret", "/etc/passwd", "world\\region", "C:foo", "."]:
        with pytest.raises(PathSecurityError):
            validate_exclude_paths([bad])


def test_archive_pack_skips_symlinks_in_source_dir(tmp_path: Path) -> None:
    servers_root = tmp_path / "servers"
    backups_root = tmp_path / "backups"
    server_dir = servers_root / "srv_sym01"
    backup_dir = backups_root / "srv_sym01"
    server_dir.mkdir(parents=True)
    outside = tmp_path / "host-secret.txt"
    outside.write_text("host-secret", encoding="utf-8")
    (server_dir / "ok.txt").write_text("ok", encoding="utf-8")
    os.symlink(outside, server_dir / "leak.txt")

    result = create_tar_zst_archive(server_dir, backup_dir, "sym.tar.zst")
    staging = extract_tar_zst_archive(
        backup_dir / "sym.tar.zst",
        servers_root,
        "srv_sym01",
        expected_sha256=result.sha256,
    )
    assert (staging / "ok.txt").read_text(encoding="utf-8") == "ok"
    assert not (staging / "leak.txt").exists()


@pytest.mark.parametrize(
    "entry_name",
    ["../escape.txt", "/etc/passwd", "world/../../escape.txt"],
)
def test_extract_rejects_tar_slip_paths(tmp_path: Path, entry_name: str) -> None:
    archive = tmp_path / "bad.tar.zst"

    def _build(tar: tarfile.TarFile) -> None:
        info = tarfile.TarInfo(name=entry_name)
        data = b"pwn"
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))

    _write_malicious_tar_zst(archive, _build)
    servers_root = tmp_path / "servers"
    with pytest.raises(ArchiveIntegrityError):
        extract_tar_zst_archive(archive, servers_root, "srv_bad01")
    assert not list(servers_root.glob(".staging-*"))


def test_extract_rejects_symlinks_hardlinks_and_fifos(tmp_path: Path) -> None:
    servers_root = tmp_path / "servers"

    sym_archive = tmp_path / "sym.tar.zst"

    def _build_sym(tar: tarfile.TarFile) -> None:
        info = tarfile.TarInfo(name="bad_sym")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tar.addfile(info)

    _write_malicious_tar_zst(sym_archive, _build_sym)
    with pytest.raises(ArchiveIntegrityError):
        extract_tar_zst_archive(sym_archive, servers_root, "srv_bad02")

    lnk_archive = tmp_path / "lnk.tar.zst"

    def _build_lnk(tar: tarfile.TarFile) -> None:
        info = tarfile.TarInfo(name="bad_lnk")
        info.type = tarfile.LNKTYPE
        info.linkname = "/etc/passwd"
        tar.addfile(info)

    _write_malicious_tar_zst(lnk_archive, _build_lnk)
    with pytest.raises(ArchiveIntegrityError):
        extract_tar_zst_archive(lnk_archive, servers_root, "srv_bad02")

    fifo_archive = tmp_path / "fifo.tar.zst"

    def _build_fifo(tar: tarfile.TarFile) -> None:
        info = tarfile.TarInfo(name="bad_fifo")
        info.type = tarfile.FIFOTYPE
        tar.addfile(info)

    _write_malicious_tar_zst(fifo_archive, _build_fifo)
    with pytest.raises(ArchiveIntegrityError):
        extract_tar_zst_archive(fifo_archive, servers_root, "srv_bad02")
    assert not list(servers_root.glob(".staging-*"))


def test_extract_rejects_sha256_mismatch_and_decompression_bomb(tmp_path: Path) -> None:
    servers_root = tmp_path / "servers"
    backups_root = tmp_path / "backups"
    server_dir = servers_root / "srv_bomb01"
    backup_dir = backups_root / "srv_bomb01"
    server_dir.mkdir(parents=True)
    (server_dir / "big.bin").write_bytes(b"A" * 10_000)

    result = create_tar_zst_archive(server_dir, backup_dir, "big.tar.zst")
    with pytest.raises(ArchiveIntegrityError, match="SHA-256"):
        extract_tar_zst_archive(
            backup_dir / "big.tar.zst",
            servers_root,
            "srv_bomb01",
            expected_sha256="0" * 64,
        )

    with pytest.raises(InsufficientSpaceError):
        extract_tar_zst_archive(
            backup_dir / "big.tar.zst",
            servers_root,
            "srv_bomb01",
            expected_sha256=result.sha256,
            max_extract_bytes=1024,
        )
    assert not list(servers_root.glob(".staging-*"))


def test_atomic_directory_swap_replaces_live_and_cleans_old(tmp_path: Path) -> None:
    servers_root = tmp_path / "servers"
    live = servers_root / "srv_swap01"
    staging = servers_root / ".staging-srv_swap01-abc"
    live.mkdir(parents=True)
    staging.mkdir(parents=True)
    (live / "marker.txt").write_text("old", encoding="utf-8")
    (staging / "marker.txt").write_text("new", encoding="utf-8")

    atomic_directory_swap(servers_root, "srv_swap01", staging)
    assert (live / "marker.txt").read_text(encoding="utf-8") == "new"
    assert not staging.exists()
    assert not (servers_root / "srv_swap01.old").exists()


def test_archive_roundtrip_preserves_playerdata_mtime_and_guards_implausible(
    tmp_path: Path,
) -> None:
    servers_root = tmp_path / "servers"
    backups_root = tmp_path / "backups"
    server_dir = servers_root / "srv_mtime01"
    backup_dir = backups_root / "srv_mtime01"
    playerdata_dir = server_dir / "world" / "playerdata"
    playerdata_dir.mkdir(parents=True)

    player_dat = playerdata_dir / "069a79f4-44e9-4726-a5be-fca90e38aaf5.dat"
    player_dat.write_bytes(b"nbt-player")
    original_mtime = 1_700_000_000.0
    os.utime(player_dat, (original_mtime, original_mtime))

    result = create_tar_zst_archive(server_dir, backup_dir, "mtime.tar.zst")
    staging = extract_tar_zst_archive(
        backup_dir / "mtime.tar.zst",
        servers_root,
        "srv_mtime01",
        expected_sha256=result.sha256,
    )
    restored_dat = staging / "world" / "playerdata" / "069a79f4-44e9-4726-a5be-fca90e38aaf5.dat"
    assert abs(restored_dat.stat().st_mtime - original_mtime) <= 2.0

    # Implausible timestamps and symlinks must be ignored cleanly by apply_safe_mtime.
    before_mtime = restored_dat.stat().st_mtime
    for bad_mtime in (None, float("nan"), 0.0, 100.0, time.time() + 1_000_000.0):
        apply_safe_mtime(restored_dat, bad_mtime)
        assert restored_dat.stat().st_mtime == before_mtime

    outside = tmp_path / "outside.dat"
    outside.write_bytes(b"outside")
    outside_before = outside.stat().st_mtime
    link = tmp_path / "link.dat"
    os.symlink(outside, link)
    apply_safe_mtime(link, 1_700_000_500.0)
    assert outside.stat().st_mtime == outside_before
