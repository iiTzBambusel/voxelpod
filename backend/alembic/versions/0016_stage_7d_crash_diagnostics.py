"""Add server_crashes table and server last_crash_* columns for Etappe 7d.

Revision ID: 0016_stage_7d_crash_diagnostics
Revises: 0015_stage_7c_server_datapacks
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0016_stage_7d_crash_diagnostics"
down_revision: str | None = "0015_stage_7c_server_datapacks"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "server_crashes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("server_id", sa.String(length=48), nullable=False),
        sa.Column("container_id", sa.String(length=128), nullable=True),
        sa.Column("container_finished_at", sa.String(length=64), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("exit_code", sa.Integer(), nullable=True),
        sa.Column("oom_killed", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("cause_code", sa.String(length=48), server_default="unknown", nullable=False),
        sa.Column("cause_summary", sa.String(length=300), nullable=True),
        sa.Column("log_file", sa.String(length=128), nullable=True),
        sa.Column("log_line_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("log_truncated", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.ForeignKeyConstraint(["server_id"], ["servers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_server_crashes_server_id", "server_crashes", ["server_id"])
    op.create_index("ix_server_crashes_occurred_at", "server_crashes", ["occurred_at"])
    op.create_index(
        "ix_server_crashes_server_occurred",
        "server_crashes",
        ["server_id", "occurred_at"],
    )

    with op.batch_alter_table("servers") as batch_op:
        batch_op.add_column(sa.Column("last_crash_cause", sa.String(length=48), nullable=True))
        batch_op.add_column(sa.Column("last_crash_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("servers") as batch_op:
        batch_op.drop_column("last_crash_at")
        batch_op.drop_column("last_crash_cause")

    op.drop_index("ix_server_crashes_server_occurred", table_name="server_crashes")
    op.drop_index("ix_server_crashes_occurred_at", table_name="server_crashes")
    op.drop_index("ix_server_crashes_server_id", table_name="server_crashes")
    op.drop_table("server_crashes")
