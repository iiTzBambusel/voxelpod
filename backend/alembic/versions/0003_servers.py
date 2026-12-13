"""Add servers table for Stage 1c server lifecycle management.

Revision ID: 0003_servers
Revises: 0002_auth_sessions_and_secrets
Create Date: 2026-12-13
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0003_servers"
down_revision: str | None = "0002_auth_sessions_and_secrets"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "servers",
        sa.Column("id", sa.String(length=48), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("mc_type", sa.String(length=32), nullable=False),
        sa.Column("mc_version", sa.String(length=32), nullable=False),
        sa.Column("detected_mc_version", sa.String(length=32), nullable=True),
        sa.Column("image", sa.String(length=128), nullable=False),
        sa.Column("memory_mb", sa.Integer(), nullable=False),
        sa.Column("host_port", sa.Integer(), nullable=False),
        sa.Column("container_id", sa.String(length=128), nullable=True),
        sa.Column("runtime_state", sa.String(length=32), nullable=False),
        sa.Column("runtime_health", sa.String(length=32), nullable=True),
        sa.Column("last_exit_code", sa.Integer(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("active_operation", sa.String(length=32), nullable=False),
        sa.Column("operation_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("eula_accepted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_servers_name", "servers", ["name"], unique=False)
    op.create_index("ix_servers_mc_type", "servers", ["mc_type"], unique=False)
    op.create_index("ix_servers_host_port", "servers", ["host_port"], unique=True)
    op.create_index("ix_servers_runtime_state", "servers", ["runtime_state"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_servers_runtime_state", table_name="servers")
    op.drop_index("ix_servers_host_port", table_name="servers")
    op.drop_index("ix_servers_mc_type", table_name="servers")
    op.drop_index("ix_servers_name", table_name="servers")
    op.drop_table("servers")
