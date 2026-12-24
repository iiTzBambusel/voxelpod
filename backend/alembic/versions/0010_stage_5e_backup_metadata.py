"""Add server_metadata_json column to backups table.

Revision ID: 0010_stage_5e_backup_metadata
Revises: 0009_stage_5d_order_and_log_retention
Create Date: 2026-12-24
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0010_stage_5e_backup_metadata"
down_revision: str | None = "0009_stage_5d_order_and_log_retention"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column(
        "backups",
        sa.Column("server_metadata_json", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    with op.batch_alter_table("backups") as batch_op:
        batch_op.drop_column("server_metadata_json")
