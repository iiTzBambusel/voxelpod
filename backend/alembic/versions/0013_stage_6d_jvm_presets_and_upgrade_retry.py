"""Add jvm_flags_preset, pre_upgrade_backup_failed, and last_oom_killed to servers.

Revision ID: 0013_stage_6d_jvm_presets_and_upgrade_retry
Revises: 0012_stage_6c_totp_mfa
Create Date: 2026-12-27
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0013_stage_6d_jvm_presets_and_upgrade_retry"
down_revision: str | None = "0012_stage_6c_totp_mfa"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("servers") as batch_op:
        batch_op.add_column(
            sa.Column(
                "jvm_flags_preset",
                sa.String(length=24),
                nullable=False,
                server_default="none",
            )
        )
        batch_op.add_column(
            sa.Column(
                "pre_upgrade_backup_failed",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(
            sa.Column(
                "last_oom_killed",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )

    servers_table = sa.table(
        "servers",
        sa.column("use_aikar_flags", sa.Boolean()),
        sa.column("jvm_flags_preset", sa.String(length=24)),
    )
    op.execute(
        servers_table.update()
        .where(servers_table.c.use_aikar_flags.is_(True))
        .values(jvm_flags_preset="aikar")
    )


def downgrade() -> None:
    with op.batch_alter_table("servers") as batch_op:
        batch_op.drop_column("last_oom_killed")
        batch_op.drop_column("pre_upgrade_backup_failed")
        batch_op.drop_column("jvm_flags_preset")
