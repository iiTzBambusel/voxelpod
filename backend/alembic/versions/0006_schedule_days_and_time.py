"""Add days_of_week_json to server_schedules for multi-day weekly schedules.

Revision ID: 0006_schedule_days_and_time
Revises: 0005_backups
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0006_schedule_days_and_time"
down_revision: str | None = "0005_backups"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("server_schedules") as batch_op:
        batch_op.add_column(sa.Column("days_of_week_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("server_schedules") as batch_op:
        batch_op.drop_column("days_of_week_json")
