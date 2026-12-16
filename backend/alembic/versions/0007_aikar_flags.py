"""Add use_aikar_flags column to servers table.

Revision ID: 0007_aikar_flags
Revises: 0006_schedule_days_and_time
Create Date: 2026-12-16
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0007_aikar_flags"
down_revision: str | None = "0006_schedule_days_and_time"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("servers") as batch_op:
        batch_op.add_column(
            sa.Column(
                "use_aikar_flags",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("servers") as batch_op:
        batch_op.drop_column("use_aikar_flags")
