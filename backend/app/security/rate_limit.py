"""Two-tier in-memory sliding-window rate limiting for auth and setup endpoints."""

from __future__ import annotations

import asyncio
import math
import time
from collections import deque
from collections.abc import Callable


class SlidingWindowRateLimiter:
    """Thread/async-safe sliding-window rate limiter with injectable clock."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = asyncio.Lock()
        self._buckets: dict[tuple[str, str], deque[float]] = {}

    def _prune_locked(self, entries: deque[float], cutoff: float) -> None:
        while entries and entries[0] <= cutoff:
            entries.popleft()

    def _retry_after(self, entries: deque[float], now: float, window_seconds: int) -> int:
        if not entries:
            return 1
        remaining = (entries[0] + window_seconds) - now
        return max(1, math.ceil(remaining))

    async def check_only(
        self,
        bucket: str,
        key: str,
        *,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        """Check whether a key is currently within the limit without recording an attempt."""
        async with self._lock:
            now = self._clock()
            cutoff = now - window_seconds
            bucket_key = (bucket, key)
            entries = self._buckets.get(bucket_key)
            if entries is None:
                return True, 0
            self._prune_locked(entries, cutoff)
            if not entries:
                del self._buckets[bucket_key]
                return True, 0
            if len(entries) >= limit:
                return False, self._retry_after(entries, now, window_seconds)
            return True, 0

    async def record(self, bucket: str, key: str, *, window_seconds: int) -> None:
        """Record an event in the given bucket."""
        async with self._lock:
            now = self._clock()
            cutoff = now - window_seconds
            bucket_key = (bucket, key)
            entries = self._buckets.setdefault(bucket_key, deque())
            self._prune_locked(entries, cutoff)
            entries.append(now)

    async def check_and_record(
        self,
        bucket: str,
        key: str,
        *,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        """Atomically check the limit and record the attempt if allowed."""
        async with self._lock:
            now = self._clock()
            cutoff = now - window_seconds
            bucket_key = (bucket, key)
            entries = self._buckets.setdefault(bucket_key, deque())
            self._prune_locked(entries, cutoff)
            if len(entries) >= limit:
                return False, self._retry_after(entries, now, window_seconds)
            entries.append(now)
            return True, 0

    async def reset(self, bucket: str, key: str) -> None:
        """Clear all recorded attempts for a key."""
        async with self._lock:
            self._buckets.pop((bucket, key), None)


class AuthRateLimiter:
    """Two-tier rate limiter (per client IP and per normalized username) per ADR 0006."""

    LOGIN_IP_LIMIT = 10
    LOGIN_IP_WINDOW_SECONDS = 60
    LOGIN_USER_FAILURE_LIMIT = 5
    LOGIN_USER_WINDOW_SECONDS = 60

    SETUP_IP_LIMIT = 10
    SETUP_IP_WINDOW_SECONDS = 60
    SETUP_GLOBAL_FAILURE_LIMIT = 10
    SETUP_GLOBAL_WINDOW_SECONDS = 300

    MFA_IP_LIMIT = 10
    MFA_IP_WINDOW_SECONDS = 60
    MFA_USER_FAILURE_LIMIT = 5
    MFA_USER_WINDOW_SECONDS = 300

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._limiter = SlidingWindowRateLimiter(clock=clock)

    async def check_login(self, client_ip: str, username_normalized: str) -> tuple[bool, int]:
        """Check IP attempt limit and username failure limit before authentication."""
        ip_ok, ip_retry = await self._limiter.check_and_record(
            "login_ip",
            client_ip,
            limit=self.LOGIN_IP_LIMIT,
            window_seconds=self.LOGIN_IP_WINDOW_SECONDS,
        )
        if not ip_ok:
            return False, ip_retry

        if username_normalized:
            user_ok, user_retry = await self._limiter.check_only(
                "login_user_fail",
                username_normalized,
                limit=self.LOGIN_USER_FAILURE_LIMIT,
                window_seconds=self.LOGIN_USER_WINDOW_SECONDS,
            )
            if not user_ok:
                return False, user_retry

        return True, 0

    async def record_login_failure(self, username_normalized: str) -> None:
        """Record a failed login against the normalized username bucket."""
        if username_normalized:
            await self._limiter.record(
                "login_user_fail",
                username_normalized,
                window_seconds=self.LOGIN_USER_WINDOW_SECONDS,
            )

    async def reset_login_failures(self, username_normalized: str) -> None:
        """Clear failed login attempts for a username after successful authentication."""
        if username_normalized:
            await self._limiter.reset("login_user_fail", username_normalized)

    async def check_setup(self, client_ip: str) -> tuple[bool, int]:
        """Check per-IP and global setup failure limits before setup token verification."""
        ip_ok, ip_retry = await self._limiter.check_and_record(
            "setup_ip",
            client_ip,
            limit=self.SETUP_IP_LIMIT,
            window_seconds=self.SETUP_IP_WINDOW_SECONDS,
        )
        if not ip_ok:
            return False, ip_retry

        global_ok, global_retry = await self._limiter.check_only(
            "setup_token_fail",
            "global",
            limit=self.SETUP_GLOBAL_FAILURE_LIMIT,
            window_seconds=self.SETUP_GLOBAL_WINDOW_SECONDS,
        )
        if not global_ok:
            return False, global_retry
        return True, 0

    async def record_setup_failure(self) -> None:
        """Record an invalid setup token attempt."""
        await self._limiter.record(
            "setup_token_fail",
            "global",
            window_seconds=self.SETUP_GLOBAL_WINDOW_SECONDS,
        )

    async def check_mfa(self, client_ip: str, subject_key: str) -> tuple[bool, int]:
        """Check per-IP attempt limit and per-subject failure limit for 2FA verification."""
        ip_ok, ip_retry = await self._limiter.check_and_record(
            "mfa_ip",
            client_ip,
            limit=self.MFA_IP_LIMIT,
            window_seconds=self.MFA_IP_WINDOW_SECONDS,
        )
        if not ip_ok:
            return False, ip_retry

        if subject_key:
            user_ok, user_retry = await self._limiter.check_only(
                "mfa_user_fail",
                subject_key,
                limit=self.MFA_USER_FAILURE_LIMIT,
                window_seconds=self.MFA_USER_WINDOW_SECONDS,
            )
            if not user_ok:
                return False, user_retry

        return True, 0

    async def record_mfa_failure(self, subject_key: str) -> None:
        """Record a failed 2FA verification attempt."""
        if subject_key:
            await self._limiter.record(
                "mfa_user_fail",
                subject_key,
                window_seconds=self.MFA_USER_WINDOW_SECONDS,
            )

    async def reset_mfa_failures(self, subject_key: str) -> None:
        """Clear failed 2FA verification attempts after success."""
        if subject_key:
            await self._limiter.reset("mfa_user_fail", subject_key)
