"""Add server_mods table for Etappe 7b mod browser and management.

Revision ID: 0014_stage_7b_server_mods
Revises: 0013_stage_6d_jvm_presets_and_upgrade_retry
Create Date: 2026-12-29
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0014_stage_7b_server_mods"
down_revision: str | None = "0013_stage_6d_jvm_presets_and_upgrade_retry"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "server_mods",
        sa.Column("id", sa.String(length=48), nullable=False),
        sa.Column("server_id", sa.String(length=48), nullable=False),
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
        sa.Column("loader", sa.String(length=24), nullable=False),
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
            "platform",
            "project_id",
            name="uq_server_mods_server_platform_project",
        ),
        sa.UniqueConstraint(
            "server_id",
            "filename",
            name="uq_server_mods_server_filename",
        ),
    )
    op.create_index("ix_server_mods_server_id", "server_mods", ["server_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_server_mods_server_id", table_name="server_mods")
    op.drop_table("server_mods")
