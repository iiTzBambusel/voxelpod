"""Add modpack metadata columns to servers table for Stage 2 Modpack-Hub.

Revision ID: 0004_modpacks
Revises: 0003_servers
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0004_modpacks"
down_revision: str | None = "0003_servers"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("servers") as batch_op:
        batch_op.add_column(sa.Column("modpack_platform", sa.String(length=24), nullable=True))
        batch_op.add_column(sa.Column("modpack_project_id", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("modpack_slug", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("modpack_name", sa.String(length=160), nullable=True))
        batch_op.add_column(sa.Column("modpack_version_id", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("modpack_version_name", sa.String(length=128), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("servers") as batch_op:
        batch_op.drop_column("modpack_version_name")
        batch_op.drop_column("modpack_version_id")
        batch_op.drop_column("modpack_name")
        batch_op.drop_column("modpack_slug")
        batch_op.drop_column("modpack_project_id")
        batch_op.drop_column("modpack_platform")
