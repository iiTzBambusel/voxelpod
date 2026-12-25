"""Append-only audit logging, secret redaction, filtering, and retention pruning."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import create_engine, delete, event, func, insert, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.base import AppMeta
from app.db.session import _apply_sqlite_pragmas
from app.models.audit import AuditLog
from app.schemas.audit import AuditActorType, AuditCategory, AuditLogOut, AuditOutcome
from app.security.network import get_client_ip

if TYPE_CHECKING:
    from fastapi import Request

AUDIT_RETENTION_META_KEY = "audit_retention_days"
_MAX_DETAILS_BYTES = 2048
_MAX_RCON_COMMAND_LENGTH = 200
_MAX_STRING_VALUE_LENGTH = 300
_MAX_SANITIZE_DEPTH = 4

SENSITIVE_KEY_FRAGMENTS: tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "webhook_url",
    "cookie",
    "csrf",
    "authorization",
    "master_key",
    "private_key",
    "credential",
)

_SENSITIVE_RCON_HEAD_COMMANDS: frozenset[str] = frozenset(
    {
        "auth",
        "login",
        "register",
        "changepassword",
        "passwd",
        "password",
        "setpassword",
        "rcon",
        "secret",
        "token",
    }
)

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_WHITESPACE_RE = re.compile(r"\s+")


def sanitize_text(value: str | int | None, *, max_length: int) -> str | None:
    """Strip control characters and collapse whitespace for safe log storage."""
    if value is None:
        return None
    cleaned = _CONTROL_CHAR_RE.sub(" ", str(value))
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if not cleaned:
        return None
    if len(cleaned) > max_length:
        if max_length <= 3:
            return cleaned[:max_length]
        return f"{cleaned[: max_length - 3].rstrip()}..."
    return cleaned


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(fragment in lowered for fragment in SENSITIVE_KEY_FRAGMENTS)


def sanitize_rcon_command(command: str) -> str:
    """Sanitize and redact sensitive arguments in an RCON command string."""
    cleaned = sanitize_text(command.lstrip("/"), max_length=1000) or ""
    if not cleaned:
        return ""
    tokens = cleaned.split(" ")
    head = tokens[0].lower()
    if head in _SENSITIVE_RCON_HEAD_COMMANDS:
        return f"{tokens[0]} [REDACTED]"

    sanitized_tokens: list[str] = []
    redact_next = False
    for idx, token in enumerate(tokens):
        if redact_next:
            sanitized_tokens.append("[REDACTED]")
            redact_next = False
            continue
        if "=" in token:
            key_part, _ = token.split("=", maxsplit=1)
            if _is_sensitive_key(key_part):
                sanitized_tokens.append(f"{key_part}=[REDACTED]")
                continue
        if idx > 0 and _is_sensitive_key(token):
            sanitized_tokens.append(token)
            redact_next = True
            continue
        sanitized_tokens.append(token)

    result = " ".join(sanitized_tokens)
    if len(result) > _MAX_RCON_COMMAND_LENGTH:
        return f"{result[: _MAX_RCON_COMMAND_LENGTH - 3].rstrip()}..."
    return result


def _sanitize_value(value: Any, *, depth: int, max_str_len: int) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return sanitize_text(value, max_length=max_str_len) or ""
    if depth >= _MAX_SANITIZE_DEPTH:
        return "[TRUNCATED]"
    if isinstance(value, Mapping):
        sanitized: dict[str, Any] = {}
        for raw_key, raw_val in value.items():
            key_str = sanitize_text(str(raw_key), max_length=80) or "key"
            if _is_sensitive_key(key_str):
                sanitized[key_str] = "[REDACTED]"
            else:
                sanitized[key_str] = _sanitize_value(
                    raw_val,
                    depth=depth + 1,
                    max_str_len=max_str_len,
                )
        return sanitized
    if isinstance(value, (list, tuple, set)):
        return [
            _sanitize_value(item, depth=depth + 1, max_str_len=max_str_len)
            for item in list(value)[:50]
        ]
    return sanitize_text(str(value), max_length=max_str_len) or ""


def sanitize_details(details: Mapping[str, Any] | None) -> str | None:
    """Recursively redact sensitive keys and enforce the 2 KiB JSON limit."""
    if not details:
        return None
    sanitized = _sanitize_value(details, depth=0, max_str_len=_MAX_STRING_VALUE_LENGTH)
    if not isinstance(sanitized, dict) or not sanitized:
        return None
    encoded = json.dumps(sanitized, separators=(",", ":"), ensure_ascii=False)
    if len(encoded.encode("utf-8")) <= _MAX_DETAILS_BYTES:
        return encoded

    # Shrink string lengths first if the payload exceeds 2 KiB.
    compact = _sanitize_value(details, depth=0, max_str_len=80)
    if isinstance(compact, dict):
        encoded_compact = json.dumps(compact, separators=(",", ":"), ensure_ascii=False)
        if len(encoded_compact.encode("utf-8")) <= _MAX_DETAILS_BYTES:
            return encoded_compact

        trimmed: dict[str, Any] = {}
        for key, val in compact.items():
            candidate = {**trimmed, key: val, "truncated": True}
            encoded_candidate = json.dumps(
                candidate,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
            if len(encoded_candidate) > _MAX_DETAILS_BYTES:
                break
            trimmed[key] = val
        trimmed["truncated"] = True
        return json.dumps(trimmed, separators=(",", ":"), ensure_ascii=False)

    return json.dumps({"truncated": True}, separators=(",", ":"))


def _escape_like_term(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class AuditService:
    """Service for recording, querying, and pruning append-only audit log entries."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings

    async def get_retention_config(self, db: AsyncSession | None = None) -> tuple[int, bool]:
        """Return (effective_retention_days, is_override)."""
        default_days = self._settings.audit_retention_days
        if db is not None:
            row = await db.get(AppMeta, AUDIT_RETENTION_META_KEY)
            return self._parse_retention_row(row, default_days)
        async with self._session_factory() as session:
            row = await session.get(AppMeta, AUDIT_RETENTION_META_KEY)
            return self._parse_retention_row(row, default_days)

    @staticmethod
    def _parse_retention_row(row: AppMeta | None, default_days: int) -> tuple[int, bool]:
        if row is None:
            return default_days, False
        try:
            parsed = int(row.value)
        except (TypeError, ValueError):
            return default_days, False
        if 1 <= parsed <= 3650:
            return parsed, True
        return default_days, False

    async def set_retention_days(self, days: int | None) -> tuple[int, int, bool]:
        """Update or reset the runtime audit retention override and prune immediately."""
        async with self._session_factory() as db:
            previous_days, _ = await self.get_retention_config(db)
            existing = await db.get(AppMeta, AUDIT_RETENTION_META_KEY)
            if days is None:
                if existing is not None:
                    await db.delete(existing)
                effective_days = self._settings.audit_retention_days
                is_override = False
            else:
                if existing is None:
                    db.add(AppMeta(key=AUDIT_RETENTION_META_KEY, value=str(days)))
                else:
                    existing.value = str(days)
                effective_days = days
                is_override = True
            await db.commit()

        await self.prune_old_entries()
        return previous_days, effective_days, is_override

    async def record(
        self,
        *,
        category: AuditCategory,
        action: str,
        outcome: AuditOutcome,
        actor_type: AuditActorType,
        summary: str,
        actor_id: str | int | None = None,
        actor_name: str | None = None,
        server_id: str | None = None,
        target_type: str | None = None,
        target_id: str | int | None = None,
        target_label: str | None = None,
        ip_address: str | None = None,
        details: Mapping[str, Any] | None = None,
        db: AsyncSession | None = None,
    ) -> None:
        """Persist a single sanitized audit log entry."""
        entry = AuditLog(
            created_at=datetime.now(UTC),
            category=sanitize_text(category, max_length=32) or "security",
            action=sanitize_text(action, max_length=64) or "unknown",
            outcome=sanitize_text(outcome, max_length=16) or "success",
            actor_type=sanitize_text(actor_type, max_length=16) or "anonymous",
            actor_id=sanitize_text(actor_id, max_length=64),
            actor_name=sanitize_text(actor_name, max_length=100),
            server_id=sanitize_text(server_id, max_length=64),
            target_type=sanitize_text(target_type, max_length=32),
            target_id=sanitize_text(target_id, max_length=128),
            target_label=sanitize_text(target_label, max_length=160),
            ip_address=sanitize_text(ip_address, max_length=64),
            summary=sanitize_text(summary, max_length=300) or action,
            details_json=sanitize_details(details),
        )
        if db is not None:
            db.add(entry)
            await db.flush()
            return
        async with self._session_factory() as session:
            session.add(entry)
            await session.commit()

    async def record_from_request(
        self,
        request: Request,
        *,
        category: AuditCategory,
        action: str,
        outcome: AuditOutcome,
        actor_type: AuditActorType,
        summary: str,
        actor_id: str | int | None = None,
        actor_name: str | None = None,
        server_id: str | None = None,
        target_type: str | None = None,
        target_id: str | int | None = None,
        target_label: str | None = None,
        details: Mapping[str, Any] | None = None,
        db: AsyncSession | None = None,
    ) -> None:
        """Record an audit log entry enriched with the verified client IP from Request."""
        client_ip = get_client_ip(request, self._settings)
        await self.record(
            category=category,
            action=action,
            outcome=outcome,
            actor_type=actor_type,
            summary=summary,
            actor_id=actor_id,
            actor_name=actor_name,
            server_id=server_id,
            target_type=target_type,
            target_id=target_id,
            target_label=target_label,
            ip_address=client_ip,
            details=details,
            db=db,
        )

    async def prune_old_entries(self) -> int:
        """Delete entries older than retention_days and cap total rows at audit_max_rows."""
        deleted = 0
        async with self._session_factory() as db:
            retention_days, _ = await self.get_retention_config(db)
            cutoff = datetime.now(UTC) - timedelta(days=retention_days)
            age_result = await db.execute(delete(AuditLog).where(AuditLog.created_at < cutoff))
            deleted += int(getattr(age_result, "rowcount", 0) or 0)

            max_rows = self._settings.audit_max_rows
            total_rows = int((await db.execute(select(func.count(AuditLog.id)))).scalar_one())
            if total_rows > max_rows:
                keep_ids = (
                    select(AuditLog.id)
                    .order_by(
                        AuditLog.created_at.desc(),
                        AuditLog.id.desc(),
                    )
                    .limit(max_rows)
                )
                cap_result = await db.execute(delete(AuditLog).where(AuditLog.id.not_in(keep_ids)))
                deleted += int(getattr(cap_result, "rowcount", 0) or 0)

            await db.commit()
        return deleted

    async def list_logs(
        self,
        *,
        category: AuditCategory | None = None,
        outcome: AuditOutcome | None = None,
        server_id: str | None = None,
        search: str | None = None,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[AuditLogOut], int, int, bool]:
        """Return paginated, filtered audit logs along with total and retention info."""
        filters: list[Any] = []
        if category is not None:
            filters.append(AuditLog.category == category)
        if outcome is not None:
            filters.append(AuditLog.outcome == outcome)
        if server_id is not None:
            filters.append(AuditLog.server_id == server_id)
        if from_date is not None:
            filters.append(AuditLog.created_at >= from_date)
        if to_date is not None:
            filters.append(AuditLog.created_at <= to_date)
        cleaned_search = sanitize_text(search, max_length=120)
        if cleaned_search:
            escaped = _escape_like_term(cleaned_search)
            pattern = f"%{escaped}%"
            filters.append(
                or_(
                    AuditLog.action.ilike(pattern, escape="\\"),
                    AuditLog.summary.ilike(pattern, escape="\\"),
                    AuditLog.actor_name.ilike(pattern, escape="\\"),
                    AuditLog.target_label.ilike(pattern, escape="\\"),
                    AuditLog.server_id.ilike(pattern, escape="\\"),
                    AuditLog.ip_address.ilike(pattern, escape="\\"),
                )
            )

        async with self._session_factory() as db:
            retention_days, is_override = await self.get_retention_config(db)
            count_stmt = select(func.count(AuditLog.id))
            if filters:
                count_stmt = count_stmt.where(*filters)
            total = int((await db.execute(count_stmt)).scalar_one())

            offset = (page - 1) * page_size
            query_stmt = (
                select(AuditLog)
                .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
                .offset(offset)
                .limit(page_size)
            )
            if filters:
                query_stmt = query_stmt.where(*filters)

            rows = list((await db.execute(query_stmt)).scalars().all())

        return (
            [AuditLogOut.from_orm_model(row) for row in rows],
            total,
            retention_days,
            is_override,
        )


def record_audit_event_sync(
    sync_database_url: str,
    *,
    category: AuditCategory,
    action: str,
    outcome: AuditOutcome,
    actor_type: AuditActorType,
    summary: str,
    actor_name: str | None = "voxelpod-cli",
    target_type: str | None = None,
    target_id: str | None = None,
    target_label: str | None = None,
    details: Mapping[str, Any] | None = None,
) -> None:
    """Record an audit log entry from synchronous CLI commands."""
    engine = create_engine(sync_database_url, echo=False)
    event.listen(engine, "connect", _apply_sqlite_pragmas)
    try:
        with engine.begin() as conn:
            conn.execute(
                insert(AuditLog).values(
                    created_at=datetime.now(UTC),
                    category=sanitize_text(category, max_length=32) or "security",
                    action=sanitize_text(action, max_length=64) or "unknown",
                    outcome=sanitize_text(outcome, max_length=16) or "success",
                    actor_type=sanitize_text(actor_type, max_length=16) or "cli",
                    actor_id=None,
                    actor_name=sanitize_text(actor_name, max_length=100),
                    server_id=None,
                    target_type=sanitize_text(target_type, max_length=32),
                    target_id=sanitize_text(target_id, max_length=128),
                    target_label=sanitize_text(target_label, max_length=160),
                    ip_address=None,
                    summary=sanitize_text(summary, max_length=300) or action,
                    details_json=sanitize_details(details),
                )
            )
    finally:
        engine.dispose()
