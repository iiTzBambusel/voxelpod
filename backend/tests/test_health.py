"""Tests for /api/health endpoint and SPA fallback."""

from __future__ import annotations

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
