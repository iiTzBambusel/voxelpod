"""Add backup_configs, backups, and server_schedules tables for Stage 3.

Revision ID: 0005_backups
Revises: 0004_modpacks
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0005_backups"
down_revision: str | None = "0004_modpacks"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "backup_configs",
        sa.Column("id", sa.String(length=48), nullable=False),
        sa.Column("server_id", sa.String(length=48), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False, server_default="live"),
        sa.Column("max_backups", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("exclude_paths_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("before_commands_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("after_commands_json", sa.Text(), nullable=False, server_default="[]"),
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
        sa.ForeignKeyConstraint(["server_id"], ["servers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_backup_configs_server_id", "backup_configs", ["server_id"], unique=False)

    op.create_table(
        "backups",
        sa.Column("id", sa.String(length=48), nullable=False),
        sa.Column("server_id", sa.String(length=48), nullable=False),
        sa.Column("config_id", sa.String(length=48), nullable=True),
        sa.Column("config_name", sa.String(length=100), nullable=True),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("trigger", sa.String(length=24), nullable=False, server_default="manual"),
        sa.Column("mode", sa.String(length=24), nullable=False, server_default="offline"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="running"),
        sa.Column("restart_after", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("uncompressed_bytes", sa.BigInteger(), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["config_id"], ["backup_configs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["server_id"], ["servers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_backups_server_id", "backups", ["server_id"], unique=False)
    op.create_index("ix_backups_config_id", "backups", ["config_id"], unique=False)

    op.create_table(
        "server_schedules",
        sa.Column("id", sa.String(length=48), nullable=False),
        sa.Column("server_id", sa.String(length=48), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("backup_config_id", sa.String(length=48), nullable=True),
        sa.Column("custom_command", sa.String(length=500), nullable=True),
        sa.Column("schedule_type", sa.String(length=16), nullable=False),
        sa.Column("interval_value", sa.Integer(), nullable=True),
        sa.Column("interval_unit", sa.String(length=16), nullable=True),
        sa.Column("time_of_day", sa.String(length=5), nullable=True),
        sa.Column("day_of_week", sa.Integer(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "delete_after_execution",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(length=24), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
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
        sa.ForeignKeyConstraint(["backup_config_id"], ["backup_configs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["server_id"], ["servers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_server_schedules_server_id",
        "server_schedules",
        ["server_id"],
        unique=False,
    )
    op.create_index(
        "ix_server_schedules_backup_config_id",
        "server_schedules",
        ["backup_config_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_server_schedules_backup_config_id", table_name="server_schedules")
    op.drop_index("ix_server_schedules_server_id", table_name="server_schedules")
    op.drop_table("server_schedules")

    op.drop_index("ix_backups_config_id", table_name="backups")
    op.drop_index("ix_backups_server_id", table_name="backups")
    op.drop_table("backups")

    op.drop_index("ix_backup_configs_server_id", table_name="backup_configs")
    op.drop_table("backup_configs")
