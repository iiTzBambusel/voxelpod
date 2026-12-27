"""In-memory fake ServerProvider for fast unit and API tests."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime

from app.providers.base import (
    ContainerEvent,
    ContainerNotFoundError,
    ContainerStats,
    ContainerStatus,
    ManagedContainer,
    ProviderError,
    RconEndpoint,
    RuntimeState,
    ServerCreateSpec,
    calculate_container_headroom_mb,
    validate_allowed_image,
)


class FakeServerProvider:
    """In-memory ServerProvider implementation without Docker dependency."""

    def __init__(self, *, healthy: bool = True) -> None:
        self.healthy = healthy
        self.pulled_images: list[str] = []
        self.local_images: set[str] = set()
        self.external_ports: set[int] = set()
        self._containers: dict[str, tuple[ServerCreateSpec, RuntimeState]] = {}
        self._oom_killed: set[str] = set()
        self._stats: dict[str, ContainerStats] = {}
        self._logs: dict[str, list[str]] = {}
        self._log_subscribers: dict[str, set[asyncio.Queue[str | None]]] = {}
        self._event_subscribers: set[asyncio.Queue[ContainerEvent]] = set()
        self.pull_delay_seconds: float = 0.0
        self.fail_next_create: str | None = None

    async def ping(self) -> bool:
        return self.healthy

    async def pull_image(self, image: str) -> None:
        validated = validate_allowed_image(image)
        if self.pull_delay_seconds > 0:
            await asyncio.sleep(self.pull_delay_seconds)
        self.pulled_images.append(validated)
        self.local_images.add(validated)

    async def ensure_image(self, image: str) -> None:
        validated = validate_allowed_image(image)
        if validated not in self.local_images:
            await self.pull_image(validated)

    async def create_server(self, spec: ServerCreateSpec) -> str:
        if self.fail_next_create is not None:
            msg = self.fail_next_create
            self.fail_next_create = None
            raise ProviderError(msg)
        container_id = f"fake-{spec.server_id}"
        self._containers[container_id] = (spec, "stopped")
        self._logs.setdefault(container_id, [])
        return container_id

    async def start_server(self, container_id: str) -> None:
        spec, _ = self._require(container_id)
        self._oom_killed.discard(container_id)
        self._containers[container_id] = (spec, "running")
        if spec.modpack is not None:
            self.append_log(
                container_id,
                f"[Server] Starting {spec.mc_type} modpack "
                f"{spec.modpack.project_id} ({spec.server_id})",
            )
        else:
            self.append_log(
                container_id,
                f"[Server] Starting {spec.mc_type} server {spec.server_id}",
            )

    async def stop_server(self, container_id: str, timeout_seconds: int = 30) -> None:
        _ = timeout_seconds
        spec, _ = self._require(container_id)
        self._containers[container_id] = (spec, "stopped")
        self.append_log(container_id, f"[Server] Stopping server {spec.server_id}")
        self._notify_log_eof(container_id)

    async def restart_server(self, container_id: str, timeout_seconds: int = 30) -> None:
        _ = timeout_seconds
        spec, _ = self._require(container_id)
        self._oom_killed.discard(container_id)
        self._containers[container_id] = (spec, "running")
        self.append_log(container_id, f"[Server] Restarted server {spec.server_id}")

    async def remove_server(self, container_id: str, force: bool = False) -> None:
        _ = force
        self._require(container_id)
        self._oom_killed.discard(container_id)
        del self._containers[container_id]
        self._notify_log_eof(container_id)

    async def get_status(self, container_id: str) -> ContainerStatus:
        _, state = self._require(container_id)
        health = "healthy" if state == "running" else None
        exit_code = 1 if state == "crashed" else 0
        return ContainerStatus(
            container_id=container_id,
            state=state,
            health=health,
            exit_code=exit_code,
            oom_killed=(container_id in self._oom_killed),
        )

    async def get_stats(self, container_id: str) -> ContainerStats:
        spec, _ = self._require(container_id)
        configured = self._stats.get(container_id)
        if configured is not None:
            return configured
        limit_bytes = (
            (spec.memory_mb + calculate_container_headroom_mb(spec.memory_mb)) * 1024 * 1024
        )
        usage_bytes = min(limit_bytes, 512 * 1024 * 1024)
        return ContainerStats(
            cpu_percent=12.5,
            memory_usage_bytes=usage_bytes,
            memory_limit_bytes=limit_bytes,
            memory_percent=round((usage_bytes / limit_bytes) * 100.0, 1),
            online_cpus=4,
            recorded_at=datetime.now(UTC),
        )

    async def get_rcon_endpoint(self, container_id: str) -> RconEndpoint:
        spec, _ = self._require(container_id)
        return RconEndpoint(host=f"voxelpod-mc-{spec.server_id}", port=25575)

    async def list_managed_containers(self) -> list[ManagedContainer]:
        if not self.healthy:
            raise ProviderError("Docker proxy unreachable.")
        return [
            ManagedContainer(
                container_id=cid,
                server_id=spec.server_id,
                name=f"voxelpod-mc-{spec.server_id}",
                state="running" if state in ("running", "starting") else "exited",
                status_text=state,
            )
            for cid, (spec, state) in self._containers.items()
        ]

    async def list_used_docker_ports(self) -> set[int]:
        if not self.healthy:
            raise ProviderError("Docker proxy unreachable.")
        ports = set(self.external_ports)
        for spec, _ in self._containers.values():
            ports.add(spec.host_port)
        return ports

    async def stream_logs(
        self,
        container_id: str,
        *,
        tail: int = 200,
        follow: bool = True,
    ) -> AsyncIterator[str]:
        self._require(container_id)
        existing = self._logs.get(container_id, [])
        initial = existing[-tail:] if tail > 0 else []
        for line in initial:
            yield line

        if not follow:
            return

        queue: asyncio.Queue[str | None] = asyncio.Queue()
        subs = self._log_subscribers.setdefault(container_id, set())
        subs.add(queue)
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
        finally:
            subs.discard(queue)

    async def watch_events(self) -> AsyncIterator[ContainerEvent]:
        if not self.healthy:
            raise ProviderError("Docker proxy unreachable.")
        queue: asyncio.Queue[ContainerEvent] = asyncio.Queue()
        self._event_subscribers.add(queue)
        try:
            while True:
                yield await queue.get()
        finally:
            self._event_subscribers.discard(queue)

    async def aclose(self) -> None:
        return None

    # --- Test helpers ---

    def set_state(self, container_id: str, state: RuntimeState) -> None:
        spec, _ = self._require(container_id)
        self._containers[container_id] = (spec, state)

    def mark_oom_killed(self, container_id: str, oom_killed: bool = True) -> None:
        self._require(container_id)
        if oom_killed:
            self._oom_killed.add(container_id)
        else:
            self._oom_killed.discard(container_id)

    def set_stats(self, container_id: str, stats: ContainerStats) -> None:
        self._require(container_id)
        self._stats[container_id] = stats

    def append_log(self, container_id: str, line: str) -> None:
        self._logs.setdefault(container_id, []).append(line)
        for queue in list(self._log_subscribers.get(container_id, ())):
            queue.put_nowait(line)

    def _notify_log_eof(self, container_id: str) -> None:
        for queue in list(self._log_subscribers.get(container_id, ())):
            queue.put_nowait(None)

    def emit_event(self, event: ContainerEvent) -> None:
        for queue in list(self._event_subscribers):
            queue.put_nowait(event)

    def _require(self, container_id: str) -> tuple[ServerCreateSpec, RuntimeState]:
        if container_id not in self._containers:
            raise ContainerNotFoundError(f"Container '{container_id}' not found.")
        return self._containers[container_id]
