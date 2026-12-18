"""Unit and security tests for Stage 5a per-server file explorer and inline editor."""

from __future__ import annotations

import io
import os
import re
import time
import zipfile
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.config import Settings
from app.main import create_app
from app.models.server import Server
from app.providers.fake import FakeServerProvider

ORIGIN = {"Origin": "http://localhost:8000"}
BASE_URL = "http://localhost:8000"


async def _set_runtime_state(app: FastAPI, server_id: str, state: str) -> None:
    async with app.state.session_factory() as db:
        await db.execute(update(Server).where(Server.id == server_id).values(runtime_state=state))
        await db.commit()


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


def _create_server(client: TestClient, csrf: str, name: str = "FilesTestSrv") -> str:
    resp = client.post(
        "/api/servers",
        headers={**ORIGIN, "X-CSRF-Token": csrf},
        json={
            "name": name,
            "mc_type": "VANILLA",
            "mc_version": "1.21.4",
            "memory_mb": 2048,
            "accept_eula": True,
        },
    )
    assert resp.status_code == 201
    server_id = str(resp.json()["id"])
    for _ in range(50):
        detail = client.get(f"/api/servers/{server_id}")
        assert detail.status_code == 200
        if detail.json()["active_operation"] == "none":
            return server_id
        time.sleep(0.02)
    raise AssertionError("Server did not finish creating in time.")


def _seed_server_files(data_dir: Path, server_id: str) -> Path:
    server_dir = data_dir / "servers" / server_id
    server_dir.mkdir(parents=True, exist_ok=True)
    (server_dir / ".voxelpod-rcon-secret").write_text("super-secret-rcon", encoding="utf-8")
    (server_dir / ".voxelpod-cf-api-key").write_text("super-secret-cf", encoding="utf-8")
    (server_dir / ".voxelpod-upload.tmp.deadbeef").write_text("temp", encoding="utf-8")
    (server_dir / ".rcon-cli.env").write_text("RCON_PASSWORD=secret\n", encoding="utf-8")
    (server_dir / ".rcon-cli.yaml").write_text("password: secret\n", encoding="utf-8")
    (server_dir / "server.properties").write_text(
        "motd=Test Server\n"
        "level-name=myworld\n"
        "rcon.password=ultra-secret-pw\n"
        "management-server-secret=top-secret\n"
        "server-port=25565\n",
        encoding="utf-8",
    )
    (server_dir / "config").mkdir(exist_ok=True)
    (server_dir / "config" / "mod.toml").write_text("enabled = true\nmax = 10\n", encoding="utf-8")
    (server_dir / "mods").mkdir(exist_ok=True)
    (server_dir / "mods" / "example.jar").write_bytes(b"PK\x03\x04\x00\x00binary-jar")
    (server_dir / "myworld").mkdir(exist_ok=True)
    (server_dir / "myworld" / "level.dat").write_bytes(b"\x1f\x8b\x08\x00world-nbt")
    return server_dir


def test_list_sorting_breadcrumbs_world_flags_and_missing_dir(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app(settings=tmp_settings, provider=FakeServerProvider())
    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)
        server_id = _create_server(client, csrf)

        # Before server directory exists on disk, root returns exists=False cleanly.
        empty_resp = client.get(f"/api/servers/{server_id}/files")
        assert empty_resp.status_code == 200
        assert empty_resp.headers.get("Cache-Control") == "no-store"
        empty_data = empty_resp.json()
        assert empty_data["exists"] is False
        assert empty_data["entries"] == []
        assert empty_data["max_upload_bytes"] == 1024 * 1024 * 1024

        _seed_server_files(tmp_settings.data_dir, server_id)

        root_resp = client.get(f"/api/servers/{server_id}/files")
        assert root_resp.status_code == 200
        data = root_resp.json()
        assert data["exists"] is True
        assert data["world_name"] == "myworld"
        assert data["read_only_mode"] is False

        names = [entry["name"] for entry in data["entries"]]
        # Internal .voxelpod-* and .rcon-cli.* files must never appear.
        assert all(not name.startswith(".voxelpod-") for name in names)
        assert all(not name.startswith(".rcon-cli.") for name in names)
        # Directories sorted before files.
        assert names == ["config", "mods", "myworld", "server.properties"]

        by_name = {entry["name"]: entry for entry in data["entries"]}
        assert by_name["myworld"]["is_world_path"] is True
        assert by_name["mods"]["is_world_path"] is False
        assert by_name["server.properties"]["read_only"] is True
        assert by_name["server.properties"]["managed_hint"] == "config_editor"
        assert by_name["server.properties"]["editable"] is False

        sub_resp = client.get(f"/api/servers/{server_id}/files", params={"path": "config"})
        assert sub_resp.status_code == 200
        sub_data = sub_resp.json()
        assert sub_data["current_path"] == "config"
        assert [c["name"] for c in sub_data["breadcrumbs"]] == ["Server Root", "config"]
        assert sub_data["entries"][0]["name"] == "mod.toml"
        assert sub_data["entries"][0]["editable"] is True


def test_path_traversal_and_symlink_escapes_blocked(
    tmp_settings: Settings,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    outside_file = tmp_path / "host-secret.txt"
    outside_file.write_text("host-secret-data", encoding="utf-8")
    outside_dir = tmp_path / "outside-dir"
    outside_dir.mkdir()
    (outside_dir / "leak.txt").write_text("leak", encoding="utf-8")

    app = create_app(settings=tmp_settings, provider=FakeServerProvider())
    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)
        server_id = _create_server(client, csrf)
        server_dir = _seed_server_files(tmp_settings.data_dir, server_id)

        os.symlink(outside_file, server_dir / "escape.txt")
        os.symlink(outside_dir, server_dir / "escape-dir")

        # Symlinks are invisible in listing.
        listing = client.get(f"/api/servers/{server_id}/files").json()
        listed_names = {entry["name"] for entry in listing["entries"]}
        assert "escape.txt" not in listed_names
        assert "escape-dir" not in listed_names

        # Symlink access blocked across read/write/download/zip.
        assert (
            client.get(
                f"/api/servers/{server_id}/files/content",
                params={"path": "escape.txt"},
            ).status_code
            == 400
        )
        assert (
            client.get(
                f"/api/servers/{server_id}/files/download",
                params={"path": "escape.txt"},
            ).status_code
            == 400
        )
        assert (
            client.post(
                f"/api/servers/{server_id}/files/download-zip",
                headers={**ORIGIN, "X-CSRF-Token": csrf},
                json={"paths": ["escape-dir"]},
            ).status_code
            == 400
        )

        # Traversal attempts blocked across all endpoints.
        for bad_path in ("../app", "config/../../etc/passwd", "/etc/passwd", "a\\b", "bad\x00path"):
            assert (
                client.get(f"/api/servers/{server_id}/files", params={"path": bad_path}).status_code
                == 400
            )
            assert (
                client.get(
                    f"/api/servers/{server_id}/files/content", params={"path": bad_path}
                ).status_code
                == 400
            )
            assert (
                client.get(
                    f"/api/servers/{server_id}/files/download", params={"path": bad_path}
                ).status_code
                == 400
            )
            assert (
                client.put(
                    f"/api/servers/{server_id}/files/content",
                    headers={**ORIGIN, "X-CSRF-Token": csrf},
                    json={"path": bad_path, "content": "x"},
                ).status_code
                == 400
            )
            assert (
                client.post(
                    f"/api/servers/{server_id}/files/mkdir",
                    headers={**ORIGIN, "X-CSRF-Token": csrf},
                    json={"path": bad_path, "name": "test"},
                ).status_code
                == 400
            )
            assert (
                client.post(
                    f"/api/servers/{server_id}/files/rename",
                    headers={**ORIGIN, "X-CSRF-Token": csrf},
                    json={"path": bad_path, "new_name": "test"},
                ).status_code
                == 400
            )
            assert (
                client.delete(
                    f"/api/servers/{server_id}/files",
                    headers={**ORIGIN, "X-CSRF-Token": csrf},
                    params={"path": bad_path},
                ).status_code
                == 400
            )


def test_internal_secrets_and_server_properties_protection(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app(settings=tmp_settings, provider=FakeServerProvider())
    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)
        server_id = _create_server(client, csrf)
        _seed_server_files(tmp_settings.data_dir, server_id)

        # Internal .voxelpod-* and .rcon-cli.* files are hidden (404 on read, 403 on write).
        for secret_name in (
            ".voxelpod-rcon-secret",
            ".voxelpod-cf-api-key",
            ".voxelpod-upload.tmp.deadbeef",
            ".rcon-cli.env",
            ".rcon-cli.yaml",
        ):
            assert (
                client.get(
                    f"/api/servers/{server_id}/files/content", params={"path": secret_name}
                ).status_code
                == 404
            )
            assert (
                client.get(
                    f"/api/servers/{server_id}/files/download", params={"path": secret_name}
                ).status_code
                == 404
            )
            assert (
                client.delete(
                    f"/api/servers/{server_id}/files",
                    headers={**ORIGIN, "X-CSRF-Token": csrf},
                    params={"path": secret_name},
                ).status_code
                == 403
            )
            assert (
                client.post(
                    f"/api/servers/{server_id}/files/upload",
                    headers={
                        **ORIGIN,
                        "X-CSRF-Token": csrf,
                        "Content-Type": "application/octet-stream",
                    },
                    params={"filename": secret_name},
                    content=b"hijack",
                ).status_code
                == 403
            )

        # server.properties preview is read-only and sanitized.
        props_content = client.get(
            f"/api/servers/{server_id}/files/content",
            params={"path": "server.properties"},
        )
        assert props_content.status_code == 200
        props_json = props_content.json()
        assert props_json["writable"] is False
        assert props_json["read_only_reason"] == "managed_config_editor"
        assert props_json["managed_hint"] == "config_editor"
        assert "ultra-secret-pw" not in props_json["content"]
        assert "top-secret" not in props_json["content"]
        assert "motd=Test Server" in props_json["content"]

        # Raw download of server.properties is also sanitized with attachment header.
        props_dl = client.get(
            f"/api/servers/{server_id}/files/download",
            params={"path": "server.properties"},
        )
        assert props_dl.status_code == 200
        assert "attachment;" in props_dl.headers.get("Content-Disposition", "")
        assert props_dl.headers.get("X-Content-Type-Options") == "nosniff"
        assert b"ultra-secret-pw" not in props_dl.content
        assert b"top-secret" not in props_dl.content

        # Mutations to server.properties are forbidden (403).
        assert (
            client.put(
                f"/api/servers/{server_id}/files/content",
                headers={**ORIGIN, "X-CSRF-Token": csrf},
                json={"path": "server.properties", "content": "motd=hacked\n"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/servers/{server_id}/files/upload",
                headers={
                    **ORIGIN,
                    "X-CSRF-Token": csrf,
                    "Content-Type": "application/octet-stream",
                },
                params={"filename": "server.properties", "overwrite": "true"},
                content=b"motd=hacked\n",
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/servers/{server_id}/files/rename",
                headers={**ORIGIN, "X-CSRF-Token": csrf},
                json={"path": "server.properties", "new_name": "server.properties.bak"},
            ).status_code
            == 403
        )
        assert (
            client.delete(
                f"/api/servers/{server_id}/files",
                headers={**ORIGIN, "X-CSRF-Token": csrf},
                params={"path": "server.properties"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/servers/{server_id}/files/bulk-delete",
                headers={**ORIGIN, "X-CSRF-Token": csrf},
                json={"paths": ["config/mod.toml", "server.properties"]},
            ).status_code
            == 403
        )
        # Ensure bulk-delete did not partially delete config/mod.toml when one path was forbidden.
        assert (tmp_settings.data_dir / "servers" / server_id / "config" / "mod.toml").exists()


def test_inline_editor_binary_and_size_guards_and_audit_redaction(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app(settings=tmp_settings, provider=FakeServerProvider())
    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)
        server_id = _create_server(client, csrf)
        server_dir = _seed_server_files(tmp_settings.data_dir, server_id)

        # Read and save mod config.
        read_resp = client.get(
            f"/api/servers/{server_id}/files/content",
            params={"path": "config/mod.toml"},
        )
        assert read_resp.status_code == 200
        assert read_resp.json()["writable"] is True
        assert "enabled = true" in read_resp.json()["content"]

        secret_cfg_line = "api_token = 'my-super-secret-mod-token-12345'\n"
        save_resp = client.put(
            f"/api/servers/{server_id}/files/content",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={"path": "config/mod.toml", "content": secret_cfg_line},
        )
        assert save_resp.status_code == 200
        assert (server_dir / "config" / "mod.toml").read_text(encoding="utf-8") == secret_cfg_line

        # Audit log must never contain the edited file content.
        audit_resp = client.get("/api/audit", params={"category": "files"})
        assert audit_resp.status_code == 200
        audit_text = audit_resp.text
        assert "file.edited" in audit_text
        assert "my-super-secret-mod-token-12345" not in audit_text

        # Binary file rejected (415).
        assert (
            client.get(
                f"/api/servers/{server_id}/files/content",
                params={"path": "mods/example.jar"},
            ).status_code
            == 415
        )

        # File > 1 MiB rejected (413).
        (server_dir / "config" / "huge.txt").write_bytes(b"a" * (1_048_576 + 10))
        assert (
            client.get(
                f"/api/servers/{server_id}/files/content",
                params={"path": "config/huge.txt"},
            ).status_code
            == 413
        )
        assert (
            client.put(
                f"/api/servers/{server_id}/files/content",
                headers={**ORIGIN, "X-CSRF-Token": csrf},
                json={"path": "config/mod.toml", "content": "b" * (1_048_576 + 10)},
            ).status_code
            == 413
        )


def test_running_server_is_strictly_read_only(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app(settings=tmp_settings, provider=FakeServerProvider())
    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)
        server_id = _create_server(client, csrf)
        _seed_server_files(tmp_settings.data_dir, server_id)

        start_resp = client.post(
            f"/api/servers/{server_id}/start",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
        )
        assert start_resp.status_code == 200

        # Read operations still work while running.
        listing = client.get(f"/api/servers/{server_id}/files").json()
        assert listing["read_only_mode"] is True
        assert listing["runtime_state"] == "running"

        content = client.get(
            f"/api/servers/{server_id}/files/content",
            params={"path": "config/mod.toml"},
        ).json()
        assert content["writable"] is False
        assert content["read_only_reason"] == "server_running"

        assert (
            client.get(
                f"/api/servers/{server_id}/files/download",
                params={"path": "config/mod.toml"},
            ).status_code
            == 200
        )

        # All write operations must return 409 Conflict while running.
        assert (
            client.post(
                f"/api/servers/{server_id}/files/upload",
                headers={
                    **ORIGIN,
                    "X-CSRF-Token": csrf,
                    "Content-Type": "application/octet-stream",
                },
                params={"filename": "new.txt"},
                content=b"hello",
            ).status_code
            == 409
        )
        assert (
            client.put(
                f"/api/servers/{server_id}/files/content",
                headers={**ORIGIN, "X-CSRF-Token": csrf},
                json={"path": "config/mod.toml", "content": "x=1\n"},
            ).status_code
            == 409
        )
        assert (
            client.post(
                f"/api/servers/{server_id}/files/mkdir",
                headers={**ORIGIN, "X-CSRF-Token": csrf},
                json={"path": "", "name": "plugins"},
            ).status_code
            == 409
        )
        assert (
            client.post(
                f"/api/servers/{server_id}/files/rename",
                headers={**ORIGIN, "X-CSRF-Token": csrf},
                json={"path": "config/mod.toml", "new_name": "mod2.toml"},
            ).status_code
            == 409
        )
        assert (
            client.delete(
                f"/api/servers/{server_id}/files",
                headers={**ORIGIN, "X-CSRF-Token": csrf},
                params={"path": "config/mod.toml"},
            ).status_code
            == 409
        )
        assert (
            client.post(
                f"/api/servers/{server_id}/files/bulk-delete",
                headers={**ORIGIN, "X-CSRF-Token": csrf},
                json={"paths": ["config/mod.toml"]},
            ).status_code
            == 409
        )

        # Crashed servers must remain writable so users can fix broken mods/configs.
        assert client.portal is not None
        client.portal.call(_set_runtime_state, app, server_id, "crashed")
        crashed_listing = client.get(f"/api/servers/{server_id}/files").json()
        assert crashed_listing["read_only_mode"] is False
        assert (
            client.post(
                f"/api/servers/{server_id}/files/mkdir",
                headers={**ORIGIN, "X-CSRF-Token": csrf},
                json={"path": "", "name": "crash-recovery-dir"},
            ).status_code
            == 201
        )


def test_streaming_upload_limits_nested_folders_and_overwrite(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    small_limit_settings = tmp_settings.model_copy(update={"file_max_upload_mb": 1})
    app = create_app(settings=small_limit_settings, provider=FakeServerProvider())
    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)
        server_id = _create_server(client, csrf)
        server_dir = _seed_server_files(small_limit_settings.data_dir, server_id)

        # Nested folder upload via relative_path.
        up_resp = client.post(
            f"/api/servers/{server_id}/files/upload",
            headers={**ORIGIN, "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"},
            params={
                "path": "myworld",
                "filename": "pack.mcmeta",
                "relative_path": "datapacks/my_pack/pack.mcmeta",
            },
            content=b'{"pack":{"pack_format":48}}',
        )
        assert up_resp.status_code == 201
        assert (server_dir / "myworld" / "datapacks" / "my_pack" / "pack.mcmeta").is_file()

        # Conflict without overwrite=true.
        conflict_resp = client.post(
            f"/api/servers/{server_id}/files/upload",
            headers={**ORIGIN, "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"},
            params={
                "path": "myworld",
                "filename": "pack.mcmeta",
                "relative_path": "datapacks/my_pack/pack.mcmeta",
            },
            content=b"new",
        )
        assert conflict_resp.status_code == 409

        # Overwrite=true succeeds.
        ok_overwrite = client.post(
            f"/api/servers/{server_id}/files/upload",
            headers={**ORIGIN, "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"},
            params={
                "path": "myworld",
                "filename": "pack.mcmeta",
                "relative_path": "datapacks/my_pack/pack.mcmeta",
                "overwrite": "true",
            },
            content=b"updated",
        )
        assert ok_overwrite.status_code == 201
        assert (
            server_dir / "myworld" / "datapacks" / "my_pack" / "pack.mcmeta"
        ).read_bytes() == b"updated"

        # Uploading into an existing folder merges contents without touching existing files.
        merge_resp = client.post(
            f"/api/servers/{server_id}/files/upload",
            headers={**ORIGIN, "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"},
            params={
                "path": "myworld",
                "filename": "new.json",
                "relative_path": "datapacks/my_pack/data/new.json",
            },
            content=b'{"merged":true}',
        )
        assert merge_resp.status_code == 201
        assert (
            server_dir / "myworld" / "datapacks" / "my_pack" / "pack.mcmeta"
        ).read_bytes() == b"updated"
        assert (
            server_dir / "myworld" / "datapacks" / "my_pack" / "data" / "new.json"
        ).read_bytes() == b'{"merged":true}'

        # Exceeding 1 MB upload limit triggers 413 and leaves no leftover temp file.
        oversized = b"x" * (1024 * 1024 + 512)
        too_big = client.post(
            f"/api/servers/{server_id}/files/upload",
            headers={**ORIGIN, "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"},
            params={"path": "mods", "filename": "huge.jar"},
            content=oversized,
        )
        assert too_big.status_code == 413
        assert not (server_dir / "mods" / "huge.jar").exists()
        assert not any(
            p.name.startswith(".voxelpod-upload.tmp.") for p in (server_dir / "mods").iterdir()
        )


def test_zip64_folder_and_multiselect_downloads_plus_mkdir_rename_bulk_delete_and_csrf(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app(settings=tmp_settings, provider=FakeServerProvider())
    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)
        server_id = _create_server(client, csrf)
        server_dir = _seed_server_files(tmp_settings.data_dir, server_id)

        # CSRF check on mutating endpoints & bulk download-zip.
        assert (
            client.post(
                f"/api/servers/{server_id}/files/mkdir",
                headers=ORIGIN,
                json={"path": "", "name": "plugins"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/servers/{server_id}/files/download-zip",
                headers=ORIGIN,
                json={"paths": ["config"]},
            ).status_code
            == 403
        )

        # Server root ZIP64 download excludes secrets and sanitizes server.properties.
        root_zip_resp = client.get(f"/api/servers/{server_id}/files/download", params={"path": ""})
        assert root_zip_resp.status_code == 200
        assert root_zip_resp.headers.get("Content-Type") == "application/zip"
        assert "attachment;" in root_zip_resp.headers.get("Content-Disposition", "")
        with zipfile.ZipFile(io.BytesIO(root_zip_resp.content), "r") as zf:
            assert zf.testzip() is None
            names = set(zf.namelist())
            assert ".voxelpod-rcon-secret" not in names
            assert ".voxelpod-cf-api-key" not in names
            assert ".rcon-cli.env" not in names
            assert ".rcon-cli.yaml" not in names
            assert "config/mod.toml" in names
            assert "server.properties" in names
            props_bytes = zf.read("server.properties")
            assert b"ultra-secret-pw" not in props_bytes
            assert b"top-secret" not in props_bytes

        # Multi-select ZIP download deduplicates overlapping parent/child selections.
        bulk_zip = client.post(
            f"/api/servers/{server_id}/files/download-zip",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={"paths": ["config", "config/mod.toml", "mods/example.jar"]},
        )
        assert bulk_zip.status_code == 200
        with zipfile.ZipFile(io.BytesIO(bulk_zip.content), "r") as zf:
            assert zf.testzip() is None
            assert zf.namelist().count("config/mod.toml") == 1
            assert "mods/example.jar" in zf.namelist()

        # Mkdir, rename, and bulk-delete.
        mkdir_resp = client.post(
            f"/api/servers/{server_id}/files/mkdir",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={"path": "", "name": "plugins"},
        )
        assert mkdir_resp.status_code == 201
        assert (server_dir / "plugins").is_dir()

        ren_resp = client.post(
            f"/api/servers/{server_id}/files/rename",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={"path": "plugins", "new_name": "plugins-disabled"},
        )
        assert ren_resp.status_code == 200
        assert (server_dir / "plugins-disabled").is_dir()
        assert not (server_dir / "plugins").exists()

        bulk_del = client.post(
            f"/api/servers/{server_id}/files/bulk-delete",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={"paths": ["plugins-disabled", "mods/example.jar"]},
        )
        assert bulk_del.status_code == 200
        assert bulk_del.json()["deleted_count"] == 2
        assert not (server_dir / "plugins-disabled").exists()
        assert not (server_dir / "mods" / "example.jar").exists()
