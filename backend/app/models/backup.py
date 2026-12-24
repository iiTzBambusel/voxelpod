"""Backup configuration, backup archive, and server schedule ORM models."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class BackupConfig(Base):
    """Named backup profile belonging to a managed Minecraft server."""

    __tablename__ = "backup_configs"

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    server_id: Mapped[str] = mapped_column(
        String(48),
        ForeignKey("servers.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default="live")
    max_backups: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    exclude_paths_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    before_commands_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    after_commands_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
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


class Backup(Base):
    """Backup archive metadata and execution status."""

    __tablename__ = "backups"

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    server_id: Mapped[str] = mapped_column(
        String(48),
        ForeignKey("servers.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    config_id: Mapped[str | None] = mapped_column(
        String(48),
        ForeignKey("backup_configs.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    config_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    trigger: Mapped[str] = mapped_column(String(24), nullable=False, default="manual")
    mode: Mapped[str] = mapped_column(String(24), nullable=False, default="offline")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="running")
    restart_after: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    uncompressed_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    server_metadata_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ServerSchedule(Base):
    """General-purpose scheduled task for a managed Minecraft server."""

    __tablename__ = "server_schedules"

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    server_id: Mapped[str] = mapped_column(
        String(48),
        ForeignKey("servers.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    backup_config_id: Mapped[str | None] = mapped_column(
        String(48),
        ForeignKey("backup_configs.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    custom_command: Mapped[str | None] = mapped_column(String(500), nullable=True)
    schedule_type: Mapped[str] = mapped_column(String(16), nullable=False)
    interval_value: Mapped[int | None] = mapped_column(Integer, nullable=True)
    interval_unit: Mapped[str | None] = mapped_column(String(16), nullable=True)
    time_of_day: Mapped[str | None] = mapped_column(String(5), nullable=True)
    day_of_week: Mapped[int | None] = mapped_column(Integer, nullable=True)
    days_of_week_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    delete_after_execution: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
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
