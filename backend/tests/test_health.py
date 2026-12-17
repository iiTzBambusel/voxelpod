"""Tests for /api/health endpoint and SPA fallback."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeServerProvider


def test_health_ok_with_healthy_proxy(tmp_settings: Settings) -> None:
    app = create_app(settings=tmp_settings, provider=FakeServerProvider(healthy=True))
    with TestClient(app) as client:
        response = client.get("/api/health")
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "ok"
        assert payload["docker_proxy_ok"] is True
        assert payload["database"]["ok"] is True
        assert payload["database"]["journal_mode"] == "wal"
        assert payload["database"]["foreign_keys"] is True
        assert payload["database"]["busy_timeout_ms"] == 5000


def test_health_degraded_when_proxy_unreachable(tmp_settings: Settings) -> None:
    app = create_app(settings=tmp_settings, provider=FakeServerProvider(healthy=False))
    with TestClient(app) as client:
        response = client.get("/api/health")
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "degraded"
        assert payload["docker_proxy_ok"] is False
        assert payload["database"]["ok"] is True


def test_spa_serves_favicon_and_blocks_traversal(
    tmp_settings: Settings,
    tmp_path: Path,
) -> None:
    static_dir = tmp_path / "dist"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html><body>VoxelPod</body></html>", encoding="utf-8")
    (static_dir / "favicon.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"></svg>',
        encoding="utf-8",
    )
    (tmp_path / "secret.txt").write_text("top-secret", encoding="utf-8")

    settings = tmp_settings.model_copy(update={"static_dir": static_dir})
    app = create_app(settings=settings, provider=FakeServerProvider(healthy=True))
    with TestClient(app) as client:
        favicon_resp = client.get("/favicon.svg")
        assert favicon_resp.status_code == 200
        assert "image/svg+xml" in favicon_resp.headers["content-type"]

        traversal_resp = client.get("/%2e%2e/secret.txt")
        assert traversal_resp.status_code == 404
        assert "top-secret" not in traversal_resp.text
