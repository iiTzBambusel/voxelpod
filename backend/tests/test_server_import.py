"""Unit, conversion, modpack-prune, and security tests for Stage 5b server/world import."""

from __future__ import annotations

import errno
import io
import os
import re
import stat
import tarfile
import time
import zipfile

import pytest
import zstandard as zstd
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeServerProvider
from app.services.server_import import cleanup_expired_imports

BASE_URL = "http://localhost:8000"
ORIGIN = {"Origin": BASE_URL}


def _bootstrap_client(client: TestClient, caplog: pytest.LogCaptureFixture) -> str:
    setup_token = ""
    for record in caplog.records:
        match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
        if match:
            setup_token = match.group(1)
            break
    assert setup_token

    resp = client.post(
        "/api/setup",
        headers=ORIGIN,
        json={
            "setup_token": setup_token,
            "username": "AdminUser",
            "password": "correct-horse-battery-staple",
        },
    )
    assert resp.status_code == 201
    return str(resp.json()["csrf_token"])


def _wait_server_idle(client: TestClient, server_id: str) -> None:
    for _ in range(50):
        detail = client.get(f"/api/servers/{server_id}")
        assert detail.status_code == 200
        if detail.json()["active_operation"] == "none":
            return
        time.sleep(0.02)
    raise AssertionError("Server did not finish creating in time.")


def _make_zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _make_tar_bytes(entries: dict[str, bytes], *, compress: str) -> bytes:
    tar_buf = io.BytesIO()
    mode = "w:gz" if compress == "gz" else "w"
    with tarfile.open(fileobj=tar_buf, mode=mode) as tf:
        for name, data in entries.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    raw = tar_buf.getvalue()
    if compress == "zst":
        return zstd.ZstdCompressor(level=3).compress(raw)
    return raw


def test_world_only_zip_import_with_wrapper_dir_and_auto_start_false(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    archive = _make_zip_bytes(
        {
            "MySingleplayerWorld/level.dat": b"\x1f\x8b\x08\x00level",
            "MySingleplayerWorld/region/r.0.0.mca": b"region-data",
            "MySingleplayerWorld/DIM-1/region/r.0.0.mca": b"nether-data",
            "MySingleplayerWorld/DIM1/region/r.0.0.mca": b"end-data",
            "MySingleplayerWorld/datapacks/dp/pack.mcmeta": b"{}",
        }
    )

    app = create_app(settings=tmp_settings, provider=FakeServerProvider())
    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)

        up_resp = client.post(
            "/api/servers/import/upload",
            headers={**ORIGIN, "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"},
            params={"filename": "MySingleplayerWorld.zip"},
            content=archive,
        )
        assert up_resp.status_code == 201
        assert up_resp.headers.get("Cache-Control") == "no-store"
        analysis = up_resp.json()
        assert analysis["import_kind"] == "world_only"
        assert analysis["source_world_layout"] == "vanilla_integrated"
        assert analysis["datapacks_count"] == 1
        assert analysis["suggested_name"] == "MySingleplayerWorld"

        fin_resp = client.post(
            f"/api/servers/import/{analysis['import_id']}/finalize",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={
                "name": "SP Import",
                "target_mode": "base",
                "mc_type": "PAPER",
                "mc_version": "1.21.4",
                "memory_mb": 2048,
                "auto_start": False,
                "accept_eula": True,
            },
        )
        assert fin_resp.status_code == 201
        server = fin_resp.json()
        server_id = server["id"]
        _wait_server_idle(client, server_id)

        server_dir = tmp_settings.data_dir / "servers" / server_id
        # Vanilla integrated world converted losslessly to Paper split layout!
        assert (server_dir / "world" / "level.dat").is_file()
        assert (server_dir / "world_nether" / "DIM-1" / "region" / "r.0.0.mca").is_file()
        assert (server_dir / "world_the_end" / "DIM1" / "region" / "r.0.0.mca").is_file()
        assert not (server_dir / "world" / "DIM-1").exists()
        assert not (server_dir / "world" / "DIM1").exists()
        assert (server_dir / "world" / "datapacks" / "dp" / "pack.mcmeta").is_file()

        props = (server_dir / "server.properties").read_text(encoding="utf-8")
        assert "level-name=world" in props
        assert "enable-rcon=true" in props
        assert "rcon.port=25575" in props
        assert "server-port=25565" in props
        assert not (tmp_settings.data_dir / "imports" / analysis["import_id"]).exists()


def test_full_server_tar_zst_paper_to_vanilla_and_hygiene_filtering(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    archive = _make_tar_bytes(
        {
            "server.properties": (
                b"motd=Imported Paper\n"
                b"level-name=survival\n"
                b"difficulty=hard\n"
                b"server-port=12345\n"
                b"rcon.password=old-leaked-password\n"
                b"management-server-secret=old-secret\n"
            ),
            "server.jar": b"malicious-jar",
            "start.sh": b"#!/bin/sh\nrm -rf /\n",
            "survival/level.dat": b"level",
            "survival/session.lock": b"lock",
            "survival_nether/DIM-1/region/r.0.0.mca": b"nether",
            "survival_the_end/DIM1/region/r.0.0.mca": b"end",
            "mods/custom-mod.jar": b"mod-bytes",
            "plugins/essentials.jar": b"plugin-bytes",
        },
        compress="zst",
    )

    app = create_app(settings=tmp_settings, provider=FakeServerProvider())
    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)

        up_resp = client.post(
            "/api/servers/import/upload",
            headers={**ORIGIN, "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"},
            params={"filename": "old-paper.tar.zst"},
            content=archive,
        )
        assert up_resp.status_code == 201
        analysis = up_resp.json()
        assert analysis["import_kind"] == "full_server"
        assert analysis["world_name"] == "survival"
        assert analysis["source_world_layout"] == "paper_split"
        assert analysis["mods_count"] == 1
        assert analysis["plugins_count"] == 1
        assert set(analysis["ignored_files"]) == {"server.jar", "start.sh"}
        assert analysis["detected_properties"]["motd"] == "Imported Paper"
        assert analysis["detected_properties"]["difficulty"] == "hard"
        assert "rcon.password" not in analysis["detected_properties"]

        fin_resp = client.post(
            f"/api/servers/import/{analysis['import_id']}/finalize",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={
                "name": "Vanilla Converted",
                "target_mode": "base",
                "mc_type": "VANILLA",
                "mc_version": "1.21.4",
                "memory_mb": 4096,
                "auto_start": False,
                "accept_eula": True,
            },
        )
        assert fin_resp.status_code == 201
        server_id = fin_resp.json()["id"]
        _wait_server_idle(client, server_id)

        server_dir = tmp_settings.data_dir / "servers" / server_id
        # Paper split world converted losslessly to Vanilla integrated layout!
        assert (server_dir / "survival" / "DIM-1" / "region" / "r.0.0.mca").is_file()
        assert (server_dir / "survival" / "DIM1" / "region" / "r.0.0.mca").is_file()
        assert not (server_dir / "survival_nether").exists()
        assert not (server_dir / "survival_the_end").exists()
        # Unsafe root binaries/scripts & session.lock removed, mods/plugins preserved.
        assert not (server_dir / "server.jar").exists()
        assert not (server_dir / "start.sh").exists()
        assert not (server_dir / "survival" / "session.lock").exists()
        assert (server_dir / "mods" / "custom-mod.jar").is_file()
        assert (server_dir / "plugins" / "essentials.jar").is_file()

        props = (server_dir / "server.properties").read_text(encoding="utf-8")
        assert "motd=Imported Paper" in props
        assert "difficulty=hard" in props
        assert "server-port=25565" in props
        assert "old-leaked-password" not in props
        assert "old-secret" not in props


def test_modpack_target_mode_keeps_world_and_player_lists_and_prunes_old_mods(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    archive = _make_tar_bytes(
        {
            "server.properties": b"motd=ATM10 World\ndifficulty=normal\nlevel-name=world\n",
            "whitelist.json": b'[{"uuid":"123","name":"Steve"}]',
            "ops.json": b"[]",
            "world/level.dat": b"level",
            "world/DIM-1/region/r.0.0.mca": b"nether",
            "mods/old-mod.jar": b"old-mod",
            "kubejs/server_scripts/script.js": b"old-script",
            "config/custom.toml": b"custom = true\n",
        },
        compress="gz",
    )

    app = create_app(settings=tmp_settings, provider=FakeServerProvider())
    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)

        up_resp = client.post(
            "/api/servers/import/upload",
            headers={**ORIGIN, "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"},
            params={"filename": "atm10-backup.tar.gz"},
            content=archive,
        )
        assert up_resp.status_code == 201
        import_id = up_resp.json()["import_id"]

        fin_resp = client.post(
            f"/api/servers/import/{import_id}/finalize",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={
                "name": "ATM10 Imported",
                "target_mode": "modpack",
                "mc_version": "1.21.1",
                "modpack_platform": "modrinth",
                "modpack_project_id": "abc123",
                "modpack_name": "All the Mods",
                "modpack_version_id": "v1.0",
                "modpack_version_name": "1.0.0",
                "keep_config_overrides": False,
                "memory_mb": 6144,
                "auto_start": False,
                "accept_eula": True,
            },
        )
        assert fin_resp.status_code == 201
        server = fin_resp.json()
        assert server["mc_type"] == "MODRINTH"
        assert server["modpack_platform"] == "modrinth"
        assert server["modpack_project_id"] == "abc123"
        _wait_server_idle(client, server["id"])

        server_dir = tmp_settings.data_dir / "servers" / server["id"]
        assert (server_dir / "world" / "level.dat").is_file()
        assert (server_dir / "whitelist.json").is_file()
        assert (server_dir / "ops.json").is_file()
        assert not (server_dir / "mods").exists()
        assert not (server_dir / "kubejs").exists()
        assert not (server_dir / "config").exists()

        audit_resp = client.get("/api/audit", params={"category": "server"})
        assert "server.imported" in audit_resp.text


def test_import_security_guards_zip_slip_symlinks_zip_bomb_csrf_and_ttl(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    tiny_extract_settings = tmp_settings.model_copy(update={"import_max_extract_mb": 1})
    app = create_app(settings=tiny_extract_settings, provider=FakeServerProvider())
    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)

        # CSRF required.
        assert (
            client.post(
                "/api/servers/import/upload",
                headers={**ORIGIN, "Content-Type": "application/octet-stream"},
                params={"filename": "world.zip"},
                content=b"abc",
            ).status_code
            == 403
        )

        # Zip-slip blocked.
        zip_slip = _make_zip_bytes({"../../etc/passwd": b"root:x:0:0:"})
        assert (
            client.post(
                "/api/servers/import/upload",
                headers={
                    **ORIGIN,
                    "X-CSRF-Token": csrf,
                    "Content-Type": "application/octet-stream",
                },
                params={"filename": "evil.zip"},
                content=zip_slip,
            ).status_code
            == 400
        )

        # ZIP symlink blocked.
        sym_buf = io.BytesIO()
        with zipfile.ZipFile(sym_buf, "w") as zf:
            zi = zipfile.ZipInfo("link.txt")
            zi.create_system = 3
            zi.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(zi, "/etc/passwd")
        assert (
            client.post(
                "/api/servers/import/upload",
                headers={
                    **ORIGIN,
                    "X-CSRF-Token": csrf,
                    "Content-Type": "application/octet-stream",
                },
                params={"filename": "symlink.zip"},
                content=sym_buf.getvalue(),
            ).status_code
            == 400
        )

        # TAR symlink blocked.
        tar_sym_buf = io.BytesIO()
        with tarfile.open(fileobj=tar_sym_buf, mode="w:gz") as tf:
            info = tarfile.TarInfo("evil-link")
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            tf.addfile(info)
        assert (
            client.post(
                "/api/servers/import/upload",
                headers={
                    **ORIGIN,
                    "X-CSRF-Token": csrf,
                    "Content-Type": "application/octet-stream",
                },
                params={"filename": "symlink.tar.gz"},
                content=tar_sym_buf.getvalue(),
            ).status_code
            == 400
        )

        # Zip-bomb (> 1 MB extracted) triggers 413 and cleans up staging.
        bomb = _make_zip_bytes({"level.dat": b"a", "big.bin": b"0" * (1024 * 1024 + 4096)})
        assert (
            client.post(
                "/api/servers/import/upload",
                headers={
                    **ORIGIN,
                    "X-CSRF-Token": csrf,
                    "Content-Type": "application/octet-stream",
                },
                params={"filename": "bomb.zip"},
                content=bomb,
            ).status_code
            == 413
        )
        imports_dir = tiny_extract_settings.data_dir / "imports"
        assert list(imports_dir.iterdir()) == []

        # Valid upload + explicit discard cleans up staging.
        valid = _make_zip_bytes({"level.dat": b"ok"})
        ok_up = client.post(
            "/api/servers/import/upload",
            headers={**ORIGIN, "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"},
            params={"filename": "valid.zip"},
            content=valid,
        )
        assert ok_up.status_code == 201
        imp_id = ok_up.json()["import_id"]
        assert (imports_dir / imp_id).is_dir()

        del_resp = client.delete(
            f"/api/servers/import/{imp_id}",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
        )
        assert del_resp.status_code == 204
        assert not (imports_dir / imp_id).exists()

        # TTL cleanup removes expired orphaned staging directories.
        stale = imports_dir / "imp_0123456789abcdef"
        stale.mkdir(parents=True, exist_ok=True)
        old_ts = time.time() - (180 * 60)
        os.utime(stale, (old_ts, old_ts))
        assert cleanup_expired_imports(tiny_extract_settings.data_dir, 120) == 1
        assert not stale.exists()


def test_import_insufficient_disk_space_and_zip_errors_return_clean_status(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import server_import
    from app.services.backup_archive import InsufficientSpaceError

    app = create_app(settings=tmp_settings, provider=FakeServerProvider())
    archive = _make_zip_bytes({"world/level.dat": b"level"})

    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)
        imports_dir = tmp_settings.data_dir / "imports"

        # 1. Pre-upload / pre-extraction insufficient free space -> HTTP 507 with clear detail.
        def _fake_check_free_space(*_args: object, **_kwargs: object) -> int:
            raise InsufficientSpaceError("Insufficient disk space")

        monkeypatch.setattr(server_import, "check_free_space", _fake_check_free_space)
        monkeypatch.setattr(server_import, "get_free_disk_bytes", lambda _path: 512 * 1024 * 1024)
        low_space_resp = client.post(
            "/api/servers/import/upload",
            headers={**ORIGIN, "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"},
            params={"filename": "atm10.zip"},
            content=archive,
        )
        assert low_space_resp.status_code == 507
        assert "Insufficient disk space" in low_space_resp.json()["detail"]
        assert list(imports_dir.iterdir()) == []

        monkeypatch.undo()

        # 2. Mid-extraction ENOSPC -> HTTP 507 and clean staging/temp removal.
        def _raise_enospc(*_args: object, **_kwargs: object) -> object:
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(zipfile.ZipFile, "open", _raise_enospc)
        enospc_resp = client.post(
            "/api/servers/import/upload",
            headers={**ORIGIN, "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"},
            params={"filename": "atm10.zip"},
            content=archive,
        )
        assert enospc_resp.status_code == 507
        assert "Insufficient disk space" in enospc_resp.json()["detail"]
        assert list(imports_dir.iterdir()) == []

        # 3. Unsupported ZIP compression method -> HTTP 400 (never HTTP 500).
        def _raise_unsupported(*_args: object, **_kwargs: object) -> object:
            raise NotImplementedError("That compression method is not supported")

        monkeypatch.setattr(zipfile.ZipFile, "open", _raise_unsupported)
        unsupported_resp = client.post(
            "/api/servers/import/upload",
            headers={**ORIGIN, "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"},
            params={"filename": "atm10.zip"},
            content=archive,
        )
        assert unsupported_resp.status_code == 400
        assert "unsupported compression" in unsupported_resp.json()["detail"].lower()
        assert list(imports_dir.iterdir()) == []


def test_import_preserves_playerdata_mtime_for_zip_and_tar_zst(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.services.server_import import _zip_info_mtime

    player_uuid = "069a79f4-44e9-4726-a5be-fca90e38aaf5"

    # Build ZIP with explicit playerdata timestamp + an out-of-range 1979 timestamp check
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("world/level.dat", b"\x1f\x8b\x08\x00level")
        zf.writestr("server.properties", b"motd=Imported\n")
        dat_info = zipfile.ZipInfo(
            filename=f"world/playerdata/{player_uuid}.dat",
            date_time=(2024, 5, 10, 12, 30, 0),
        )
        zf.writestr(dat_info, b"player-nbt")
    zip_bytes = zip_buf.getvalue()

    bad_zip_info = zipfile.ZipInfo(filename="bad.dat")
    # Invalid month/day tuple must return None cleanly
    bad_zip_info.date_time = (2024, 99, 99, 0, 0, 0)
    assert _zip_info_mtime(bad_zip_info) is None

    # Build TAR.ZST with explicit playerdata mtime
    tar_mtime = 1_715_344_200
    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w") as tf:
        for name, data, mtime in [
            ("world/level.dat", b"\x1f\x8b\x08\x00level", tar_mtime),
            ("server.properties", b"motd=TarImported\n", tar_mtime),
            (f"world/playerdata/{player_uuid}.dat", b"player-nbt", tar_mtime),
        ]:
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            info.mtime = mtime
            tf.addfile(info, io.BytesIO(data))
    tar_zst_bytes = zstd.ZstdCompressor(level=3).compress(tar_buf.getvalue())

    app = create_app(settings=tmp_settings, provider=FakeServerProvider())
    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)

        for filename, payload, expected_ts in [
            ("zip-import.zip", zip_bytes, 1_715_344_200.0),
            ("tar-import.tar.zst", tar_zst_bytes, float(tar_mtime)),
        ]:
            up_resp = client.post(
                "/api/servers/import/upload",
                headers={
                    **ORIGIN,
                    "X-CSRF-Token": csrf,
                    "Content-Type": "application/octet-stream",
                },
                params={"filename": filename},
                content=payload,
            )
            assert up_resp.status_code == 201
            import_id = up_resp.json()["import_id"]

            fin_resp = client.post(
                f"/api/servers/import/{import_id}/finalize",
                headers={**ORIGIN, "X-CSRF-Token": csrf},
                json={
                    "name": filename,
                    "target_mode": "base",
                    "mc_type": "VANILLA",
                    "mc_version": "1.21.4",
                    "memory_mb": 2048,
                    "accept_eula": True,
                    "auto_start": False,
                },
            )
            assert fin_resp.status_code == 201
            server_id = fin_resp.json()["id"]
            _wait_server_idle(client, server_id)

            restored_dat = (
                tmp_settings.data_dir
                / "servers"
                / server_id
                / "world"
                / "playerdata"
                / f"{player_uuid}.dat"
            )
            assert restored_dat.is_file()
            assert abs(restored_dat.stat().st_mtime - expected_ts) <= 2.0


def test_import_suggestion_detection_and_untrusted_metadata_filtering(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import gzip
    import json
    import struct

    def _nbt_str(s: str) -> bytes:
        b = s.encode("utf-8")
        return struct.pack(">H", len(b)) + b

    def _build_level_dat(ver: str) -> bytes:
        ver_c = bytes([8]) + _nbt_str("Name") + _nbt_str(ver) + b"\x00"
        data_c = bytes([10]) + _nbt_str("Version") + ver_c + b"\x00"
        root_c = bytes([10]) + _nbt_str("Data") + data_c + b"\x00"
        return gzip.compress(bytes([10]) + _nbt_str("") + root_c + b"\x00")

    provider = FakeServerProvider()
    app = create_app(settings=tmp_settings, provider=provider)
    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _bootstrap_client(client, caplog)

        # 1. Valid .voxelpod-meta.json -> high-confidence suggestion + stripped on finalize
        meta_bytes = json.dumps(
            {
                "schema_version": 1,
                "voxelpod_version": "0.2.6",
                "created_at": "2026-12-24T12:00:00Z",
                "mc_type": "PAPER",
                "mc_version": "1.21.4",
                "image": "itzg/minecraft-server:java21",
            }
        ).encode("utf-8")
        vp_zip = _make_zip_bytes(
            {
                ".voxelpod-meta.json": meta_bytes,
                "world/level.dat": _build_level_dat("1.21.4"),
            }
        )
        up1 = client.post(
            "/api/servers/import/upload",
            headers={**ORIGIN, "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"},
            params={"filename": "vp-backup.zip"},
            content=vp_zip,
        )
        assert up1.status_code == 201
        sug1 = up1.json()["suggestion"]
        assert sug1["source"] == "voxelpod_backup"
        assert sug1["mc_type"] == "PAPER"
        assert sug1["mc_version"] == "1.21.4"
        assert sug1["image"] == "itzg/minecraft-server:java21"

        fin1 = client.post(
            f"/api/servers/import/{up1.json()['import_id']}/finalize",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={
                "name": "Restored Import",
                "target_mode": "base",
                "mc_type": "PAPER",
                "mc_version": "1.21.4",
                "memory_mb": 2048,
                "accept_eula": True,
                "auto_start": False,
            },
        )
        assert fin1.status_code == 201
        srv1_id = fin1.json()["id"]
        _wait_server_idle(client, srv1_id)
        assert not (tmp_settings.data_dir / "servers" / srv1_id / ".voxelpod-meta.json").exists()

        # 2. Malicious/tampered .voxelpod-meta.json (forbidden image) falls back to level.dat
        evil_meta = json.dumps(
            {
                "schema_version": 1,
                "created_at": "2026-12-24T12:00:00Z",
                "mc_type": "VANILLA",
                "mc_version": "1.21.4",
                "image": "evil.registry/rootkit:latest",
            }
        ).encode("utf-8")
        evil_zip = _make_zip_bytes(
            {
                ".voxelpod-meta.json": evil_meta,
                "world/level.dat": _build_level_dat("1.21.3"),
                "config/paper-global.yml": b"proxies: {}",
            }
        )
        up2 = client.post(
            "/api/servers/import/upload",
            headers={**ORIGIN, "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"},
            params={"filename": "tampered.zip"},
            content=evil_zip,
        )
        assert up2.status_code == 201
        sug2 = up2.json()["suggestion"]
        assert sug2["source"] == "world_and_loader"
        assert sug2["mc_type"] == "PAPER"
        assert sug2["mc_version"] == "1.21.3"
        assert sug2["image"] == "itzg/minecraft-server:java21"

        # 3. Modrinth manifest detection
        mr_zip = _make_zip_bytes(
            {
                "modrinth.index.json": json.dumps(
                    {
                        "name": "Fabulously Optimized",
                        "versionId": "6.2.0",
                        "dependencies": {"minecraft": "1.21.1", "fabric-loader": "0.16.0"},
                    }
                ).encode("utf-8"),
                "world/level.dat": _build_level_dat("1.21.1"),
            }
        )
        up3 = client.post(
            "/api/servers/import/upload",
            headers={**ORIGIN, "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"},
            params={"filename": "mr.zip"},
            content=mr_zip,
        )
        assert up3.status_code == 201
        sug3 = up3.json()["suggestion"]
        assert sug3["source"] == "modpack_manifest"
        assert sug3["mc_type"] == "FABRIC"
        assert sug3["mc_version"] == "1.21.1"
        assert sug3["modpack_platform"] == "modrinth"
        assert sug3["modpack_name"] == "Fabulously Optimized"
