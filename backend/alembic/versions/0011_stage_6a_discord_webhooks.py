"""Create webhooks table for server and system Discord notifications.

Revision ID: 0011_stage_6a_discord_webhooks
Revises: 0010_stage_5e_backup_metadata
Create Date: 2026-12-25
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0011_stage_6a_discord_webhooks"
down_revision: str | None = "0010_stage_5e_backup_metadata"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "webhooks",
        sa.Column("id", sa.String(length=48), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("server_id", sa.String(length=48), nullable=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("url_masked", sa.String(length=200), nullable=False),
        sa.Column("events_json", sa.Text(), nullable=False),
        sa.Column("cooldown_seconds", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_triggered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(length=16), nullable=True),
        sa.Column("last_error", sa.String(length=300), nullable=True),
        sa.Column(
            "created_at",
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
    )
    op.create_index("ix_webhooks_scope", "webhooks", ["scope"])
    op.create_index("ix_webhooks_server_id", "webhooks", ["server_id"])


def downgrade() -> None:
    op.drop_index("ix_webhooks_server_id", table_name="webhooks")
    op.drop_index("ix_webhooks_scope", table_name="webhooks")
    op.drop_table("webhooks")
