"""callback_busy_flow

Revision ID: f6a8b0c2d4e6
Revises: e5f7a9b0c2d4
Create Date: 2026-11-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f6a8b0c2d4e6"
down_revision = "e5f7a9b0c2d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("callback_requests") as batch:
        batch.add_column(sa.Column("retell_call_id", sa.String(length=80), nullable=False, server_default=""))
        batch.add_column(sa.Column("preferred_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("service_requested", sa.String(length=120), nullable=False, server_default=""))
        batch.add_column(sa.Column("main_requirement", sa.String(length=500), nullable=False, server_default=""))
        batch.add_column(sa.Column("conversation_summary", sa.Text(), nullable=False, server_default=""))
        batch.add_column(sa.Column("idempotency_key", sa.String(length=120), nullable=True))
        batch.create_index("ix_callback_requests_retell_call_id", ["retell_call_id"])
        batch.create_unique_constraint("uq_callback_idempotency_key", ["idempotency_key"])


def downgrade() -> None:
    with op.batch_alter_table("callback_requests") as batch:
        batch.drop_constraint("uq_callback_idempotency_key", type_="unique")
        batch.drop_index("ix_callback_requests_retell_call_id")
        batch.drop_column("idempotency_key")
        batch.drop_column("conversation_summary")
        batch.drop_column("main_requirement")
        batch.drop_column("service_requested")
        batch.drop_column("preferred_at")
        batch.drop_column("retell_call_id")
