"""vm_sms_followup

Revision ID: e5f7a9b0c2d4
Revises: d4e6f8a0b1c3
Create Date: 2026-11-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e5f7a9b0c2d4"
down_revision = "d4e6f8a0b1c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("call_attempts") as batch:
        batch.add_column(
            sa.Column("voicemail_detected", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    # Backfill: prior voicemail_left implied detection.
    op.execute(sa.text("UPDATE call_attempts SET voicemail_detected = 1 WHERE voicemail_left = 1"))
    with op.batch_alter_table("voicemail_policies") as batch:
        batch.alter_column(
            "allow_sms_after_voicemail",
            existing_type=sa.Boolean(),
            server_default=sa.true(),
        )
    op.execute(sa.text("UPDATE voicemail_policies SET allow_sms_after_voicemail = 1"))
    with op.batch_alter_table("sms_follow_up_policies") as batch:
        batch.alter_column(
            "delay_minutes_after_no_answer",
            existing_type=sa.Integer(),
            server_default="10",
        )
    # Move previous 2-minute default to the new 10-minute workflow default.
    op.execute(
        sa.text(
            "UPDATE sms_follow_up_policies SET delay_minutes_after_no_answer = 10 "
            "WHERE delay_minutes_after_no_answer = 2"
        )
    )


def downgrade() -> None:
    with op.batch_alter_table("sms_follow_up_policies") as batch:
        batch.alter_column(
            "delay_minutes_after_no_answer",
            existing_type=sa.Integer(),
            server_default="2",
        )
    with op.batch_alter_table("voicemail_policies") as batch:
        batch.alter_column(
            "allow_sms_after_voicemail",
            existing_type=sa.Boolean(),
            server_default=sa.false(),
        )
    with op.batch_alter_table("call_attempts") as batch:
        batch.drop_column("voicemail_detected")
