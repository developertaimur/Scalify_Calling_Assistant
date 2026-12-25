"""live_transfer_identity

Revision ID: c9d1e3f5a7b8
Revises: a7b9c1d3e5f7
Create Date: 2026-11-04
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c9d1e3f5a7b8"
down_revision = "a7b9c1d3e5f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "call_attempts",
        sa.Column("provisional_summary", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "call_attempts",
        sa.Column("provisional_summary_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "call_attempts",
        sa.Column("transfer_failure_reason", sa.String(length=500), nullable=False, server_default=""),
    )
    op.add_column(
        "call_attempts",
        sa.Column("transfer_whisper_summary", sa.Text(), nullable=False, server_default=""),
    )
    op.create_table(
        "operator_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("agent_display_name", sa.String(length=80), nullable=False, server_default="Amy"),
        sa.Column("specialist_name", sa.String(length=80), nullable=False, server_default="Jim"),
        sa.Column("specialist_named_person", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("shared_sales_queue", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("operator_settings")
    op.drop_column("call_attempts", "transfer_whisper_summary")
    op.drop_column("call_attempts", "transfer_failure_reason")
    op.drop_column("call_attempts", "provisional_summary_at")
    op.drop_column("call_attempts", "provisional_summary")
