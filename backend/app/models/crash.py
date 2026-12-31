"""ORM model for persistent server crash diagnostics."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, false, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ServerCrash(Base):
    """Persisted server crash record and reference to redacted container log snapshot."""

    __tablename__ = "server_crashes"
    __table_args__ = (Index("ix_server_crashes_server_occurred", "server_id", "occurred_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    server_id: Mapped[str] = mapped_column(
        String(48),
        ForeignKey("servers.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    container_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    container_finished_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        index=True,
        nullable=False,
        server_default=func.now(),
    )
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    oom_killed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )
    cause_code: Mapped[str] = mapped_column(
        String(48),
        nullable=False,
        default="unknown",
        server_default="unknown",
    )
    cause_summary: Mapped[str | None] = mapped_column(String(300), nullable=True)
    log_file: Mapped[str | None] = mapped_column(String(128), nullable=True)
    log_line_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    log_truncated: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )
