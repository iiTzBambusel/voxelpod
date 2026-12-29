"""Add server_datapacks table for Etappe 7c datapack browser and management.

Revision ID: 0015_stage_7c_server_datapacks
Revises: 0014_stage_7b_server_mods
Create Date: 2026-12-29
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0015_stage_7c_server_datapacks"
down_revision: str | None = "0014_stage_7b_server_mods"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "server_datapacks",
        sa.Column("id", sa.String(length=48), nullable=False),
        sa.Column("server_id", sa.String(length=48), nullable=False),
        sa.Column("world_name", sa.String(length=128), nullable=False),
        sa.Column("platform", sa.String(length=16), nullable=False),
        sa.Column("project_id", sa.String(length=128), nullable=False),
        sa.Column("slug", sa.String(length=160), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("author", sa.String(length=160), nullable=True),
        sa.Column("icon_url", sa.String(length=1024), nullable=True),
        sa.Column("website_url", sa.String(length=1024), nullable=True),
        sa.Column("version_id", sa.String(length=128), nullable=False),
        sa.Column("version_name", sa.String(length=160), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("file_sha256", sa.String(length=64), nullable=False),
        sa.Column("file_sha512", sa.String(length=128), nullable=True),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("mc_version", sa.String(length=32), nullable=False),
        sa.Column(
            "installed_as_dependency",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("required_dependencies_json", sa.Text(), nullable=True),
        sa.Column(
            "installed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["server_id"], ["servers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "server_id",
            "world_name",
            "platform",
            "project_id",
            name="uq_server_datapacks_server_world_platform_project",
        ),
        sa.UniqueConstraint(
            "server_id",
            "world_name",
            "filename",
            name="uq_server_datapacks_server_world_filename",
        ),
    )
    op.create_index(
        "ix_server_datapacks_server_id",
        "server_datapacks",
        ["server_id"],
        unique=False,
    )
    op.create_index(
        "ix_server_datapacks_server_world",
        "server_datapacks",
        ["server_id", "world_name"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_server_datapacks_server_world", table_name="server_datapacks")
    op.drop_index("ix_server_datapacks_server_id", table_name="server_datapacks")
    op.drop_table("server_datapacks")
