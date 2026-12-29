"""SQLAlchemy ORM model for per-server world-scoped managed datapacks."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ServerDatapack(Base):
    """Installed datapack metadata tracked outside the Minecraft container mount."""

    __tablename__ = "server_datapacks"
    __table_args__ = (
        UniqueConstraint(
            "server_id",
            "world_name",
            "platform",
            "project_id",
            name="uq_server_datapacks_server_world_platform_project",
        ),
        UniqueConstraint(
            "server_id",
            "world_name",
            "filename",
            name="uq_server_datapacks_server_world_filename",
        ),
        Index("ix_server_datapacks_server_world", "server_id", "world_name"),
    )

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    server_id: Mapped[str] = mapped_column(
        String(48),
        ForeignKey("servers.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    world_name: Mapped[str] = mapped_column(String(128), nullable=False)
    platform: Mapped[str] = mapped_column(String(16), nullable=False)
    project_id: Mapped[str] = mapped_column(String(128), nullable=False)
    slug: Mapped[str] = mapped_column(String(160), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    author: Mapped[str | None] = mapped_column(String(160), nullable=True)
    icon_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    website_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    version_id: Mapped[str] = mapped_column(String(128), nullable=False)
    version_name: Mapped[str] = mapped_column(String(160), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_sha512: Mapped[str | None] = mapped_column(String(128), nullable=True)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    mc_version: Mapped[str] = mapped_column(String(32), nullable=False)
    installed_as_dependency: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )
    required_dependencies_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    installed_at: Mapped[datetime] = mapped_column(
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
