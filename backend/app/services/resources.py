"""Host system resource monitoring, RAM overcommit calculations, and container stats cache."""

from __future__ import annotations

import asyncio
import os
import shutil
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.providers.base import ContainerStats, ServerProvider
from app.schemas.server import HostMemorySummary


def parse_proc_meminfo(content: str) -> tuple[int, int, int] | None:
    """Parse /proc/meminfo into (total_mb, used_mb, available_mb)."""
    values_kb: dict[str, int] = {}
    for line in content.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", maxsplit=1)
        parts = rest.strip().split()
        if not parts:
            continue
        try:
            values_kb[key.strip()] = int(parts[0])
        except ValueError:
            continue

    total_kb = values_kb.get("MemTotal")
    if total_kb is None or total_kb <= 0:
        return None

    available_kb = values_kb.get("MemAvailable")
    if available_kb is None:
        free_kb = values_kb.get("MemFree", 0)
        buffers_kb = values_kb.get("Buffers", 0)
        cached_kb = values_kb.get("Cached", 0)
        available_kb = free_kb + buffers_kb + cached_kb

    available_kb = max(0, min(total_kb, available_kb))
    used_kb = max(0, total_kb - available_kb)
    return total_kb // 1024, used_kb // 1024, available_kb // 1024


def parse_proc_stat_cpu(content: str) -> tuple[int, int] | None:
    """Parse aggregate CPU line from /proc/stat into (total_jiffies, idle_jiffies)."""
    for line in content.splitlines():
        if not line.startswith("cpu "):
            continue
        parts = line.split()[1:]
        if len(parts) < 4:
            return None
        try:
            nums = [int(item) for item in parts]
        except ValueError:
            return None
        idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
        total = sum(nums)
        return total, idle
    return None


def compute_cpu_percent(prev: tuple[int, int], curr: tuple[int, int]) -> float:
    """Compute host CPU utilization percentage between two /proc/stat samples."""
    total_delta = curr[0] - prev[0]
    idle_delta = curr[1] - prev[1]
    if total_delta <= 0:
        return 0.0
    busy = max(0, total_delta - max(0, idle_delta))
    return round(min(100.0, (busy / total_delta) * 100.0), 1)


@dataclass(frozen=True, slots=True)
class HostResourceSnapshot:
    """Normalized host CPU, memory, and data-volume disk utilization."""

    available: bool
    cpu_percent: float
    cpu_cores: int
    memory_total_mb: int | None
    memory_used_mb: int | None
    memory_available_mb: int | None
    memory_percent: float
    recorded_at: datetime
    disk_total_bytes: int | None = None
    disk_used_bytes: int | None = None
    disk_free_bytes: int | None = None
    disk_percent: float = 0.0


class HostResourceMonitor:
    """Reads host-wide CPU, RAM, and data-volume disk metrics with short TTL caching."""

    def __init__(
        self,
        *,
        meminfo_path: Path = Path("/proc/meminfo"),
        stat_path: Path = Path("/proc/stat"),
        disk_path: Path | None = None,
        sample_delay_seconds: float = 0.15,
        cache_ttl_seconds: float = 2.0,
    ) -> None:
        self._meminfo_path = meminfo_path
        self._stat_path = stat_path
        self._disk_path = disk_path
        self._sample_delay_seconds = sample_delay_seconds
        self._cache_ttl_seconds = cache_ttl_seconds
        self._lock = asyncio.Lock()
        self._prev_cpu: tuple[int, int] | None = None
        self._cached: tuple[float, HostResourceSnapshot] | None = None

    def get_host_memory_mb(self) -> int | None:
        """Return total host RAM in MB from /proc/meminfo, or None if unavailable."""
        try:
            content = self._meminfo_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        parsed = parse_proc_meminfo(content)
        return parsed[0] if parsed is not None else None

    def get_disk_free_bytes(self) -> int | None:
        """Return free bytes on the VoxelPod data volume, or None if unavailable."""
        disk_tuple = self._read_disk_sample()
        return disk_tuple[2] if disk_tuple is not None else None

    def _read_cpu_sample(self) -> tuple[int, int] | None:
        try:
            content = self._stat_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        return parse_proc_stat_cpu(content)

    def _read_mem_sample(self) -> tuple[int, int, int] | None:
        try:
            content = self._meminfo_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        return parse_proc_meminfo(content)

    def _read_disk_sample(self) -> tuple[int, int, int] | None:
        if self._disk_path is None:
            return None
        try:
            usage = shutil.disk_usage(self._disk_path)
        except OSError:
            return None
        if usage.total <= 0:
            return None
        used = max(0, usage.total - usage.free)
        return usage.total, used, usage.free

    async def sample(self) -> HostResourceSnapshot:
        """Return a cached or freshly sampled host-wide CPU, RAM, and disk snapshot."""
        now_mono = time.monotonic()
        if self._cached is not None and (now_mono - self._cached[0]) < self._cache_ttl_seconds:
            return self._cached[1]

        async with self._lock:
            now_mono = time.monotonic()
            if self._cached is not None and (now_mono - self._cached[0]) < self._cache_ttl_seconds:
                return self._cached[1]

            mem_tuple = await asyncio.to_thread(self._read_mem_sample)
            disk_tuple = await asyncio.to_thread(self._read_disk_sample)
            cpu_curr = await asyncio.to_thread(self._read_cpu_sample)
            if cpu_curr is not None and self._prev_cpu is None:
                self._prev_cpu = cpu_curr
                if self._sample_delay_seconds > 0:
                    await asyncio.sleep(self._sample_delay_seconds)
                    cpu_curr = await asyncio.to_thread(self._read_cpu_sample)

            cpu_percent = 0.0
            if cpu_curr is not None and self._prev_cpu is not None:
                cpu_percent = compute_cpu_percent(self._prev_cpu, cpu_curr)
            if cpu_curr is not None:
                self._prev_cpu = cpu_curr

            cpu_cores = os.cpu_count() or 1
            if mem_tuple is not None:
                total_mb, used_mb, available_mb = mem_tuple
                memory_percent = round((used_mb / total_mb) * 100.0, 1) if total_mb > 0 else 0.0
            else:
                total_mb = None
                used_mb = None
                available_mb = None
                memory_percent = 0.0

            if disk_tuple is not None:
                disk_total_bytes, disk_used_bytes, disk_free_bytes = disk_tuple
                disk_percent = round((disk_used_bytes / disk_total_bytes) * 100.0, 1)
            else:
                disk_total_bytes = None
                disk_used_bytes = None
                disk_free_bytes = None
                disk_percent = 0.0

            snapshot = HostResourceSnapshot(
                available=mem_tuple is not None or cpu_curr is not None or disk_tuple is not None,
                cpu_percent=cpu_percent,
                cpu_cores=cpu_cores,
                memory_total_mb=total_mb,
                memory_used_mb=used_mb,
                memory_available_mb=available_mb,
                memory_percent=memory_percent,
                recorded_at=datetime.now(UTC),
                disk_total_bytes=disk_total_bytes,
                disk_used_bytes=disk_used_bytes,
                disk_free_bytes=disk_free_bytes,
                disk_percent=disk_percent,
            )
            self._cached = (time.monotonic(), snapshot)
            return snapshot


class ServerStatsCache:
    """Short-lived per-server cache to avoid hammering Docker /stats on parallel polls."""

    def __init__(self, *, ttl_seconds: float = 2.0) -> None:
        self._ttl_seconds = ttl_seconds
        self._entries: dict[str, tuple[float, ContainerStats]] = {}

    async def get_stats(
        self,
        server_id: str,
        container_id: str,
        provider: ServerProvider,
    ) -> ContainerStats:
        now = time.monotonic()
        cached = self._entries.get(server_id)
        if cached is not None and (now - cached[0]) < self._ttl_seconds:
            return cached[1]
        stats = await provider.get_stats(container_id)
        self._entries[server_id] = (time.monotonic(), stats)
        return stats

    def invalidate(self, server_id: str) -> None:
        self._entries.pop(server_id, None)


def compute_host_memory_summary(
    *,
    host_total_memory_mb: int | None,
    allocated_running_memory_mb: int,
    allocated_total_memory_mb: int,
    warning_threshold_percent: int,
    confirm_threshold_percent: int,
) -> HostMemorySummary:
    """Compute RAM overcommit summary for dashboard, create/edit modals, and start checks."""
    if host_total_memory_mb is not None and host_total_memory_mb > 0:
        running_pct = round((allocated_running_memory_mb / host_total_memory_mb) * 100.0, 1)
        overcommit_warning = running_pct >= float(warning_threshold_percent)
    else:
        running_pct = None
        overcommit_warning = False

    return HostMemorySummary(
        host_total_memory_mb=host_total_memory_mb,
        allocated_running_memory_mb=allocated_running_memory_mb,
        allocated_total_memory_mb=allocated_total_memory_mb,
        warning_threshold_percent=warning_threshold_percent,
        confirm_threshold_percent=confirm_threshold_percent,
        running_allocated_percent=running_pct,
        overcommit_warning=overcommit_warning,
    )
