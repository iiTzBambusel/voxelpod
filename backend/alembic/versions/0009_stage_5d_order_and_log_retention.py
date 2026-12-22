"""Add server sort_order and per-server log retention columns.

Revision ID: 0009_stage_5d_order_and_log_retention
Revises: 0008_audit_logs
Create Date: 2026-12-22
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0009_stage_5d_order_and_log_retention"
down_revision: str | None = "0008_audit_logs"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column(
        "servers",
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "servers",
        sa.Column("mc_log_retention_days", sa.Integer(), nullable=False, server_default="30"),
    )
    op.create_index("ix_servers_sort_order", "servers", ["sort_order"])

    conn = op.get_bind()
    rows = conn.execute(
        sa.text("SELECT id FROM servers ORDER BY created_at DESC, id ASC")
    ).fetchall()
    for idx, (server_id,) in enumerate(rows):
        conn.execute(
            sa.text("UPDATE servers SET sort_order = :idx WHERE id = :server_id"),
            {"idx": idx, "server_id": server_id},
        )


def downgrade() -> None:
    op.drop_index("ix_servers_sort_order", table_name="servers")
    with op.batch_alter_table("servers") as batch_op:
        batch_op.drop_column("mc_log_retention_days")
        batch_op.drop_column("sort_order")
