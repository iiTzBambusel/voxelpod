"""In-memory fake ServerProvider for fast unit and API tests."""

from __future__ import annotations

from app.providers.base import (
    ContainerStatus,
    ProviderError,
    RconEndpoint,
    RuntimeState,
    ServerCreateSpec,
    validate_allowed_image,
)


class FakeServerProvider:
    """In-memory ServerProvider implementation without Docker dependency."""

    def __init__(self, *, healthy: bool = True) -> None:
        self.healthy = healthy
        self.pulled_images: list[str] = []
        self._containers: dict[str, tuple[ServerCreateSpec, RuntimeState]] = {}

    async def ping(self) -> bool:
        return self.healthy

    async def pull_image(self, image: str) -> None:
        validated = validate_allowed_image(image)
        self.pulled_images.append(validated)

    async def create_server(self, spec: ServerCreateSpec) -> str:
        container_id = f"fake-{spec.server_id}"
        self._containers[container_id] = (spec, "stopped")
        return container_id

    async def start_server(self, container_id: str) -> None:
        spec, _ = self._require(container_id)
        self._containers[container_id] = (spec, "running")

    async def stop_server(self, container_id: str, timeout_seconds: int = 30) -> None:
        _ = timeout_seconds
        spec, _ = self._require(container_id)
        self._containers[container_id] = (spec, "stopped")

    async def remove_server(self, container_id: str, force: bool = False) -> None:
        _ = force
        self._require(container_id)
        del self._containers[container_id]

    async def get_status(self, container_id: str) -> ContainerStatus:
        _, state = self._require(container_id)
        health = "healthy" if state == "running" else None
        return ContainerStatus(container_id=container_id, state=state, health=health, exit_code=0)

    async def get_rcon_endpoint(self, container_id: str) -> RconEndpoint:
        spec, _ = self._require(container_id)
        return RconEndpoint(host=f"voxelpod-mc-{spec.server_id}", port=25575)

    async def aclose(self) -> None:
        return None

    def _require(self, container_id: str) -> tuple[ServerCreateSpec, RuntimeState]:
        if container_id not in self._containers:
            raise ProviderError(f"Container '{container_id}' not found.")
        return self._containers[container_id]
