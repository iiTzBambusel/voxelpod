"""Create audit_logs table for append-only security and admin audit trail.

Revision ID: 0008_audit_logs
Revises: 0007_aikar_flags
Create Date: 2026-12-17
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0008_audit_logs"
down_revision: str | None = "0007_aikar_flags"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("actor_type", sa.String(length=16), nullable=False),
        sa.Column("actor_id", sa.String(length=64), nullable=True),
        sa.Column("actor_name", sa.String(length=100), nullable=True),
        sa.Column("server_id", sa.String(length=64), nullable=True),
        sa.Column("target_type", sa.String(length=32), nullable=True),
        sa.Column("target_id", sa.String(length=128), nullable=True),
        sa.Column("target_label", sa.String(length=160), nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("summary", sa.String(length=300), nullable=False),
        sa.Column("details_json", sa.Text(), nullable=True),
    )
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])
    op.create_index(
        "ix_audit_logs_category_created",
        "audit_logs",
        ["category", "created_at"],
    )
    op.create_index(
        "ix_audit_logs_outcome_created",
        "audit_logs",
        ["outcome", "created_at"],
    )
    op.create_index(
        "ix_audit_logs_server_created",
        "audit_logs",
        ["server_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_audit_logs_server_created", table_name="audit_logs")
    op.drop_index("ix_audit_logs_outcome_created", table_name="audit_logs")
    op.drop_index("ix_audit_logs_category_created", table_name="audit_logs")
    op.drop_index("ix_audit_logs_created_at", table_name="audit_logs")
    op.drop_table("audit_logs")
