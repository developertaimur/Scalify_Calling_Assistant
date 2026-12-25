"""missed_call_sms

Revision ID: c3d5e7f9a0b2
Revises: b2c4d6e8f0a1
Create Date: 2026-11-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c3d5e7f9a0b2"
down_revision = "b2c4d6e8f0a1"
branch_labels = None
depends_on = None

DEFAULT_TEMPLATE = (
    "Hi {{customer_name}}, this is Scalify Agency. We tried calling about our marketing, "
    "website, and design services. Interested in a quick chat? Reply with a convenient time. "
    "Reply STOP to opt out."
)


def upgrade() -> None:
    with op.batch_alter_table("message_attempts") as batch:
        batch.add_column(sa.Column("call_attempt_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("to_number", sa.String(length=20), nullable=False, server_default=""))
        batch.add_column(
            sa.Column("purpose", sa.String(length=64), nullable=False, server_default="missed_call_follow_up")
        )
        batch.add_column(sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_foreign_key(
            "fk_message_attempts_call_attempt",
            "call_attempts",
            ["call_attempt_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.execute(sa.text("UPDATE message_attempts SET updated_at = created_at WHERE updated_at IS NULL"))
    with op.batch_alter_table("message_attempts") as batch:
        batch.alter_column("updated_at", existing_type=sa.DateTime(timezone=True), nullable=False)
    with op.batch_alter_table("sms_follow_up_policies") as batch:
        batch.alter_column(
            "delay_minutes_after_no_answer",
            existing_type=sa.Integer(),
            server_default="2",
        )
    op.execute(
        sa.text(
            "UPDATE sms_follow_up_policies SET delay_minutes_after_no_answer = 2 "
            "WHERE delay_minutes_after_no_answer = 60"
        )
    )
    op.execute(
        sa.text(
            "UPDATE sms_follow_up_policies SET template_body = :body "
            "WHERE template_body IS NULL OR template_body = ''"
        ).bindparams(body=DEFAULT_TEMPLATE)
    )


def downgrade() -> None:
    with op.batch_alter_table("sms_follow_up_policies") as batch:
        batch.alter_column(
            "delay_minutes_after_no_answer",
            existing_type=sa.Integer(),
            server_default="60",
        )
    with op.batch_alter_table("message_attempts") as batch:
        batch.drop_constraint("fk_message_attempts_call_attempt", type_="foreignkey")
        batch.drop_column("updated_at")
        batch.drop_column("scheduled_for")
        batch.drop_column("purpose")
        batch.drop_column("to_number")
        batch.drop_column("call_attempt_id")
