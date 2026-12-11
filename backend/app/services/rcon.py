"""Minimal async Source RCON protocol client (no subprocess/shell)."""

from __future__ import annotations

import asyncio
import struct

SERVERDATA_RESPONSE_VALUE = 0
SERVERDATA_EXECCOMMAND = 2
SERVERDATA_AUTH_RESPONSE = 2
SERVERDATA_AUTH = 3

MAX_PACKET_SIZE = 1024 * 1024  # 1 MiB safety cap


class RconError(RuntimeError):
    """Raised when an RCON communication or protocol error occurs."""


class RconAuthError(RconError):
    """Raised when RCON authentication fails."""


def _encode_packet(request_id: int, packet_type: int, payload: str) -> bytes:
    payload_bytes = payload.encode("utf-8")
    body = struct.pack("<ii", request_id, packet_type) + payload_bytes + b"\x00\x00"
    return struct.pack("<i", len(body)) + body


async def _read_packet(reader: asyncio.StreamReader) -> tuple[int, int, str]:
    header = await reader.readexactly(4)
    (length,) = struct.unpack("<i", header)
    if length < 10 or length > MAX_PACKET_SIZE:
        raise RconError(f"Invalid RCON packet length: {length}")

    body = await reader.readexactly(length)
    request_id, packet_type = struct.unpack("<ii", body[:8])
    payload = body[8:-2].decode("utf-8", errors="replace")
    return request_id, packet_type, payload


async def send_rcon_command(
    host: str,
    port: int,
    password: str,
    command: str,
    *,
    timeout_seconds: float = 10.0,
) -> str:
    """Authenticate and execute a single RCON command asynchronously."""
    if not command.strip():
        raise ValueError("RCON command must not be empty.")

    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=timeout_seconds,
        )
    except (OSError, TimeoutError) as exc:
        raise RconError(f"Failed to connect to RCON at {host}:{port}: {exc}") from exc

    try:
        writer.write(_encode_packet(1, SERVERDATA_AUTH, password))
        await asyncio.wait_for(writer.drain(), timeout=timeout_seconds)

        # Some RCON servers emit an empty RESPONSE_VALUE before AUTH_RESPONSE.
        auth_id, auth_type, _ = await asyncio.wait_for(
            _read_packet(reader),
            timeout=timeout_seconds,
        )
        if auth_type == SERVERDATA_RESPONSE_VALUE:
            auth_id, auth_type, _ = await asyncio.wait_for(
                _read_packet(reader),
                timeout=timeout_seconds,
            )

        if auth_type != SERVERDATA_AUTH_RESPONSE or auth_id == -1:
            raise RconAuthError("RCON authentication failed.")

        writer.write(_encode_packet(2, SERVERDATA_EXECCOMMAND, command))
        await asyncio.wait_for(writer.drain(), timeout=timeout_seconds)

        resp_id, _, resp_payload = await asyncio.wait_for(
            _read_packet(reader),
            timeout=timeout_seconds,
        )
        if resp_id != 2:
            raise RconError(f"Unexpected RCON response ID: {resp_id}")
        return resp_payload
    except TimeoutError as exc:
        raise RconError(f"RCON request timed out after {timeout_seconds}s.") from exc
    except asyncio.IncompleteReadError as exc:
        raise RconError("RCON connection closed unexpectedly.") from exc
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass
