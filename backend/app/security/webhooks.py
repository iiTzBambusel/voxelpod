"""SSRF-hardened Discord webhook URL validation, masking, and safe error classification."""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import parse_qsl, urlparse

import httpx

ALLOWED_DISCORD_HOSTS: frozenset[str] = frozenset({"discord.com", "discordapp.com"})
_WEBHOOK_PATH_RE = re.compile(r"^/api(?:/v\d+)?/webhooks/(\d{17,22})/([A-Za-z0-9._-]{30,128})$")
_THREAD_ID_RE = re.compile(r"^\d{17,22}$")
_MAX_WEBHOOK_URL_LENGTH = 512


class WebhookUrlError(ValueError):
    """Raised when a Discord webhook URL fails format or SSRF allowlist checks."""


def normalize_discord_webhook_url(raw_url: str) -> tuple[str, str]:
    """Validate and normalize a Discord webhook URL.

    Returns ``(normalized_url, masked_url)``. Legacy ``discordapp.com`` URLs are
    normalized to ``discord.com`` so requests never rely on HTTP redirects.
    """
    cleaned = raw_url.strip()
    if not cleaned:
        raise WebhookUrlError("Webhook URL must not be empty.")
    if len(cleaned) > _MAX_WEBHOOK_URL_LENGTH:
        raise WebhookUrlError("Webhook URL is too long.")
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in cleaned):
        raise WebhookUrlError("Webhook URL must not contain whitespace or control characters.")

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https":
        raise WebhookUrlError("Webhook URL must use HTTPS.")
    if parsed.username is not None or parsed.password is not None:
        raise WebhookUrlError("Webhook URL must not contain credentials.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise WebhookUrlError("Webhook URL contains an invalid port.") from exc
    if port is not None:
        raise WebhookUrlError("Webhook URL must not specify an explicit port.")
    if parsed.fragment:
        raise WebhookUrlError("Webhook URL must not contain a fragment.")

    hostname = (parsed.hostname or "").lower()
    if hostname not in ALLOWED_DISCORD_HOSTS:
        raise WebhookUrlError("Webhook URL host must be discord.com or discordapp.com.")

    match = _WEBHOOK_PATH_RE.fullmatch(parsed.path)
    if not match:
        raise WebhookUrlError(
            "Webhook URL must match https://discord.com/api/webhooks/<id>/<token>."
        )
    webhook_id, token = match.group(1), match.group(2)

    thread_suffix = ""
    if parsed.query:
        try:
            params = parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True)
        except ValueError as exc:
            raise WebhookUrlError("Webhook URL contains an invalid query string.") from exc
        if len(params) != 1 or params[0][0] != "thread_id":
            raise WebhookUrlError("Only the optional 'thread_id' query parameter is allowed.")
        thread_id = params[0][1]
        if not _THREAD_ID_RE.fullmatch(thread_id):
            raise WebhookUrlError("The 'thread_id' query parameter must be 17-22 digits.")
        thread_suffix = f"?thread_id={thread_id}"

    normalized = f"https://discord.com/api/webhooks/{webhook_id}/{token}{thread_suffix}"
    masked = f"https://discord.com/api/webhooks/{webhook_id}/••••••{token[-4:]}{thread_suffix}"
    return normalized, masked


def classify_delivery_error(exc: Exception) -> str:
    """Return a safe, URL-free error summary for a failed webhook delivery."""
    if isinstance(exc, httpx.TimeoutException):
        return "Request to Discord timed out."
    if isinstance(exc, httpx.ConnectError):
        return "Could not connect to Discord API."
    if isinstance(exc, httpx.TooManyRedirects):
        return "Discord redirect blocked."
    return "Failed to reach Discord API."


def classify_http_status_error(
    status_code: int,
) -> tuple[Literal["failed", "rate_limited"], str]:
    """Map a non-2xx Discord HTTP response code to a status and safe message."""
    if status_code == 429:
        return "rate_limited", "Rate-limited by Discord (HTTP 429)."
    if 300 <= status_code < 400:
        return "failed", f"Discord returned a redirect (HTTP {status_code}), which is blocked."
    if status_code in (401, 403):
        return "failed", f"Discord rejected the webhook credentials (HTTP {status_code})."
    if status_code == 404:
        return "failed", "Discord webhook not found (HTTP 404). It may have been deleted."
    return "failed", f"Discord returned HTTP {status_code}."
