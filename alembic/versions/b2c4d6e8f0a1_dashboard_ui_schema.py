"""dashboard_ui_schema

Revision ID: b2c4d6e8f0a1
Revises: ee0878686495
Create Date: 2026-10-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b2c4d6e8f0a1"
down_revision = "ee0878686495"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("campaigns") as batch:
        batch.add_column(sa.Column("attempt_limit", sa.Integer(), nullable=False, server_default="1"))
    with op.batch_alter_table("handoff_summaries") as batch:
        batch.add_column(sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table("callback_requests") as batch:
        batch.add_column(sa.Column("assignee_user_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("notes", sa.Text(), nullable=False, server_default=""))
        batch.create_foreign_key(
            "fk_callback_assignee",
            "user_accounts",
            ["assignee_user_id"],
            ["id"],
            ondelete="SET NULL",
        )
    with op.batch_alter_table("user_accounts") as batch:
        batch.add_column(sa.Column("available", sa.Boolean(), nullable=False, server_default=sa.true()))
        batch.add_column(sa.Column("working_hours_start", sa.Integer(), nullable=False, server_default="9"))
        batch.add_column(sa.Column("working_hours_end", sa.Integer(), nullable=False, server_default="17"))
        batch.add_column(
            sa.Column("timezone_name", sa.String(length=64), nullable=False, server_default="America/New_York")
        )
    op.create_table(
        "worker_heartbeats",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("worker_id", sa.String(length=80), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("detail", sa.String(length=200), nullable=False),
        sa.UniqueConstraint("worker_id"),
    )
    op.create_table(
        "sms_follow_up_policies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("delay_minutes_after_no_answer", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("max_follow_ups", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("sending_hours_start", sa.Integer(), nullable=False, server_default="9"),
        sa.Column("sending_hours_end", sa.Integer(), nullable=False, server_default="17"),
        sa.Column("timezone_name", sa.String(length=64), nullable=False, server_default="America/New_York"),
        sa.Column("template_body", sa.Text(), nullable=False, server_default=""),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("sms_follow_up_policies")
    op.drop_table("worker_heartbeats")
    with op.batch_alter_table("user_accounts") as batch:
        batch.drop_column("timezone_name")
        batch.drop_column("working_hours_end")
        batch.drop_column("working_hours_start")
        batch.drop_column("available")
    with op.batch_alter_table("callback_requests") as batch:
        batch.drop_constraint("fk_callback_assignee", type_="foreignkey")
        batch.drop_column("notes")
        batch.drop_column("assignee_user_id")
    with op.batch_alter_table("handoff_summaries") as batch:
        batch.drop_column("reviewed_at")
    with op.batch_alter_table("campaigns") as batch:
        batch.drop_column("attempt_limit")
