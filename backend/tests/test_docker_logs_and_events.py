"""Unit tests for Docker log demuxing, event parsing, and extended DockerItzgProvider."""

from __future__ import annotations

import json
import struct
from collections.abc import AsyncIterator
from pathlib import Path

import httpx

from app.providers.docker_itzg import (
    DockerItzgProvider,
    demux_docker_log_stream,
    parse_docker_event,
)


def _frame(stream_type: int, payload: bytes) -> bytes:
    return struct.pack(">BxxxI", stream_type, len(payload)) + payload


def _make_provider(tmp_path: Path, handler: object) -> DockerItzgProvider:
    data_dir = tmp_path / "data"
    (data_dir / "servers").mkdir(parents=True, exist_ok=True)
    return DockerItzgProvider(
        proxy_url="http://socket-proxy:2375",
        data_dir=data_dir,
        host_data_dir="/srv/voxelpod",
        transport=httpx.MockTransport(handler),  # type: ignore[arg-type]
    )


async def test_demux_docker_log_stream_handles_fragmentation_and_utf8() -> None:
    raw_stream = (
        _frame(1, b"[Server thread/INFO]: Starting\r\n")
        + _frame(2, "[WARN]: Umlaut äöü\n".encode())
        + _frame(1, b"Last partial line")
    )

    async def chunk_gen() -> AsyncIterator[bytes]:
        # Split across 5-byte chunks so headers and UTF-8 bytes cross boundaries.
        for idx in range(0, len(raw_stream), 5):
            yield raw_stream[idx : idx + 5]

    lines = [line async for line in demux_docker_log_stream(chunk_gen())]
    assert lines == [
        "[Server thread/INFO]: Starting",
        "[WARN]: Umlaut äöü",
        "Last partial line",
    ]


async def test_demux_docker_log_stream_tty_raw_fallback() -> None:
    async def raw_gen() -> AsyncIterator[bytes]:
        yield b"Plain TTY line 1\r\nPlain TTY "
        yield b"line 2\n"

    lines = [line async for line in demux_docker_log_stream(raw_gen())]
    assert lines == ["Plain TTY line 1", "Plain TTY line 2"]


def test_parse_docker_event() -> None:
    raw = json.dumps(
        {
            "Type": "container",
            "Action": "health_status: healthy",
            "Actor": {
                "ID": "cid-abc",
                "Attributes": {"voxelpod.managed": "true", "voxelpod.server_id": "srv_1"},
            },
        }
    )
    ev = parse_docker_event(raw)
    assert ev is not None
    assert ev.action == "health_status: healthy"
    assert ev.container_id == "cid-abc"
    assert ev.server_id == "srv_1"
    assert ev.health_status == "healthy"

    # Unmanaged event is ignored.
    assert parse_docker_event(json.dumps({"Action": "start", "Actor": {"ID": "x"}})) is None


async def test_provider_extended_methods(tmp_path: Path) -> None:
    called_pull = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called_pull
        if request.url.path == "/v1.47/images/json":
            return httpx.Response(200, json=[{"Id": "sha256:abc"}])
        if request.url.path == "/v1.47/images/create":
            called_pull = True
            return httpx.Response(200, text='{"status":"ok"}\n')
        if request.url.path == "/v1.47/containers/cid-1/json":
            return httpx.Response(
                200,
                json={"Config": {"Labels": {"voxelpod.managed": "true"}}},
            )
        if request.url.path == "/v1.47/containers/cid-1/restart":
            return httpx.Response(204)
        if request.url.path == "/v1.47/containers/json":
            if "filters" in request.url.params:
                return httpx.Response(
                    200,
                    json=[
                        {
                            "Id": "cid-1",
                            "Names": ["/voxelpod-mc-srv_1"],
                            "State": "running",
                            "Status": "Up 1 minute",
                            "Labels": {"voxelpod.managed": "true", "voxelpod.server_id": "srv_1"},
                        }
                    ],
                )
            return httpx.Response(
                200,
                json=[{"Id": "other", "Ports": [{"PublicPort": 25565}, {"PublicPort": 8080}]}],
            )
        if request.url.path == "/v1.47/containers/cid-1/logs":
            return httpx.Response(200, content=_frame(1, b"Done (1.2s)!\n"))
        if request.url.path == "/v1.47/events":
            line = json.dumps(
                {
                    "Action": "start",
                    "Actor": {"ID": "cid-1", "Attributes": {"voxelpod.server_id": "srv_1"}},
                }
            )
            return httpx.Response(200, text=f"{line}\n")
        return httpx.Response(404)

    provider = _make_provider(tmp_path, handler)
    try:
        await provider.ensure_image("itzg/minecraft-server:latest")
        assert called_pull is False

        await provider.restart_server("cid-1")
        managed = await provider.list_managed_containers()
        assert len(managed) == 1
        assert managed[0].server_id == "srv_1"

        ports = await provider.list_used_docker_ports()
        assert ports == {25565, 8080}

        logs = [line async for line in provider.stream_logs("cid-1", tail=50, follow=False)]
        assert logs == ["Done (1.2s)!"]

        events = [ev async for ev in provider.watch_events()]
        assert len(events) == 1
        assert events[0].action == "start"
    finally:
        await provider.aclose()
