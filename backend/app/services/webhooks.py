"""Encrypted Discord webhook management, Embed formatting, and async delivery."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import secrets
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import __version__
from app.config import Settings
from app.db.base import AppMeta
from app.models.server import Server
from app.models.webhook import Webhook
from app.schemas.webhook import (
    SERVER_EVENT_KEYS,
    SERVER_WEBHOOK_EVENT_OPTIONS,
    SYSTEM_EVENT_KEYS,
    SYSTEM_WEBHOOK_EVENT_OPTIONS,
    WebhookCreateRequest,
    WebhookDeliveryStatus,
    WebhookListResponse,
    WebhookOut,
    WebhookScope,
    WebhookTestResponse,
    WebhookUpdateRequest,
)
from app.security.crypto import SecretCipher
from app.security.webhooks import (
    WebhookUrlError,
    classify_delivery_error,
    classify_http_status_error,
    normalize_discord_webhook_url,
)
from app.services.secrets import (
    delete_encrypted_secret,
    get_encrypted_secret,
    set_encrypted_secret,
)

if TYPE_CHECKING:
    from app.services.resources import HostResourceMonitor
    from app.services.updates import UpdateCheckService

logger = logging.getLogger("voxelpod.webhooks")

MAX_WEBHOOKS_PER_SCOPE = 10
DEFAULT_SERVER_COOLDOWN_SECONDS = 60
DEFAULT_SYSTEM_COOLDOWN_SECONDS = 3600
WEBHOOK_LAST_NOTIFIED_VERSION_META_KEY = "webhook_last_notified_version"

_SAFE_USER_AGENT = f"VoxelPod/{__version__} (+https://github.com/iiTzBambusel/voxelpod)"
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

COLOR_GREEN = 0x10B981
COLOR_RED = 0xEF4444
COLOR_AMBER = 0xF59E0B
COLOR_VIOLET = 0x8B5CF6
COLOR_SLATE = 0x64748B


class WebhookNotFoundError(LookupError):
    """Raised when a requested webhook does not exist in the given scope."""


class WebhookServerNotFoundError(LookupError):
    """Raised when the target server for a server-scoped webhook does not exist."""


class WebhookValidationError(ValueError):
    """Raised when webhook URL, events, or configuration fail validation."""


class WebhookLimitError(ValueError):
    """Raised when the maximum number of webhooks for a scope is reached."""


def webhook_secret_key(webhook_id: str) -> str:
    """Return the app_secrets key name storing a webhook's encrypted Discord URL."""
    return f"webhook:{webhook_id}:url"


async def delete_server_webhook_secrets(db: AsyncSession, server_id: str) -> list[str]:
    """Delete encrypted webhook URL secrets for all webhooks belonging to a server."""
    ids = list(
        (await db.execute(select(Webhook.id).where(Webhook.server_id == server_id))).scalars().all()
    )
    for webhook_id in ids:
        await delete_encrypted_secret(db, webhook_secret_key(webhook_id))
    return ids


def _clean_embed_text(value: str, *, max_length: int) -> str:
    cleaned = _CONTROL_CHAR_RE.sub(" ", value).strip()
    if len(cleaned) <= max_length:
        return cleaned
    if max_length <= 3:
        return cleaned[:max_length]
    return f"{cleaned[: max_length - 3].rstrip()}..."


def _format_size(size_bytes: int | None) -> str:
    if size_bytes is None or size_bytes < 0:
        return "Unknown"
    value = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} TB"


def _build_discord_payload(
    *,
    title: str,
    description: str,
    color: int,
    fields: Sequence[tuple[str, str, bool]] = (),
    url: str | None = None,
) -> dict[str, Any]:
    """Build a sanitized Discord webhook payload respecting API limits and blocking mentions."""
    embed: dict[str, Any] = {
        "title": _clean_embed_text(title, max_length=256),
        "description": _clean_embed_text(description, max_length=1500),
        "color": color,
        "timestamp": datetime.now(UTC).isoformat(),
        "footer": {"text": "VoxelPod"},
    }
    if url:
        embed["url"] = url
    embed_fields: list[dict[str, Any]] = []
    for name, value, inline in fields[:10]:
        clean_name = _clean_embed_text(name, max_length=256)
        clean_val = _clean_embed_text(value, max_length=512)
        if clean_name and clean_val:
            embed_fields.append({"name": clean_name, "value": clean_val, "inline": inline})
    if embed_fields:
        embed["fields"] = embed_fields

    return {
        "username": "VoxelPod",
        "allowed_mentions": {"parse": []},
        "embeds": [embed],
    }


def _validate_events_for_scope(scope: WebhookScope, events: list[str]) -> list[str]:
    allowed = SERVER_EVENT_KEYS if scope == "server" else SYSTEM_EVENT_KEYS
    invalid = [key for key in events if key not in allowed]
    if invalid:
        raise WebhookValidationError(
            f"Unsupported event(s) for {scope} webhook: {', '.join(sorted(invalid))}."
        )
    if not events:
        raise WebhookValidationError("Select at least one event.")
    return events


def _parse_events_json(raw: str) -> list[str]:
    try:
        loaded = json.loads(raw)
        if isinstance(loaded, list):
            return [str(item) for item in loaded if isinstance(item, str)]
    except (ValueError, TypeError):
        pass
    return []


class WebhookService:
    """Manages encrypted Discord webhooks and non-blocking event delivery."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        cipher: SecretCipher,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._cipher = cipher
        self._settings = settings
        timeout = settings.webhook_timeout_seconds
        self._client = httpx.AsyncClient(
            follow_redirects=False,
            timeout=httpx.Timeout(timeout, connect=min(4.0, timeout)),
            headers={
                "User-Agent": _SAFE_USER_AGENT,
                "Content-Type": "application/json",
            },
            transport=transport,
        )
        self._semaphore = asyncio.Semaphore(settings.webhook_max_concurrency)
        self._tasks: set[asyncio.Task[None]] = set()
        self._cooldowns: dict[tuple[str, str, str], float] = {}

    async def aclose(self) -> None:
        """Close the underlying HTTP client."""
        await self._client.aclose()

    def _track_task(self, coro: Any) -> None:
        task: asyncio.Task[None] = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def wait_for_tasks(self, timeout_seconds: float = 5.0) -> None:
        """Wait for pending webhook delivery tasks (primarily for tests)."""
        if not self._tasks:
            return
        pending = list(self._tasks)
        _, still_pending = await asyncio.wait(pending, timeout=timeout_seconds)
        for task in still_pending:
            task.cancel()
        if still_pending:
            await asyncio.gather(*still_pending, return_exceptions=True)

    async def shutdown(self) -> None:
        """Cancel and await any pending delivery tasks."""
        if not self._tasks:
            return
        pending = list(self._tasks)
        for task in pending:
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.gather(*pending, return_exceptions=True)

    def clear_cooldowns_for_webhooks(self, webhook_ids: Sequence[str]) -> None:
        """Drop in-memory cooldown entries for deleted webhook IDs."""
        if not webhook_ids:
            return
        target = set(webhook_ids)
        for key in [k for k in self._cooldowns if k[0] in target]:
            self._cooldowns.pop(key, None)

    async def _require_server_if_needed(
        self,
        db: AsyncSession,
        scope: WebhookScope,
        server_id: str | None,
    ) -> None:
        if scope == "server":
            if not server_id:
                raise WebhookServerNotFoundError("Server ID is required.")
            if await db.get(Server, server_id) is None:
                raise WebhookServerNotFoundError(f"Server '{server_id}' not found.")

    async def _get_scoped_webhook(
        self,
        db: AsyncSession,
        scope: WebhookScope,
        webhook_id: str,
        server_id: str | None,
    ) -> Webhook:
        row = await db.get(Webhook, webhook_id)
        if row is None or row.scope != scope:
            raise WebhookNotFoundError(f"Webhook '{webhook_id}' not found.")
        if scope == "server" and row.server_id != server_id:
            raise WebhookNotFoundError(f"Webhook '{webhook_id}' not found.")
        if scope == "system" and row.server_id is not None:
            raise WebhookNotFoundError(f"Webhook '{webhook_id}' not found.")
        return row

    async def list_webhooks(
        self,
        scope: WebhookScope,
        *,
        server_id: str | None = None,
    ) -> WebhookListResponse:
        """List webhooks configured for a server or system scope."""
        async with self._session_factory() as db:
            await self._require_server_if_needed(db, scope, server_id)
            stmt = select(Webhook).where(Webhook.scope == scope)
            if scope == "server":
                stmt = stmt.where(Webhook.server_id == server_id)
            else:
                stmt = stmt.where(Webhook.server_id.is_(None))
            stmt = stmt.order_by(Webhook.created_at.asc())
            rows = list((await db.execute(stmt)).scalars().all())

        options = (
            list(SERVER_WEBHOOK_EVENT_OPTIONS)
            if scope == "server"
            else list(SYSTEM_WEBHOOK_EVENT_OPTIONS)
        )
        default_cooldown = (
            DEFAULT_SERVER_COOLDOWN_SECONDS
            if scope == "server"
            else DEFAULT_SYSTEM_COOLDOWN_SECONDS
        )
        return WebhookListResponse(
            items=[WebhookOut.from_orm_model(row) for row in rows],
            available_events=options,
            max_webhooks=MAX_WEBHOOKS_PER_SCOPE,
            default_cooldown_seconds=default_cooldown,
        )

    async def create_webhook(
        self,
        scope: WebhookScope,
        payload: WebhookCreateRequest,
        *,
        server_id: str | None = None,
    ) -> WebhookOut:
        """Validate, encrypt, and persist a new Discord webhook."""
        events = _validate_events_for_scope(scope, payload.events)
        try:
            normalized_url, masked_url = normalize_discord_webhook_url(payload.url)
        except WebhookUrlError as exc:
            raise WebhookValidationError(str(exc)) from exc

        webhook_id = f"whk_{secrets.token_hex(6)}"
        async with self._session_factory() as db:
            await self._require_server_if_needed(db, scope, server_id)
            count_stmt = select(func.count(Webhook.id)).where(Webhook.scope == scope)
            if scope == "server":
                count_stmt = count_stmt.where(Webhook.server_id == server_id)
            else:
                count_stmt = count_stmt.where(Webhook.server_id.is_(None))
            current_count = int((await db.execute(count_stmt)).scalar_one())
            if current_count >= MAX_WEBHOOKS_PER_SCOPE:
                raise WebhookLimitError(
                    f"Maximum of {MAX_WEBHOOKS_PER_SCOPE} {scope} webhooks reached."
                )

            row = Webhook(
                id=webhook_id,
                scope=scope,
                server_id=server_id if scope == "server" else None,
                name=payload.name,
                url_masked=masked_url,
                events_json=json.dumps(events),
                cooldown_seconds=payload.cooldown_seconds,
                enabled=payload.enabled,
            )
            db.add(row)
            await set_encrypted_secret(
                db,
                self._cipher,
                webhook_secret_key(webhook_id),
                normalized_url,
            )
            await db.commit()
            await db.refresh(row)
            return WebhookOut.from_orm_model(row)

    async def update_webhook(
        self,
        scope: WebhookScope,
        webhook_id: str,
        payload: WebhookUpdateRequest,
        *,
        server_id: str | None = None,
    ) -> WebhookOut:
        """Update an existing webhook, preserving its encrypted URL if omitted."""
        normalized_url: str | None = None
        masked_url: str | None = None
        if payload.url is not None:
            try:
                normalized_url, masked_url = normalize_discord_webhook_url(payload.url)
            except WebhookUrlError as exc:
                raise WebhookValidationError(str(exc)) from exc

        events: list[str] | None = None
        if payload.events is not None:
            events = _validate_events_for_scope(scope, payload.events)

        async with self._session_factory() as db:
            await self._require_server_if_needed(db, scope, server_id)
            row = await self._get_scoped_webhook(db, scope, webhook_id, server_id)
            if payload.name is not None:
                row.name = payload.name
            if normalized_url is not None and masked_url is not None:
                row.url_masked = masked_url
                await set_encrypted_secret(
                    db,
                    self._cipher,
                    webhook_secret_key(webhook_id),
                    normalized_url,
                )
            if events is not None:
                row.events_json = json.dumps(events)
            if payload.cooldown_seconds is not None:
                row.cooldown_seconds = payload.cooldown_seconds
            if payload.enabled is not None:
                row.enabled = payload.enabled

            await db.commit()
            await db.refresh(row)
            return WebhookOut.from_orm_model(row)

    async def delete_webhook(
        self,
        scope: WebhookScope,
        webhook_id: str,
        *,
        server_id: str | None = None,
    ) -> WebhookOut:
        """Delete a webhook and its encrypted URL secret."""
        async with self._session_factory() as db:
            await self._require_server_if_needed(db, scope, server_id)
            row = await self._get_scoped_webhook(db, scope, webhook_id, server_id)
            snapshot = WebhookOut.from_orm_model(row)
            await delete_encrypted_secret(db, webhook_secret_key(webhook_id))
            await db.delete(row)
            await db.commit()
        self.clear_cooldowns_for_webhooks([webhook_id])
        return snapshot

    async def _post_to_discord(
        self,
        url: str,
        payload: dict[str, Any],
    ) -> tuple[bool, WebhookDeliveryStatus, int | None, str | None]:
        """Execute a single redirect-blocked POST request to Discord with leak-free errors."""
        try:
            response = await self._client.post(url, json=payload, follow_redirects=False)
        except httpx.HTTPError as exc:
            return False, "failed", None, classify_delivery_error(exc)

        if response.status_code in (200, 204):
            return True, "success", response.status_code, None

        delivery_status, detail = classify_http_status_error(response.status_code)
        return False, delivery_status, response.status_code, detail

    async def _record_delivery_result(
        self,
        webhook_id: str,
        *,
        status: WebhookDeliveryStatus,
        error: str | None,
        triggered_at: datetime,
    ) -> None:
        async with self._session_factory() as db:
            row = await db.get(Webhook, webhook_id)
            if row is None:
                return
            row.last_triggered_at = triggered_at
            row.last_status = status
            row.last_error = _clean_embed_text(error, max_length=300) if error else None
            await db.commit()

    async def test_webhook(
        self,
        scope: WebhookScope,
        webhook_id: str,
        *,
        server_id: str | None = None,
    ) -> WebhookTestResponse:
        """Send a synchronous test embed bypassing cooldown."""
        async with self._session_factory() as db:
            await self._require_server_if_needed(db, scope, server_id)
            row = await self._get_scoped_webhook(db, scope, webhook_id, server_id)
            webhook_name = row.name
            target_label = "System"
            if scope == "server" and server_id:
                srv = await db.get(Server, server_id)
                target_label = srv.name if srv is not None else server_id
            url = await get_encrypted_secret(db, self._cipher, webhook_secret_key(webhook_id))

        triggered_at = datetime.now(UTC)
        if not url:
            detail = "Stored webhook URL secret is missing."
            await self._record_delivery_result(
                webhook_id,
                status="failed",
                error=detail,
                triggered_at=triggered_at,
            )
            return WebhookTestResponse(
                ok=False,
                status="failed",
                http_status=None,
                detail=detail,
                triggered_at=triggered_at,
            )

        payload = _build_discord_payload(
            title="Test Notification",
            description=(
                f"This is a test message from VoxelPod confirming that webhook "
                f"**{webhook_name}** is working."
            ),
            color=COLOR_VIOLET,
            fields=(
                ("Scope", scope.capitalize(), True),
                ("Target", target_label, True),
            ),
        )
        ok, delivery_status, http_status, error_msg = await self._post_to_discord(url, payload)
        await self._record_delivery_result(
            webhook_id,
            status=delivery_status,
            error=error_msg,
            triggered_at=triggered_at,
        )
        detail = "Test message delivered to Discord." if ok else (error_msg or "Delivery failed.")
        return WebhookTestResponse(
            ok=ok,
            status=delivery_status,
            http_status=http_status,
            detail=detail,
            triggered_at=triggered_at,
        )

    def _schedule_dispatch(
        self,
        *,
        scope: WebhookScope,
        event_key: str,
        payload: dict[str, Any],
        server_id: str | None = None,
        dedupe_key: str = "",
    ) -> None:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        self._track_task(
            self._deliver_event(
                scope=scope,
                event_key=event_key,
                payload=payload,
                server_id=server_id,
                dedupe_key=dedupe_key,
            )
        )

    async def _deliver_event(
        self,
        *,
        scope: WebhookScope,
        event_key: str,
        payload: dict[str, Any],
        server_id: str | None = None,
        dedupe_key: str = "",
    ) -> None:
        try:
            targets: list[tuple[str, str, int]] = []
            now_mono = time.monotonic()
            async with self._session_factory() as db:
                stmt = select(Webhook).where(Webhook.scope == scope, Webhook.enabled.is_(True))
                if scope == "server":
                    stmt = stmt.where(Webhook.server_id == server_id)
                else:
                    stmt = stmt.where(Webhook.server_id.is_(None))
                rows = list((await db.execute(stmt)).scalars().all())
                for row in rows:
                    if event_key not in _parse_events_json(row.events_json):
                        continue
                    cooldown_key = (row.id, event_key, dedupe_key)
                    if row.cooldown_seconds > 0:
                        last_sent = self._cooldowns.get(cooldown_key)
                        if last_sent is not None and (now_mono - last_sent) < row.cooldown_seconds:
                            continue
                    url = await get_encrypted_secret(
                        db,
                        self._cipher,
                        webhook_secret_key(row.id),
                    )
                    if not url:
                        continue
                    self._cooldowns[cooldown_key] = now_mono
                    targets.append((row.id, url, row.cooldown_seconds))

            for webhook_id, url, _cooldown in targets:
                async with self._semaphore:
                    triggered_at = datetime.now(UTC)
                    ok, delivery_status, _http_status, error_msg = await self._post_to_discord(
                        url,
                        payload,
                    )
                    await self._record_delivery_result(
                        webhook_id,
                        status=delivery_status,
                        error=error_msg,
                        triggered_at=triggered_at,
                    )
                    if not ok:
                        logger.warning(
                            "Webhook delivery failed (id=%s, event=%s, status=%s): %s",
                            webhook_id,
                            event_key,
                            delivery_status,
                            error_msg,
                        )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Unexpected error while dispatching webhook event '%s'.", event_key)

    # --- Typed server event dispatchers ---

    def notify_server_started(self, server: Server) -> None:
        """Dispatch a server_started notification."""
        version = server.detected_mc_version or server.mc_version
        if server.modpack_platform:
            mp_name = server.modpack_name or server.modpack_project_id
            mp_ver = server.modpack_version_name or "Latest"
            version = f"{mp_name} ({mp_ver})"
        payload = _build_discord_payload(
            title=f"Server Started: {server.name}",
            description=f"Minecraft server **{server.name}** is starting up.",
            color=COLOR_GREEN,
            fields=(
                ("Type", server.mc_type.capitalize(), True),
                ("Version", version, True),
            ),
        )
        self._schedule_dispatch(
            scope="server",
            server_id=server.id,
            event_key="server_started",
            payload=payload,
        )

    def notify_server_stopped(self, server: Server) -> None:
        """Dispatch a server_stopped notification."""
        payload = _build_discord_payload(
            title=f"Server Stopped: {server.name}",
            description=f"Minecraft server **{server.name}** has been stopped cleanly.",
            color=COLOR_SLATE,
        )
        self._schedule_dispatch(
            scope="server",
            server_id=server.id,
            event_key="server_stopped",
            payload=payload,
        )

    def notify_server_restarted(self, server: Server) -> None:
        """Dispatch a server_restarted notification."""
        payload = _build_discord_payload(
            title=f"Server Restarted: {server.name}",
            description=f"Minecraft server **{server.name}** has been restarted.",
            color=COLOR_VIOLET,
        )
        self._schedule_dispatch(
            scope="server",
            server_id=server.id,
            event_key="server_restarted",
            payload=payload,
        )

    _CRASH_CAUSE_LABELS: dict[str, str] = {
        "container_oom": "Container Out of Memory (OOMKilled)",
        "java_heap_oom": "Java Heap OutOfMemoryError",
        "java_version_mismatch": "Java Version Mismatch",
        "eula_not_accepted": "EULA Not Accepted",
        "port_in_use": "Port Already in Use",
        "world_corrupt": "World / Session Lock Error",
        "mod_or_plugin_error": "Mod / Plugin Error",
        "startup_failed": "Startup / Download Error",
        "unknown": "Unexpected Exit",
    }

    def notify_server_crashed(
        self,
        server: Server,
        *,
        exit_code: int | None,
        cause_code: str | None = None,
        oom_killed: bool = False,
        cause_summary: str | None = None,
    ) -> None:
        """Dispatch a server_crashed notification with detected crash cause."""
        code_text = str(exit_code) if exit_code is not None else "Unknown"
        resolved_cause = cause_code or ("container_oom" if oom_killed else "unknown")
        cause_label = self._CRASH_CAUSE_LABELS.get(resolved_cause, "Unexpected Exit")
        description = f"Minecraft server **{server.name}** exited unexpectedly."
        if resolved_cause == "container_oom":
            description += " Container was terminated by the Linux OOM killer (SIGKILL)."
        elif exit_code == 137 and resolved_cause == "unknown":
            description += " Exit code 137 often indicates an out-of-memory kill (SIGKILL)."

        fields: list[tuple[str, str, bool]] = [
            ("Exit Code", code_text, True),
            ("Detected Cause", cause_label, True),
        ]
        if cause_summary:
            trimmed = cause_summary.strip()
            if len(trimmed) > 200:
                trimmed = f"{trimmed[:197].rstrip()}..."
            if trimmed:
                fields.append(("Details", f"`{trimmed}`", False))

        payload = _build_discord_payload(
            title=f"Server Crashed: {server.name}",
            description=description,
            color=COLOR_RED,
            fields=tuple(fields),
        )
        self._schedule_dispatch(
            scope="server",
            server_id=server.id,
            event_key="server_crashed",
            payload=payload,
        )

    def notify_backup_succeeded(
        self,
        *,
        server_id: str,
        server_name: str,
        config_name: str | None,
        trigger: str,
        size_bytes: int | None,
    ) -> None:
        """Dispatch a backup_succeeded notification for regular backups."""
        payload = _build_discord_payload(
            title=f"Backup Completed: {server_name}",
            description=f"Backup for **{server_name}** finished successfully.",
            color=COLOR_GREEN,
            fields=(
                ("Profile", config_name or "Manual", True),
                ("Trigger", trigger.capitalize(), True),
                ("Size", _format_size(size_bytes), True),
            ),
        )
        self._schedule_dispatch(
            scope="server",
            server_id=server_id,
            event_key="backup_succeeded",
            payload=payload,
        )

    def notify_backup_failed(
        self,
        *,
        server_id: str,
        server_name: str,
        operation_label: Literal["Backup", "Rollback"],
        config_name: str | None,
        trigger: str,
        error_message: str | None,
    ) -> None:
        """Dispatch a backup_failed notification for regular backups or rollbacks."""
        safe_error = _clean_embed_text(error_message or "Operation failed.", max_length=400)
        payload = _build_discord_payload(
            title=f"{operation_label} Failed: {server_name}",
            description=f"{operation_label} for **{server_name}** failed.",
            color=COLOR_RED,
            fields=(
                ("Profile", config_name or "N/A", True),
                ("Trigger", trigger.replace("_", " ").capitalize(), True),
                ("Details", safe_error, False),
            ),
        )
        self._schedule_dispatch(
            scope="server",
            server_id=server_id,
            event_key="backup_failed",
            payload=payload,
            dedupe_key=operation_label.lower(),
        )

    # --- Typed system event dispatchers ---

    def notify_security_alert(
        self,
        *,
        event_label: str,
        username: str | None,
        ip_address: str | None,
        retry_after: int | None = None,
    ) -> None:
        """Dispatch a security_alert notification without secrets or credentials."""
        fields: list[tuple[str, str, bool]] = [
            ("Event", event_label, False),
            ("Username", username or "Unknown", True),
            ("Client IP", ip_address or "Unknown", True),
        ]
        if retry_after is not None and retry_after > 0:
            fields.append(("Retry After", f"{retry_after}s", True))
        payload = _build_discord_payload(
            title="Security Alert",
            description="A security protection rule was triggered on VoxelPod.",
            color=COLOR_RED,
            fields=fields,
        )
        self._schedule_dispatch(
            scope="system",
            event_key="security_alert",
            payload=payload,
            dedupe_key=event_label.lower(),
        )

    async def _has_enabled_system_subscriber(self, event_key: str) -> bool:
        async with self._session_factory() as db:
            rows = list(
                (
                    await db.execute(
                        select(Webhook.events_json).where(
                            Webhook.scope == "system",
                            Webhook.server_id.is_(None),
                            Webhook.enabled.is_(True),
                        )
                    )
                )
                .scalars()
                .all()
            )
        return any(event_key in _parse_events_json(raw) for raw in rows)

    async def check_and_notify_host_resources(
        self,
        host_resources: HostResourceMonitor,
    ) -> None:
        """Sample host disk and RAM and emit alerts if critical thresholds are exceeded."""
        if not await self._has_enabled_system_subscriber("system_resources_critical"):
            return

        snapshot = await host_resources.sample()
        disk_threshold = float(self._settings.webhook_disk_critical_percent)
        ram_threshold = float(self._settings.webhook_ram_critical_percent)

        if snapshot.disk_total_bytes is not None and snapshot.disk_percent >= disk_threshold:
            payload = _build_discord_payload(
                title="Host Disk Usage Critical",
                description=(
                    f"Data volume disk usage reached **{snapshot.disk_percent:.1f}%** "
                    f"(threshold: {disk_threshold:.0f}%)."
                ),
                color=COLOR_RED,
                fields=(
                    ("Used", _format_size(snapshot.disk_used_bytes), True),
                    ("Free", _format_size(snapshot.disk_free_bytes), True),
                    ("Total", _format_size(snapshot.disk_total_bytes), True),
                ),
            )
            await self._deliver_event(
                scope="system",
                event_key="system_resources_critical",
                payload=payload,
                dedupe_key="disk",
            )

        if snapshot.memory_total_mb is not None and snapshot.memory_percent >= ram_threshold:
            payload = _build_discord_payload(
                title="Host RAM Usage Critical",
                description=(
                    f"Host RAM usage reached **{snapshot.memory_percent:.1f}%** "
                    f"(threshold: {ram_threshold:.0f}%)."
                ),
                color=COLOR_RED,
                fields=(
                    ("Used", f"{snapshot.memory_used_mb} MB", True),
                    ("Available", f"{snapshot.memory_available_mb} MB", True),
                    ("Total", f"{snapshot.memory_total_mb} MB", True),
                ),
            )
            await self._deliver_event(
                scope="system",
                event_key="system_resources_critical",
                payload=payload,
                dedupe_key="ram",
            )

    async def check_and_notify_update(
        self,
        update_service: UpdateCheckService,
    ) -> None:
        """Notify subscribed system webhooks once per newly detected stable VoxelPod release."""
        if not self._settings.update_check_enabled:
            return
        if not await self._has_enabled_system_subscriber("system_update_available"):
            return

        status = await update_service.check(force_refresh=False)
        if not status.update_available or not status.latest_version:
            return

        async with self._session_factory() as db:
            meta = await db.get(AppMeta, WEBHOOK_LAST_NOTIFIED_VERSION_META_KEY)
            if meta is not None and meta.value == status.latest_version:
                return
            if meta is None:
                db.add(
                    AppMeta(
                        key=WEBHOOK_LAST_NOTIFIED_VERSION_META_KEY,
                        value=status.latest_version,
                    )
                )
            else:
                meta.value = status.latest_version
            await db.commit()

        payload = _build_discord_payload(
            title=f"VoxelPod Update Available: v{status.latest_version}",
            description=(
                f"A new stable VoxelPod release (**v{status.latest_version}**) is available. "
                f"You are currently running **v{status.current_version}**."
            ),
            color=COLOR_AMBER,
            fields=(
                ("Current Version", f"v{status.current_version}", True),
                ("Latest Version", f"v{status.latest_version}", True),
            ),
            url=status.release_url,
        )
        await self._deliver_event(
            scope="system",
            event_key="system_update_available",
            payload=payload,
            dedupe_key=status.latest_version,
        )
