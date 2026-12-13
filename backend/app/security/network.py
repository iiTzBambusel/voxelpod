"""Trusted-proxy IP resolution, HTTPS detection, and Origin verification."""

from __future__ import annotations

import ipaddress
from urllib.parse import urlparse

from starlette.requests import HTTPConnection

from app.config import IPNetwork, Settings

type IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


def _parse_ip(raw: str | None) -> IPAddress | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    try:
        return ipaddress.ip_address(cleaned)
    except ValueError:
        return None


def _is_trusted_proxy(ip: IPAddress | None, trusted_networks: tuple[IPNetwork, ...]) -> bool:
    if ip is None or not trusted_networks:
        return False
    return any(ip in network for network in trusted_networks)


def get_client_ip(request: HTTPConnection, settings: Settings) -> str:
    """Resolve the client IP, honoring X-Forwarded-For only from trusted proxies."""
    peer_host = request.client.host if request.client else None
    peer_ip = _parse_ip(peer_host)
    trusted = settings.trusted_proxy_networks

    if not _is_trusted_proxy(peer_ip, trusted):
        return peer_host or "unknown"

    forwarded_for = request.headers.get("x-forwarded-for", "")
    if not forwarded_for:
        return str(peer_ip)

    hops = [_parse_ip(part) for part in forwarded_for.split(",")]
    valid_hops = [hop for hop in hops if hop is not None]
    if not valid_hops:
        return str(peer_ip)

    # Walk right-to-left skipping known trusted proxy hops.
    for hop in reversed(valid_hops):
        if not _is_trusted_proxy(hop, trusted):
            return str(hop)
    return str(valid_hops[0])


def is_https_request(request: HTTPConnection, settings: Settings) -> bool:
    """Determine if the client connection used HTTPS/WSS (directly or via trusted proxy)."""
    if request.url.scheme.lower() in {"https", "wss"}:
        return True

    peer_host = request.client.host if request.client else None
    peer_ip = _parse_ip(peer_host)
    if not _is_trusted_proxy(peer_ip, settings.trusted_proxy_networks):
        return False

    forwarded_proto = request.headers.get("x-forwarded-proto", "")
    first_proto = forwarded_proto.split(",")[0].strip().lower()
    return first_proto == "https"


def should_set_secure_cookie(request: HTTPConnection, settings: Settings) -> bool:
    """Determine the Secure flag for session cookies."""
    if settings.cookie_secure == "true":
        return True
    if settings.cookie_secure == "false":
        return False
    return is_https_request(request, settings)


def normalize_origin(raw_url: str) -> str | None:
    """Normalize an Origin or Referer URL into 'scheme://host[:port]'."""
    cleaned = raw_url.strip()
    if not cleaned or cleaned.lower() == "null":
        return None
    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        return None
    host = parsed.hostname.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port = parsed.port
    except ValueError:
        return None
    if port is None or (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


def get_allowed_origins(request: HTTPConnection, settings: Settings) -> set[str]:
    """Build the set of allowed same-origin / configured public origins."""
    allowed: set[str] = set()
    scheme = "https" if is_https_request(request, settings) else "http"
    host_header = request.headers.get("host", "").strip()
    if host_header:
        derived = normalize_origin(f"{scheme}://{host_header}")
        if derived:
            allowed.add(derived)
    if settings.public_origin:
        allowed.add(settings.public_origin)
    return allowed


def verify_request_origin(request: HTTPConnection, settings: Settings) -> bool:
    """Verify that a mutating request carries a matching Origin or Referer header."""
    raw_origin = request.headers.get("origin") or request.headers.get("referer")
    if not raw_origin:
        return False
    normalized = normalize_origin(raw_origin)
    if normalized is None:
        return False
    return normalized in get_allowed_origins(request, settings)


def verify_websocket_origin(connection: HTTPConnection, settings: Settings) -> bool:
    """Verify that a WebSocket handshake carries an explicit, allowed Origin header."""
    raw_origin = connection.headers.get("origin")
    if not raw_origin:
        return False
    normalized = normalize_origin(raw_origin)
    if normalized is None:
        return False
    return normalized in get_allowed_origins(connection, settings)
