"""Authentication, session, CSRF, and TOTP two-factor authentication API endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.errors import AppHTTPException, ErrorCode
from app.models.auth import User
from app.schemas.auth import (
    AuthResponse,
    CsrfTokenResponse,
    LoginRequest,
    LoginResponse,
    MessageResponse,
    MfaChallengeResponse,
    MfaDisableRequest,
    MfaLoginVerifyRequest,
    MfaRecoveryCodesResponse,
    MfaRegenerateRecoveryRequest,
    MfaSetupStartRequest,
    MfaSetupStartResponse,
    MfaSetupVerifyRequest,
    MfaStatusResponse,
    UserOut,
)
from app.security.crypto import SecretCipher
from app.security.dependencies import (
    AuthContext,
    clear_session_cookie,
    require_auth,
    require_csrf,
    set_session_cookie,
)
from app.security.network import get_client_ip, verify_request_origin
from app.security.passwords import verify_password
from app.security.rate_limit import AuthRateLimiter
from app.services.audit import AuditService
from app.services.auth import (
    authenticate_user,
    create_session,
    hash_session_token,
    normalize_username,
    revoke_all_user_sessions,
    revoke_session,
)
from app.services.mfa import (
    MFA_CHALLENGE_MAX_ATTEMPTS,
    MfaError,
    create_login_challenge,
    disable_user_mfa,
    get_mfa_status,
    lookup_login_challenge,
    regenerate_recovery_codes,
    start_mfa_setup,
    verify_and_enable_mfa,
    verify_user_mfa_factor,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        role=user.role,
        mfa_enabled=user.mfa_enabled,
    )


async def _enforce_mfa_rate_limit(
    request: Request,
    *,
    client_ip: str,
    subject_key: str,
    username_for_audit: str | None,
    user_id_for_audit: int | None = None,
    db: AsyncSession | None = None,
) -> None:
    rate_limiter: AuthRateLimiter = request.app.state.rate_limiter
    allowed, retry_after = await rate_limiter.check_mfa(client_ip, subject_key)
    if allowed:
        return

    audit_service: AuditService = request.app.state.audit_service
    await audit_service.record_from_request(
        request,
        category="security",
        action="auth.mfa.rate_limited",
        outcome="denied",
        actor_type="user" if user_id_for_audit is not None else "anonymous",
        actor_id=user_id_for_audit,
        actor_name=username_for_audit,
        target_type="user",
        target_id=user_id_for_audit,
        target_label=username_for_audit,
        summary=f"Rate-limited 2FA attempt for '{username_for_audit or 'unknown'}'",
        details={"retry_after": retry_after},
        db=db,
    )
    if db is not None:
        await db.commit()
    webhook_service = getattr(request.app.state, "webhook_service", None)
    if webhook_service is not None:
        webhook_service.notify_security_alert(
            event_label="2FA rate limit triggered",
            username=username_for_audit or "unknown",
            ip_address=client_ip,
            retry_after=retry_after,
        )
    raise AppHTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Too many two-factor verification attempts. Please try again later.",
        error_code=ErrorCode.AUTH_MFA_RATE_LIMITED,
        error_params={"seconds": retry_after},
        headers={"Retry-After": str(retry_after)},
    )


@router.post("/login", response_model=LoginResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
) -> LoginResponse:
    """Authenticate a dashboard user and either issue a session or require 2FA."""
    settings: Settings = request.app.state.settings
    if not verify_request_origin(request, settings):
        raise AppHTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid request origin.",
            error_code=ErrorCode.AUTH_INVALID_ORIGIN,
        )

    rate_limiter: AuthRateLimiter = request.app.state.rate_limiter
    audit_service: AuditService = request.app.state.audit_service
    client_ip = get_client_ip(request, settings)
    normalized_user = normalize_username(payload.username)

    allowed, retry_after = await rate_limiter.check_login(client_ip, normalized_user)
    if not allowed:
        await audit_service.record_from_request(
            request,
            category="security",
            action="auth.login.rate_limited",
            outcome="denied",
            actor_type="anonymous",
            actor_name=normalized_user or None,
            target_type="user",
            target_label=normalized_user or None,
            summary=f"Rate-limited login attempt for '{normalized_user or 'unknown'}'",
            details={"retry_after": retry_after},
        )
        webhook_service = getattr(request.app.state, "webhook_service", None)
        if webhook_service is not None:
            webhook_service.notify_security_alert(
                event_label="Login rate limit triggered",
                username=normalized_user or "unknown",
                ip_address=client_ip,
                retry_after=retry_after,
            )
        raise AppHTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
            error_code=ErrorCode.AUTH_RATE_LIMITED,
            error_params={"seconds": retry_after},
            headers={"Retry-After": str(retry_after)},
        )

    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory() as db:
        user = await authenticate_user(db, username=payload.username, password=payload.password)
        if user is None:
            await audit_service.record_from_request(
                request,
                category="auth",
                action="auth.login.failed",
                outcome="failure",
                actor_type="anonymous",
                actor_name=normalized_user or None,
                target_type="user",
                target_label=normalized_user or None,
                summary=f"Failed login attempt for '{normalized_user or 'unknown'}'",
                db=db,
            )
            await db.commit()
            await rate_limiter.record_login_failure(normalized_user)
            raise AppHTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials.",
                error_code=ErrorCode.AUTH_INVALID_CREDENTIALS,
            )

        if user.mfa_enabled:
            mfa_token, expires_in = await create_login_challenge(
                db,
                user,
                ip_address=client_ip,
            )
            await audit_service.record_from_request(
                request,
                category="auth",
                action="auth.login.mfa_required",
                outcome="success",
                actor_type="user",
                actor_id=user.id,
                actor_name=user.username,
                target_type="user",
                target_id=user.id,
                target_label=user.username,
                summary=f"Password verified for '{user.username}', awaiting 2FA verification",
                db=db,
            )
            await db.commit()
            return MfaChallengeResponse(
                mfa_token=mfa_token,
                expires_in_seconds=expires_in,
            )

        raw_token, session_obj = await create_session(
            db,
            user,
            settings,
            ip_address=client_ip,
            user_agent=request.headers.get("user-agent"),
        )
        await audit_service.record_from_request(
            request,
            category="auth",
            action="auth.login.succeeded",
            outcome="success",
            actor_type="user",
            actor_id=user.id,
            actor_name=user.username,
            target_type="user",
            target_id=user.id,
            target_label=user.username,
            summary=f"Signed in as '{user.username}'",
            db=db,
        )
        await db.commit()

    await rate_limiter.reset_login_failures(normalized_user)
    set_session_cookie(response, raw_token, request, settings)
    return AuthResponse(
        user=_user_out(user),
        csrf_token=session_obj.csrf_token,
    )


@router.post("/login/mfa", response_model=AuthResponse)
async def verify_login_mfa(
    payload: MfaLoginVerifyRequest,
    request: Request,
    response: Response,
) -> AuthResponse:
    """Complete a two-step login by verifying a TOTP or single-use recovery code."""
    settings: Settings = request.app.state.settings
    if not verify_request_origin(request, settings):
        raise AppHTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid request origin.",
            error_code=ErrorCode.AUTH_INVALID_ORIGIN,
        )

    rate_limiter: AuthRateLimiter = request.app.state.rate_limiter
    audit_service: AuditService = request.app.state.audit_service
    cipher: SecretCipher = request.app.state.cipher
    client_ip = get_client_ip(request, settings)
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory

    async with session_factory() as db:
        looked_up = await lookup_login_challenge(db, payload.mfa_token)
        if looked_up is None:
            await db.commit()
            fallback_subject = f"token:{hash_session_token(payload.mfa_token)[:16]}"
            await _enforce_mfa_rate_limit(
                request,
                client_ip=client_ip,
                subject_key=fallback_subject,
                username_for_audit=None,
            )
            await rate_limiter.record_mfa_failure(fallback_subject)
            await audit_service.record_from_request(
                request,
                category="auth",
                action="auth.mfa.failed",
                outcome="failure",
                actor_type="anonymous",
                summary="Rejected expired or invalid 2FA login challenge",
            )
            raise AppHTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="2FA session expired or invalid. Please sign in again.",
                error_code=ErrorCode.AUTH_MFA_CHALLENGE_EXPIRED,
            )

        challenge, user = looked_up
        subject_key = user.username_normalized
        await _enforce_mfa_rate_limit(
            request,
            client_ip=client_ip,
            subject_key=subject_key,
            username_for_audit=user.username,
            user_id_for_audit=user.id,
            db=db,
        )

        result = await verify_user_mfa_factor(
            db,
            cipher,
            user,
            payload.code,
            allow_recovery=True,
        )

        if result.outcome in {"replay", "invalid"}:
            challenge.attempts += 1
            exhausted = challenge.attempts >= MFA_CHALLENGE_MAX_ATTEMPTS
            if exhausted:
                await db.delete(challenge)
            if result.outcome == "replay":
                await audit_service.record_from_request(
                    request,
                    category="security",
                    action="auth.mfa.replay_rejected",
                    outcome="denied",
                    actor_type="user",
                    actor_id=user.id,
                    actor_name=user.username,
                    target_type="user",
                    target_id=user.id,
                    target_label=user.username,
                    summary=f"Rejected replayed TOTP code for '{user.username}'",
                    details={"challenge_exhausted": exhausted},
                    db=db,
                )
            else:
                await audit_service.record_from_request(
                    request,
                    category="auth",
                    action="auth.mfa.failed",
                    outcome="failure",
                    actor_type="user",
                    actor_id=user.id,
                    actor_name=user.username,
                    target_type="user",
                    target_id=user.id,
                    target_label=user.username,
                    summary=f"Failed 2FA verification for '{user.username}'",
                    details={"challenge_exhausted": exhausted},
                    db=db,
                )
            await db.commit()
            await rate_limiter.record_mfa_failure(subject_key)
            if exhausted:
                raise AppHTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Too many failed 2FA attempts. Please sign in again.",
                    error_code=ErrorCode.AUTH_MFA_TOO_MANY_ATTEMPTS,
                )
            if result.outcome == "replay":
                raise AppHTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="This verification code has already been used. Wait for the next code.",
                    error_code=ErrorCode.AUTH_MFA_CODE_REPLAYED,
                )
            raise AppHTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid verification code.",
                error_code=ErrorCode.AUTH_MFA_INVALID_CODE,
            )

        await db.delete(challenge)
        raw_token, session_obj = await create_session(
            db,
            user,
            settings,
            ip_address=client_ip,
            user_agent=request.headers.get("user-agent"),
        )
        if result.outcome == "recovery_code":
            await audit_service.record_from_request(
                request,
                category="auth",
                action="auth.mfa.recovery_used",
                outcome="success",
                actor_type="user",
                actor_id=user.id,
                actor_name=user.username,
                target_type="user",
                target_id=user.id,
                target_label=user.username,
                summary=f"Used single-use 2FA recovery code for '{user.username}'",
                details={"remaining_recovery_codes": result.remaining_recovery_codes},
                db=db,
            )
        await audit_service.record_from_request(
            request,
            category="auth",
            action="auth.login.succeeded",
            outcome="success",
            actor_type="user",
            actor_id=user.id,
            actor_name=user.username,
            target_type="user",
            target_id=user.id,
            target_label=user.username,
            summary=f"Signed in as '{user.username}' with 2FA",
            details={"mfa_method": result.outcome},
            db=db,
        )
        await db.commit()

    await rate_limiter.reset_login_failures(subject_key)
    await rate_limiter.reset_mfa_failures(subject_key)
    set_session_cookie(response, raw_token, request, settings)
    return AuthResponse(
        user=_user_out(user),
        csrf_token=session_obj.csrf_token,
    )


@router.get("/me", response_model=AuthResponse)
async def get_current_user(auth: Annotated[AuthContext, Depends(require_auth)]) -> AuthResponse:
    """Return the authenticated user and current session CSRF token."""
    return AuthResponse(
        user=_user_out(auth.user),
        csrf_token=auth.session.csrf_token,
    )


@router.get("/csrf", response_model=CsrfTokenResponse)
async def get_csrf_token(auth: Annotated[AuthContext, Depends(require_auth)]) -> CsrfTokenResponse:
    """Return the session-bound CSRF token."""
    return CsrfTokenResponse(csrf_token=auth.session.csrf_token)


@router.get("/mfa/status", response_model=MfaStatusResponse)
async def mfa_status(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_auth)],
) -> MfaStatusResponse:
    """Return current two-factor authentication status for the signed-in user."""
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory() as db:
        user = await db.get(User, auth.user.id)
        if user is None:
            raise AppHTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found.",
                error_code=ErrorCode.AUTH_USER_NOT_FOUND,
            )
        status_data = await get_mfa_status(db, user)
    return MfaStatusResponse(
        enabled=status_data.enabled,
        enabled_at=status_data.enabled_at,
        recovery_codes_remaining=status_data.recovery_codes_remaining,
    )


@router.post("/mfa/setup", response_model=MfaSetupStartResponse)
async def mfa_setup_start(
    payload: MfaSetupStartRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> MfaSetupStartResponse:
    """Start TOTP 2FA enrollment after verifying the user's current password."""
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    cipher: SecretCipher = request.app.state.cipher
    audit_service: AuditService = request.app.state.audit_service

    async with session_factory() as db:
        user = await db.get(User, auth.user.id)
        if user is None:
            raise AppHTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found.",
                error_code=ErrorCode.AUTH_USER_NOT_FOUND,
            )
        if not await verify_password(user.password_hash, payload.current_password):
            await audit_service.record_from_request(
                request,
                category="security",
                action="auth.mfa.setup_denied",
                outcome="denied",
                actor_type="user",
                actor_id=user.id,
                actor_name=user.username,
                target_type="user",
                target_id=user.id,
                target_label=user.username,
                summary=f"Denied 2FA setup for '{user.username}' (invalid password)",
                db=db,
            )
            await db.commit()
            raise AppHTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Current password is incorrect.",
                error_code=ErrorCode.AUTH_CURRENT_PASSWORD_INCORRECT,
            )
        try:
            setup_data = await start_mfa_setup(db, cipher, user)
        except MfaError as exc:
            raise AppHTTPException(
                status_code=exc.status_code,
                detail=str(exc),
                error_code=exc.error_code,
            ) from exc

        await audit_service.record_from_request(
            request,
            category="auth",
            action="auth.mfa.setup_started",
            outcome="success",
            actor_type="user",
            actor_id=user.id,
            actor_name=user.username,
            target_type="user",
            target_id=user.id,
            target_label=user.username,
            summary=f"Started 2FA setup for '{user.username}'",
            db=db,
        )
        await db.commit()

    return MfaSetupStartResponse(
        secret=setup_data.secret,
        otpauth_uri=setup_data.otpauth_uri,
        qr_matrix=setup_data.qr_matrix,
        expires_in_seconds=setup_data.expires_in_seconds,
    )


@router.post("/mfa/verify-setup", response_model=MfaRecoveryCodesResponse)
async def mfa_setup_verify(
    payload: MfaSetupVerifyRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> MfaRecoveryCodesResponse:
    """Confirm the first TOTP code, enable 2FA, and return one-time recovery codes."""
    settings: Settings = request.app.state.settings
    client_ip = get_client_ip(request, settings)
    await _enforce_mfa_rate_limit(
        request,
        client_ip=client_ip,
        subject_key=auth.user.username_normalized,
        username_for_audit=auth.user.username,
        user_id_for_audit=auth.user.id,
    )

    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    cipher: SecretCipher = request.app.state.cipher
    audit_service: AuditService = request.app.state.audit_service
    rate_limiter: AuthRateLimiter = request.app.state.rate_limiter

    async with session_factory() as db:
        user = await db.get(User, auth.user.id)
        if user is None:
            raise AppHTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found.",
                error_code=ErrorCode.AUTH_USER_NOT_FOUND,
            )
        try:
            recovery_codes, revoked_other = await verify_and_enable_mfa(
                db,
                cipher,
                user,
                payload.code,
                current_session_id=auth.session.id,
            )
        except MfaError as exc:
            await audit_service.record_from_request(
                request,
                category="auth",
                action="auth.mfa.setup_failed",
                outcome="failure",
                actor_type="user",
                actor_id=user.id,
                actor_name=user.username,
                target_type="user",
                target_id=user.id,
                target_label=user.username,
                summary=f"Failed 2FA setup verification for '{user.username}'",
                db=db,
            )
            await db.commit()
            await rate_limiter.record_mfa_failure(auth.user.username_normalized)
            raise AppHTTPException(
                status_code=exc.status_code,
                detail=str(exc),
                error_code=exc.error_code,
            ) from exc

        await audit_service.record_from_request(
            request,
            category="auth",
            action="auth.mfa.enabled",
            outcome="success",
            actor_type="user",
            actor_id=user.id,
            actor_name=user.username,
            target_type="user",
            target_id=user.id,
            target_label=user.username,
            summary=f"Enabled TOTP 2FA for '{user.username}'",
            details={"revoked_other_sessions": revoked_other},
            db=db,
        )
        await db.commit()

    await rate_limiter.reset_mfa_failures(auth.user.username_normalized)
    return MfaRecoveryCodesResponse(enabled=True, recovery_codes=recovery_codes)


@router.post("/mfa/recovery-codes/regenerate", response_model=MfaRecoveryCodesResponse)
async def mfa_regenerate_recovery_codes(
    payload: MfaRegenerateRecoveryRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> MfaRecoveryCodesResponse:
    """Replace all recovery codes after verifying current password and a TOTP code."""
    settings: Settings = request.app.state.settings
    client_ip = get_client_ip(request, settings)
    await _enforce_mfa_rate_limit(
        request,
        client_ip=client_ip,
        subject_key=auth.user.username_normalized,
        username_for_audit=auth.user.username,
        user_id_for_audit=auth.user.id,
    )

    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    cipher: SecretCipher = request.app.state.cipher
    audit_service: AuditService = request.app.state.audit_service
    rate_limiter: AuthRateLimiter = request.app.state.rate_limiter

    async with session_factory() as db:
        user = await db.get(User, auth.user.id)
        if user is None:
            raise AppHTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found.",
                error_code=ErrorCode.AUTH_USER_NOT_FOUND,
            )
        if not user.mfa_enabled:
            raise AppHTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Two-factor authentication is not enabled.",
                error_code=ErrorCode.AUTH_MFA_NOT_ENABLED,
            )
        if not await verify_password(user.password_hash, payload.current_password):
            await audit_service.record_from_request(
                request,
                category="security",
                action="auth.mfa.recovery_regenerate_denied",
                outcome="denied",
                actor_type="user",
                actor_id=user.id,
                actor_name=user.username,
                target_type="user",
                target_id=user.id,
                target_label=user.username,
                summary=f"Denied recovery code regeneration for '{user.username}'",
                db=db,
            )
            await db.commit()
            await rate_limiter.record_mfa_failure(auth.user.username_normalized)
            raise AppHTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Current password is incorrect.",
                error_code=ErrorCode.AUTH_CURRENT_PASSWORD_INCORRECT,
            )

        factor = await verify_user_mfa_factor(
            db,
            cipher,
            user,
            payload.code,
            allow_recovery=False,
        )
        if factor.outcome != "totp":
            action = (
                "auth.mfa.replay_rejected"
                if factor.outcome == "replay"
                else "auth.mfa.recovery_regenerate_denied"
            )
            await audit_service.record_from_request(
                request,
                category="security",
                action=action,
                outcome="denied",
                actor_type="user",
                actor_id=user.id,
                actor_name=user.username,
                target_type="user",
                target_id=user.id,
                target_label=user.username,
                summary=(
                    f"Rejected 2FA code during recovery code regeneration for '{user.username}'"
                ),
                db=db,
            )
            await db.commit()
            await rate_limiter.record_mfa_failure(auth.user.username_normalized)
            detail = (
                "This verification code has already been used. Wait for the next code."
                if factor.outcome == "replay"
                else "Invalid authenticator code."
            )
            error_code = (
                ErrorCode.AUTH_MFA_CODE_REPLAYED
                if factor.outcome == "replay"
                else ErrorCode.AUTH_MFA_INVALID_AUTHENTICATOR_CODE
            )
            raise AppHTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=detail,
                error_code=error_code,
            )

        codes = await regenerate_recovery_codes(db, user)
        await audit_service.record_from_request(
            request,
            category="auth",
            action="auth.mfa.recovery_regenerated",
            outcome="success",
            actor_type="user",
            actor_id=user.id,
            actor_name=user.username,
            target_type="user",
            target_id=user.id,
            target_label=user.username,
            summary=f"Regenerated 2FA recovery codes for '{user.username}'",
            db=db,
        )
        await db.commit()

    await rate_limiter.reset_mfa_failures(auth.user.username_normalized)
    return MfaRecoveryCodesResponse(enabled=True, recovery_codes=codes)


@router.post("/mfa/disable", response_model=MessageResponse)
async def mfa_disable(
    payload: MfaDisableRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> MessageResponse:
    """Disable TOTP 2FA after verifying current password and a TOTP or recovery code."""
    settings: Settings = request.app.state.settings
    client_ip = get_client_ip(request, settings)
    await _enforce_mfa_rate_limit(
        request,
        client_ip=client_ip,
        subject_key=auth.user.username_normalized,
        username_for_audit=auth.user.username,
        user_id_for_audit=auth.user.id,
    )

    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    cipher: SecretCipher = request.app.state.cipher
    audit_service: AuditService = request.app.state.audit_service
    rate_limiter: AuthRateLimiter = request.app.state.rate_limiter

    async with session_factory() as db:
        user = await db.get(User, auth.user.id)
        if user is None:
            raise AppHTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found.",
                error_code=ErrorCode.AUTH_USER_NOT_FOUND,
            )
        if not user.mfa_enabled:
            raise AppHTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Two-factor authentication is not enabled.",
                error_code=ErrorCode.AUTH_MFA_NOT_ENABLED,
            )
        if not await verify_password(user.password_hash, payload.current_password):
            await audit_service.record_from_request(
                request,
                category="security",
                action="auth.mfa.disable_denied",
                outcome="denied",
                actor_type="user",
                actor_id=user.id,
                actor_name=user.username,
                target_type="user",
                target_id=user.id,
                target_label=user.username,
                summary=f"Denied 2FA disable for '{user.username}' (invalid password)",
                db=db,
            )
            await db.commit()
            await rate_limiter.record_mfa_failure(auth.user.username_normalized)
            raise AppHTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Current password is incorrect.",
                error_code=ErrorCode.AUTH_CURRENT_PASSWORD_INCORRECT,
            )

        factor = await verify_user_mfa_factor(
            db,
            cipher,
            user,
            payload.code,
            allow_recovery=True,
        )
        if factor.outcome in {"replay", "invalid"}:
            action = (
                "auth.mfa.replay_rejected"
                if factor.outcome == "replay"
                else "auth.mfa.disable_denied"
            )
            await audit_service.record_from_request(
                request,
                category="security",
                action=action,
                outcome="denied",
                actor_type="user",
                actor_id=user.id,
                actor_name=user.username,
                target_type="user",
                target_id=user.id,
                target_label=user.username,
                summary=f"Rejected 2FA verification while disabling 2FA for '{user.username}'",
                db=db,
            )
            await db.commit()
            await rate_limiter.record_mfa_failure(auth.user.username_normalized)
            detail = (
                "This verification code has already been used. Wait for the next code."
                if factor.outcome == "replay"
                else "Invalid verification code."
            )
            error_code = (
                ErrorCode.AUTH_MFA_CODE_REPLAYED
                if factor.outcome == "replay"
                else ErrorCode.AUTH_MFA_INVALID_CODE
            )
            raise AppHTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=detail,
                error_code=error_code,
            )

        await disable_user_mfa(db, user, revoke_sessions=False)
        await audit_service.record_from_request(
            request,
            category="auth",
            action="auth.mfa.disabled",
            outcome="success",
            actor_type="user",
            actor_id=user.id,
            actor_name=user.username,
            target_type="user",
            target_id=user.id,
            target_label=user.username,
            summary=f"Disabled TOTP 2FA for '{user.username}'",
            details={"mfa_method": factor.outcome},
            db=db,
        )
        await db.commit()

    await rate_limiter.reset_mfa_failures(auth.user.username_normalized)
    return MessageResponse(detail="Two-factor authentication disabled.")


@router.post("/logout", response_model=MessageResponse)
async def logout(
    request: Request,
    response: Response,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> MessageResponse:
    """Revoke the active session and clear the session cookie."""
    settings: Settings = request.app.state.settings
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    audit_service: AuditService = request.app.state.audit_service
    async with session_factory() as db:
        await revoke_session(db, auth.session.id)
        await audit_service.record_from_request(
            request,
            category="auth",
            action="auth.logout",
            outcome="success",
            actor_type="user",
            actor_id=auth.user.id,
            actor_name=auth.user.username,
            target_type="user",
            target_id=auth.user.id,
            target_label=auth.user.username,
            summary=f"Signed out '{auth.user.username}'",
            db=db,
        )
        await db.commit()

    clear_session_cookie(response, request, settings)
    return MessageResponse(detail="Signed out.")


@router.post("/logout-all", response_model=MessageResponse)
async def logout_all(
    request: Request,
    response: Response,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> MessageResponse:
    """Revoke all active sessions for the authenticated user."""
    settings: Settings = request.app.state.settings
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    audit_service: AuditService = request.app.state.audit_service
    async with session_factory() as db:
        await revoke_all_user_sessions(db, auth.user.id)
        await audit_service.record_from_request(
            request,
            category="auth",
            action="auth.logout_all",
            outcome="success",
            actor_type="user",
            actor_id=auth.user.id,
            actor_name=auth.user.username,
            target_type="user",
            target_id=auth.user.id,
            target_label=auth.user.username,
            summary=f"Revoked all sessions for '{auth.user.username}'",
            db=db,
        )
        await db.commit()

    clear_session_cookie(response, request, settings)
    return MessageResponse(detail="All sessions revoked.")
