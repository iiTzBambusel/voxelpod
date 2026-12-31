"""Structured API error codes, custom HTTP exception, and validation error sanitization."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any

from fastapi import HTTPException


class ErrorCode(StrEnum):
    """Machine-readable error codes returned alongside English ``detail`` fallbacks."""

    # Common & validation
    COMMON_NOT_FOUND = "common.not_found"
    COMMON_FRONTEND_NOT_BUILT = "common.frontend_not_built"
    VALIDATION_FAILED = "validation.failed"

    # Authentication & MFA
    AUTH_REQUIRED = "auth.required"
    AUTH_INVALID_ORIGIN = "auth.invalid_origin"
    AUTH_INVALID_CSRF = "auth.invalid_csrf"
    AUTH_INVALID_CREDENTIALS = "auth.invalid_credentials"
    AUTH_RATE_LIMITED = "auth.rate_limited"
    AUTH_USER_NOT_FOUND = "auth.user_not_found"
    AUTH_CURRENT_PASSWORD_INCORRECT = "auth.current_password_incorrect"  # noqa: S105
    AUTH_MFA_RATE_LIMITED = "auth.mfa_rate_limited"
    AUTH_MFA_CHALLENGE_EXPIRED = "auth.mfa_challenge_expired"
    AUTH_MFA_TOO_MANY_ATTEMPTS = "auth.mfa_too_many_attempts"
    AUTH_MFA_CODE_REPLAYED = "auth.mfa_code_replayed"
    AUTH_MFA_INVALID_CODE = "auth.mfa_invalid_code"
    AUTH_MFA_INVALID_AUTHENTICATOR_CODE = "auth.mfa_invalid_authenticator_code"
    AUTH_MFA_NOT_ENABLED = "auth.mfa_not_enabled"
    AUTH_MFA_ALREADY_ENABLED = "auth.mfa_already_enabled"
    AUTH_MFA_NO_ACTIVE_SETUP = "auth.mfa_no_active_setup"
    AUTH_MFA_INVALID_PENDING_SETUP = "auth.mfa_invalid_pending_setup"
    AUTH_MFA_SETUP_EXPIRED = "auth.mfa_setup_expired"
    AUTH_MFA_SETUP_INVALID_CODE = "auth.mfa_setup_invalid_code"

    # Initial setup
    SETUP_RATE_LIMITED = "setup.rate_limited"
    SETUP_ALREADY_COMPLETED = "setup.already_completed"
    SETUP_INVALID_TOKEN = "setup.invalid_token"  # noqa: S105
    SETUP_VALIDATION_ERROR = "setup.validation_error"

    # Servers & configuration
    SERVERS_NOT_FOUND = "servers.not_found"
    SERVERS_INVALID_ID_FILTER = "servers.invalid_id_filter"
    SERVERS_PORT_CONFLICT = "servers.port_conflict"
    SERVERS_CONFLICT = "servers.conflict"
    SERVERS_UPGRADE_VALIDATION = "servers.upgrade_validation"
    SERVERS_OPERATION_FAILED = "servers.operation_failed"
    SERVERS_CONFIG_INVALID = "servers.config_invalid"
    SERVERS_MANAGED_PROPERTY_LOCKED = "servers.managed_property_locked"
    SERVERS_CRASH_NOT_FOUND = "servers.crash_not_found"
    SERVERS_CRASH_LOG_UNAVAILABLE = "servers.crash_log_unavailable"

    # Backups
    BACKUPS_CONFIG_NOT_FOUND = "backups.config_not_found"
    BACKUPS_NOT_FOUND = "backups.not_found"
    BACKUPS_CONFLICT = "backups.conflict"
    BACKUPS_INVALID_PATH = "backups.invalid_path"

    # Schedules
    SCHEDULES_NOT_FOUND = "schedules.not_found"
    SCHEDULES_INVALID_BACKUP_CONFIG = "schedules.invalid_backup_config"
    SCHEDULES_CONFLICT = "schedules.conflict"

    # File explorer
    FILES_SERVER_BUSY = "files.server_busy"
    FILES_SERVER_MUST_BE_STOPPED = "files.server_must_be_stopped"
    FILES_FORBIDDEN = "files.forbidden"
    FILES_NOT_FOUND = "files.not_found"
    FILES_CONFLICT = "files.conflict"
    FILES_TOO_LARGE = "files.too_large"
    FILES_UNSUPPORTED_MEDIA = "files.unsupported_media"
    FILES_VALIDATION_ERROR = "files.validation_error"
    FILES_UNEXPECTED_ERROR = "files.unexpected_error"

    # Server imports
    IMPORTS_NOT_FOUND = "imports.not_found"
    IMPORTS_SECURITY_REJECTED = "imports.security_rejected"
    IMPORTS_INSUFFICIENT_SPACE = "imports.insufficient_space"
    IMPORTS_TOO_LARGE = "imports.too_large"
    IMPORTS_VALIDATION_ERROR = "imports.validation_error"
    IMPORTS_FAILED = "imports.failed"

    # Modpacks
    MODPACKS_API_KEY_MISSING = "modpacks.api_key_missing"
    MODPACKS_AUTH_FAILED = "modpacks.auth_failed"
    MODPACKS_VALIDATION_ERROR = "modpacks.validation_error"
    MODPACKS_NOT_FOUND = "modpacks.not_found"
    MODPACKS_UPSTREAM_ERROR = "modpacks.upstream_error"

    # Server mods
    MODS_INELIGIBLE_SERVER = "mods.ineligible_server"
    MODS_VERSION_UNRESOLVED = "mods.version_unresolved"
    MODS_SERVER_BUSY = "mods.server_busy"
    MODS_SERVER_MUST_BE_STOPPED = "mods.server_must_be_stopped"
    MODS_NOT_FOUND = "mods.not_found"
    MODS_VALIDATION_ERROR = "mods.validation_error"
    MODS_CONFLICT = "mods.conflict"
    MODS_DEPENDENTS_PRESENT = "mods.dependents_present"
    MODS_API_KEY_MISSING = "mods.api_key_missing"
    MODS_AUTH_FAILED = "mods.auth_failed"
    MODS_DISTRIBUTION_BLOCKED = "mods.distribution_blocked"
    MODS_DEPENDENCY_LIMIT = "mods.dependency_limit"
    MODS_DOWNLOAD_FAILED = "mods.download_failed"
    MODS_UPSTREAM_ERROR = "mods.upstream_error"
    MODS_INSUFFICIENT_SPACE = "mods.insufficient_space"

    # Server datapacks
    DATAPACKS_VERSION_UNRESOLVED = "datapacks.version_unresolved"
    DATAPACKS_INVALID_WORLD = "datapacks.invalid_world"
    DATAPACKS_SERVER_BUSY = "datapacks.server_busy"
    DATAPACKS_SERVER_MUST_BE_STOPPED = "datapacks.server_must_be_stopped"
    DATAPACKS_NOT_FOUND = "datapacks.not_found"
    DATAPACKS_VALIDATION_ERROR = "datapacks.validation_error"
    DATAPACKS_CONFLICT = "datapacks.conflict"
    DATAPACKS_DEPENDENTS_PRESENT = "datapacks.dependents_present"
    DATAPACKS_API_KEY_MISSING = "datapacks.api_key_missing"
    DATAPACKS_AUTH_FAILED = "datapacks.auth_failed"
    DATAPACKS_DISTRIBUTION_BLOCKED = "datapacks.distribution_blocked"
    DATAPACKS_DEPENDENCY_LIMIT = "datapacks.dependency_limit"
    DATAPACKS_DOWNLOAD_FAILED = "datapacks.download_failed"
    DATAPACKS_UPSTREAM_ERROR = "datapacks.upstream_error"
    DATAPACKS_INSUFFICIENT_SPACE = "datapacks.insufficient_space"

    # Players
    PLAYERS_NOT_FOUND = "players.not_found"
    PLAYERS_AVATAR_NOT_FOUND = "players.avatar_not_found"
    PLAYERS_VALIDATION_ERROR = "players.validation_error"
    PLAYERS_UPSTREAM_ERROR = "players.upstream_error"

    # Webhooks
    WEBHOOKS_NOT_FOUND = "webhooks.not_found"
    WEBHOOKS_VALIDATION_ERROR = "webhooks.validation_error"
    WEBHOOKS_LIMIT_REACHED = "webhooks.limit_reached"

    # Audit log
    AUDIT_INVALID_SERVER_FILTER = "audit.invalid_server_filter"


ErrorParamValue = str | int | float | bool


class AppHTTPException(HTTPException):
    """HTTPException carrying a structured ``error_code`` and optional ``error_params``."""

    def __init__(
        self,
        status_code: int,
        detail: str,
        *,
        error_code: ErrorCode,
        error_params: dict[str, ErrorParamValue] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(status_code=status_code, detail=detail, headers=headers)
        self.error_code = error_code
        self.error_params = dict(error_params) if error_params else None


def _sanitize_json_value(value: Any) -> Any:
    """Recursively convert validation context values into strict JSON-safe primitives."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", errors="replace")
    if isinstance(value, BaseException):
        return str(value)
    if isinstance(value, Mapping):
        return {str(k): _sanitize_json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_sanitize_json_value(item) for item in value]
    return str(value)


def sanitize_validation_errors(errors: Sequence[Any]) -> list[dict[str, Any]]:
    """Strip raw ``input`` values and sanitize ``ctx`` for safe 422 JSON responses."""
    sanitized: list[dict[str, Any]] = []
    for err in errors:
        if not isinstance(err, Mapping):
            sanitized.append({"type": "value_error", "loc": [], "msg": str(err)})
            continue
        raw_loc = err.get("loc", ())
        loc = (
            [part if isinstance(part, (str, int)) else str(part) for part in raw_loc]
            if isinstance(raw_loc, Sequence) and not isinstance(raw_loc, (str, bytes, bytearray))
            else []
        )
        item: dict[str, Any] = {
            "type": str(err.get("type", "value_error")),
            "loc": loc,
            "msg": str(err.get("msg", "Invalid value.")),
        }
        raw_ctx = err.get("ctx")
        if isinstance(raw_ctx, Mapping) and raw_ctx:
            item["ctx"] = {str(k): _sanitize_json_value(v) for k, v in raw_ctx.items()}
        sanitized.append(item)
    return sanitized
