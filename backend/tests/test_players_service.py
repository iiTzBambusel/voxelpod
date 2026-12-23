"""Unit and security tests for player schemas, file helpers, playtime, and Mojang proxy."""

from __future__ import annotations

import base64
import json
import os
import stat
from pathlib import Path

import httpx
import pytest

from app.schemas.player import (
    compute_offline_uuid,
    normalize_mc_uuid,
    validate_mc_reason,
    validate_mc_username,
)
from app.security.paths import PathSecurityError
from app.services.mojang import (
    MAX_SKIN_BYTES,
    PNG_SIGNATURE,
    MojangPlayerNotFoundError,
    MojangProfileService,
    MojangUpstreamError,
    validate_mojang_texture_url,
)
from app.services.players import (
    MAX_PLAYER_JSON_BYTES,
    PlayerValidationError,
    _DiskSnapshot,
    _find_local_uuid,
    avatar_url_for_uuid,
    parse_playtime_seconds,
    parse_rcon_list_output,
    read_json_list_file,
    read_playerdata_last_seen,
    read_stats_playtime,
    write_json_list_file,
)


def test_validate_mc_username_blocks_injection_and_selectors() -> None:
    assert validate_mc_username("  Steve_01 ") == "Steve_01"
    assert validate_mc_username("a") == "a"
    assert validate_mc_username("SixteenCharName1") == "SixteenCharName1"

    invalid = [
        "",
        "   ",
        "@a",
        "@p",
        "Steve @a",
        "Steve;op",
        "Steve\nop Notch",
        "Steve\rban",
        "Steve\x00",
        "TooLongUsername17",
        "bad-name",
        "bad.name",
    ]
    for candidate in invalid:
        with pytest.raises(ValueError):
            validate_mc_username(candidate)


def test_validate_mc_reason_blocks_control_chars() -> None:
    assert validate_mc_reason(None) is None
    assert validate_mc_reason("   ") is None
    assert validate_mc_reason("  Griefing spawn!  ") == "Griefing spawn!"
    assert validate_mc_reason("x" * 256) == "x" * 256

    for bad in ("line1\nline2", "cr\rhere", "tab\there", "null\x00byte", "del\x7f", "x" * 257):
        with pytest.raises(ValueError):
            validate_mc_reason(bad)


def test_uuid_normalization_and_offline_uuidv3() -> None:
    assert (
        normalize_mc_uuid("069A79F444E94726A5BEFCA90E38AAF5")
        == "069a79f4-44e9-4726-a5be-fca90e38aaf5"
    )
    assert (
        normalize_mc_uuid("069a79f4-44e9-4726-a5be-fca90e38aaf5")
        == "069a79f4-44e9-4726-a5be-fca90e38aaf5"
    )
    with pytest.raises(ValueError):
        normalize_mc_uuid("not-a-uuid")

    offline_notch = compute_offline_uuid("Notch")
    assert offline_notch == "b50ad385-829d-3141-a216-7e7d7539ba7f"
    assert avatar_url_for_uuid(offline_notch) is None
    assert (
        avatar_url_for_uuid("069a79f4-44e9-4726-a5be-fca90e38aaf5")
        == "/api/players/avatar/069a79f4-44e9-4726-a5be-fca90e38aaf5"
    )


def test_parse_rcon_list_output_variants() -> None:
    assert parse_rcon_list_output("There are 0 of a max of 20 players online:") == (0, 20, [])

    parsed_uuids = parse_rcon_list_output(
        "\x1b[32mThere are 2 of a max of 20 players online: "
        "§aNotch (069a79f4-44e9-4726-a5be-fca90e38aaf5), "
        "Alex_99 (ec561538-f3fd-461d-aff5-086b22154bce)\x1b[0m"
    )
    assert parsed_uuids == (
        2,
        20,
        [
            ("Notch", "069a79f4-44e9-4726-a5be-fca90e38aaf5"),
            ("Alex_99", "ec561538-f3fd-461d-aff5-086b22154bce"),
        ],
    )

    parsed_plain = parse_rcon_list_output("There are 1/10 players online: Steve")
    assert parsed_plain == (1, 10, [("Steve", None)])
    assert parse_rcon_list_output("Unknown command") is None


def test_parse_playtime_seconds_all_minecraft_formats() -> None:
    # MC 1.17+
    assert (
        parse_playtime_seconds({"stats": {"minecraft:custom": {"minecraft:play_time": 72000}}})
        == 3600
    )
    # MC 1.13 - 1.16.5
    assert (
        parse_playtime_seconds({"stats": {"minecraft:custom": {"minecraft:play_one_minute": 1200}}})
        == 60
    )
    # MC <= 1.12.2
    assert parse_playtime_seconds({"stat.playOneMinute": 200}) == 10

    assert (
        parse_playtime_seconds({"stats": {"minecraft:custom": {"minecraft:play_time": True}}})
        is None
    )
    assert (
        parse_playtime_seconds({"stats": {"minecraft:custom": {"minecraft:play_time": -5}}}) is None
    )
    assert parse_playtime_seconds("not-a-dict") is None


def test_player_file_helpers_atomic_and_path_guards(tmp_path: Path) -> None:
    server_dir = tmp_path / "srv"
    server_dir.mkdir()

    write_json_list_file(
        server_dir,
        "whitelist.json",
        [{"uuid": "069a79f4-44e9-4726-a5be-fca90e38aaf5", "name": "Notch"}],
    )
    target = server_dir / "whitelist.json"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert not any(p.name.startswith(".voxelpod-players.tmp.") for p in server_dir.iterdir())
    assert read_json_list_file(server_dir, "whitelist.json") == [
        {"uuid": "069a79f4-44e9-4726-a5be-fca90e38aaf5", "name": "Notch"}
    ]

    # Symlink rejection
    outside = tmp_path / "outside.json"
    outside.write_text("[]", encoding="utf-8")
    (server_dir / "ops.json").symlink_to(outside)
    with pytest.raises(PathSecurityError):
        read_json_list_file(server_dir, "ops.json")

    # Oversized JSON rejection
    big = server_dir / "usercache.json"
    big.write_bytes(b" " * (MAX_PLAYER_JSON_BYTES + 1))
    with pytest.raises(PlayerValidationError):
        read_json_list_file(server_dir, "usercache.json")


def test_playerdata_and_stats_escape_and_symlink_guards(tmp_path: Path) -> None:
    server_dir = tmp_path / "srv"
    uuid1 = "069a79f4-44e9-4726-a5be-fca90e38aaf5"
    uuid2 = "ec561538-f3fd-461d-aff5-086b22154bce"

    playerdata = server_dir / "world" / "playerdata"
    stats_dir = server_dir / "world" / "stats"
    playerdata.mkdir(parents=True)
    stats_dir.mkdir(parents=True)

    dat1 = playerdata / f"{uuid1}.dat"
    dat1.write_bytes(b"nbt")
    os.utime(dat1, (1700000000, 1700000000))

    outside_dat = tmp_path / "secret.dat"
    outside_dat.write_bytes(b"secret")
    (playerdata / f"{uuid2}.dat").symlink_to(outside_dat)

    last_seen = read_playerdata_last_seen(server_dir, "world")
    assert list(last_seen.keys()) == [uuid1]
    assert int(last_seen[uuid1].timestamp()) == 1700000000

    # Stats: valid, corrupt, and symlinked
    (stats_dir / f"{uuid1}.json").write_text(
        json.dumps({"stats": {"minecraft:custom": {"minecraft:play_time": 24000}}}),
        encoding="utf-8",
    )
    outside_stats = tmp_path / "outside-stats.json"
    outside_stats.write_text("{}", encoding="utf-8")
    (stats_dir / f"{uuid2}.json").symlink_to(outside_stats)

    playtimes = read_stats_playtime(server_dir, "world", {uuid1, uuid2})
    assert playtimes == {uuid1: 1200}

    # Corrupt stats JSON is safely ignored
    (stats_dir / f"{uuid1}.json").write_text("{corrupt", encoding="utf-8")
    assert read_stats_playtime(server_dir, "world", {uuid1}) == {}

    # Path traversal in level-name is safely skipped
    assert read_playerdata_last_seen(server_dir, "../escape") == {}
    assert read_stats_playtime(server_dir, "../escape", {uuid1}) == {}


def test_validate_mojang_texture_url_ssrf_guards() -> None:
    hex_hash = "a" * 64
    assert (
        validate_mojang_texture_url(f"http://textures.minecraft.net/texture/{hex_hash}")
        == f"https://textures.minecraft.net/texture/{hex_hash}"
    )

    bad_urls = [
        f"ftp://textures.minecraft.net/texture/{hex_hash}",
        f"https://evil.example.com/texture/{hex_hash}",
        f"https://textures.minecraft.net.evil.com/texture/{hex_hash}",
        f"https://user@textures.minecraft.net/texture/{hex_hash}",
        f"https://textures.minecraft.net:8443/texture/{hex_hash}",
        f"https://textures.minecraft.net/texture/{hex_hash}?foo=1",
        "https://textures.minecraft.net/other/path",
        "https://textures.minecraft.net/texture/not-hex!",
    ]
    for bad in bad_urls:
        with pytest.raises(ValueError):
            validate_mojang_texture_url(bad)


@pytest.mark.asyncio
async def test_mojang_profile_service_lookup_skin_ssrf_and_cache() -> None:
    calls: list[str] = []
    valid_png = PNG_SIGNATURE + b"\x00" * 32
    tex_hash = "b" * 64
    encoded_tex = base64.b64encode(
        json.dumps(
            {"textures": {"SKIN": {"url": f"http://textures.minecraft.net/texture/{tex_hash}"}}}
        ).encode("utf-8")
    ).decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.host == "api.mojang.com":
            if request.url.path.lower().endswith("/notch"):
                return httpx.Response(
                    200,
                    json={"id": "069a79f444e94726a5befca90e38aaf5", "name": "Notch"},
                )
            if request.url.path.lower().endswith("/ghostplayer"):
                return httpx.Response(404, json={"errorMessage": "Not found"})
            return httpx.Response(500)
        if request.url.host == "sessionserver.mojang.com":
            if "069a79f444e94726a5befca90e38aaf5" in request.url.path:
                return httpx.Response(
                    200,
                    json={"properties": [{"name": "textures", "value": encoded_tex}]},
                )
            if "11111111111141118111111111111111" in request.url.path:
                # Malicious texture host in session response
                evil_tex = base64.b64encode(
                    json.dumps(
                        {"textures": {"SKIN": {"url": "https://127.0.0.1/secret.png"}}}
                    ).encode("utf-8")
                ).decode("ascii")
                return httpx.Response(
                    200,
                    json={"properties": [{"name": "textures", "value": evil_tex}]},
                )
            return httpx.Response(404)
        if request.url.host == "textures.minecraft.net":
            if request.url.path == f"/texture/{tex_hash}":
                return httpx.Response(200, content=valid_png)
            if request.url.path == f"/texture/{'c' * 64}":
                return httpx.Response(302, headers={"Location": "http://169.254.169.254/"})
        return httpx.Response(404)

    svc = MojangProfileService(transport=httpx.MockTransport(handler))
    try:
        # Profile lookup + cache hit
        assert await svc.resolve_username("notch") == (
            "Notch",
            "069a79f4-44e9-4726-a5be-fca90e38aaf5",
        )
        assert await svc.resolve_username("Notch") == (
            "Notch",
            "069a79f4-44e9-4726-a5be-fca90e38aaf5",
        )
        assert sum(1 for c in calls if "api.mojang.com" in c) == 1

        # Negative cache
        with pytest.raises(MojangPlayerNotFoundError):
            await svc.resolve_username("GhostPlayer")
        with pytest.raises(MojangPlayerNotFoundError):
            await svc.resolve_username("GhostPlayer")
        assert sum(1 for c in calls if "GhostPlayer" in c) == 1

        # Upstream error
        with pytest.raises(MojangUpstreamError):
            await svc.resolve_username("ServerErrorUser")

        # Offline UUIDv3 makes 0 outbound requests
        offline_uuid = compute_offline_uuid("OfflineUser")
        before_calls = len(calls)
        assert await svc.get_skin_png(offline_uuid) is None
        assert len(calls) == before_calls

        # Valid skin fetch + cache hit
        png = await svc.get_skin_png("069a79f4-44e9-4726-a5be-fca90e38aaf5")
        assert png == valid_png
        png_cached = await svc.get_skin_png("069a79f4-44e9-4726-a5be-fca90e38aaf5")
        assert png_cached == valid_png
        assert sum(1 for c in calls if "textures.minecraft.net" in c) == 1

        # SSRF host in session payload is blocked before texture download
        assert await svc.get_skin_png("11111111-1111-4111-8111-111111111111") is None
        assert not any("127.0.0.1" in c for c in calls)
    finally:
        await svc.aclose()


@pytest.mark.asyncio
async def test_mojang_skin_rejects_oversized_and_non_png() -> None:
    tex_hash = "d" * 64
    encoded_tex = base64.b64encode(
        json.dumps(
            {"textures": {"SKIN": {"url": f"https://textures.minecraft.net/texture/{tex_hash}"}}}
        ).encode("utf-8")
    ).decode("ascii")

    mode = {"kind": "oversized"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "sessionserver.mojang.com":
            return httpx.Response(
                200,
                json={"properties": [{"name": "textures", "value": encoded_tex}]},
            )
        if mode["kind"] == "oversized":
            return httpx.Response(200, content=PNG_SIGNATURE + b"x" * (MAX_SKIN_BYTES + 10))
        return httpx.Response(200, content=b"<html>not a png</html>")

    svc = MojangProfileService(transport=httpx.MockTransport(handler))
    try:
        assert await svc.get_skin_png("22222222-2222-4222-8222-222222222222") is None
        mode["kind"] = "non_png"
        assert await svc.get_skin_png("33333333-3333-4333-8333-333333333333") is None
    finally:
        await svc.aclose()


def test_find_local_uuid_respects_online_mode() -> None:
    online_uuid = "3bf6ad79-9006-4eb2-90da-988faedde96c"
    offline_uuid = compute_offline_uuid("Bambusel")

    snapshot_offline = _DiskSnapshot(
        online_mode=False,
        whitelist_enabled=False,
        enforce_whitelist=False,
        max_players=20,
        op_permission_level=4,
        level_name="world",
        whitelist=[],
        ops=[{"uuid": online_uuid, "name": "Bambusel"}],
        banned=[],
        usercache=[],
        playerdata_last_seen={},
        stats_playtime={},
    )
    assert _find_local_uuid(snapshot_offline, "Bambusel") is None

    snapshot_offline.usercache = [{"uuid": offline_uuid, "name": "Bambusel"}]
    assert _find_local_uuid(snapshot_offline, "Bambusel") == ("Bambusel", offline_uuid)

    snapshot_online = _DiskSnapshot(
        online_mode=True,
        whitelist_enabled=False,
        enforce_whitelist=False,
        max_players=20,
        op_permission_level=4,
        level_name="world",
        whitelist=[],
        ops=[{"uuid": online_uuid, "name": "Bambusel"}],
        banned=[],
        usercache=[{"uuid": offline_uuid, "name": "Bambusel"}],
        playerdata_last_seen={},
        stats_playtime={},
    )
    assert _find_local_uuid(snapshot_online, "Bambusel") == ("Bambusel", online_uuid)
