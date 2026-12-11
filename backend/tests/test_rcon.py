"""Unit tests for the async Source RCON client."""

from __future__ import annotations

import asyncio
import struct

import pytest

from app.services.rcon import (
    SERVERDATA_AUTH,
    SERVERDATA_AUTH_RESPONSE,
    SERVERDATA_EXECCOMMAND,
    SERVERDATA_RESPONSE_VALUE,
    RconAuthError,
    RconError,
    _encode_packet,
    send_rcon_command,
)


async def _start_mock_rcon_server(
    expected_password: str,
    reply_text: str = "There are 0 of a max of 20 players online:",
) -> tuple[asyncio.Server, int]:
    async def handle_client(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            while True:
                header = await reader.readexactly(4)
                (length,) = struct.unpack("<i", header)
                body = await reader.readexactly(length)
                req_id, pkt_type = struct.unpack("<ii", body[:8])
                payload = body[8:-2].decode("utf-8")

                if pkt_type == SERVERDATA_AUTH:
                    if payload == expected_password:
                        writer.write(_encode_packet(req_id, SERVERDATA_RESPONSE_VALUE, ""))
                        writer.write(_encode_packet(req_id, SERVERDATA_AUTH_RESPONSE, ""))
                    else:
                        writer.write(_encode_packet(-1, SERVERDATA_AUTH_RESPONSE, ""))
                    await writer.drain()
                elif pkt_type == SERVERDATA_EXECCOMMAND:
                    writer.write(_encode_packet(req_id, SERVERDATA_RESPONSE_VALUE, reply_text))
                    await writer.drain()
        except asyncio.IncompleteReadError:
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle_client, "127.0.0.1", 0)
    port = int(server.sockets[0].getsockname()[1])
    return server, port


async def test_rcon_command_succeeds() -> None:
    server, port = await _start_mock_rcon_server("correct-horse-battery-staple")
    try:
        async with server:
            response = await send_rcon_command(
                "127.0.0.1",
                port,
                "correct-horse-battery-staple",
                "list",
            )
            assert "players online" in response
    finally:
        server.close()


async def test_rcon_auth_failure_raises() -> None:
    server, port = await _start_mock_rcon_server("expected-secret")
    try:
        async with server:
            with pytest.raises(RconAuthError):
                await send_rcon_command("127.0.0.1", port, "wrong-secret", "list")
    finally:
        server.close()


async def test_rcon_connection_error_raises() -> None:
    with pytest.raises(RconError):
        await send_rcon_command("127.0.0.1", 65432, "secret", "list", timeout_seconds=1.0)
