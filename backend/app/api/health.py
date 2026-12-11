"""Health check endpoint reporting database and Docker proxy readiness."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncEngine

from app import __version__
from app.db.session import check_db_health
from app.providers.base import ServerProvider

router = APIRouter(prefix="/api", tags=["health"])


class DatabaseHealthOut(BaseModel):
    ok: bool
    journal_mode: str
    foreign_keys: bool
    busy_timeout_ms: int


class HealthResponse(BaseModel):
    status: str
    version: str
    database: DatabaseHealthOut
    docker_proxy_ok: bool


@router.get("/health", response_model=HealthResponse)
async def get_health(request: Request) -> HealthResponse:
    """Return current backend, SQLite, and Docker socket-proxy health."""
    engine: AsyncEngine = request.app.state.db_engine
    provider: ServerProvider = request.app.state.provider

    db_health = await check_db_health(engine)
    proxy_ok = await provider.ping()
    overall = "ok" if (db_health.ok and proxy_ok) else "degraded"

    return HealthResponse(
        status=overall,
        version=__version__,
        database=DatabaseHealthOut(
            ok=db_health.ok,
            journal_mode=db_health.journal_mode,
            foreign_keys=db_health.foreign_keys,
            busy_timeout_ms=db_health.busy_timeout_ms,
        ),
        docker_proxy_ok=proxy_ok,
    )
