"""Minecraft server ORM model."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text, false, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Server(Base):
    """Managed Minecraft server record with separated runtime state and operation lock."""

    __tablename__ = "servers"

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    mc_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    mc_version: Mapped[str] = mapped_column(String(32), nullable=False, default="LATEST")
    detected_mc_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    modpack_platform: Mapped[str | None] = mapped_column(String(24), nullable=True)
    modpack_project_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    modpack_slug: Mapped[str | None] = mapped_column(String(128), nullable=True)
    modpack_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    modpack_version_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    modpack_version_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    image: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        default="itzg/minecraft-server:latest",
    )
    memory_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=2048)
    use_aikar_flags: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )
    jvm_flags_preset: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="none",
        server_default="none",
    )
    pre_upgrade_backup_failed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )
    last_oom_killed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )
    sort_order: Mapped[int] = mapped_column(
        Integer,
        index=True,
        nullable=False,
        default=0,
        server_default="0",
    )
    mc_log_retention_days: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=30,
        server_default="30",
    )
    host_port: Mapped[int] = mapped_column(Integer, unique=True, index=True, nullable=False)
    container_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    runtime_state: Mapped[str] = mapped_column(
        String(32),
        index=True,
        nullable=False,
        default="not_created",
    )
    runtime_health: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_crash_cause: Mapped[str | None] = mapped_column(String(48), nullable=True)
    last_crash_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    active_operation: Mapped[str] = mapped_column(String(32), nullable=False, default="none")
    operation_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    eula_accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
