"""voicemail_policy

Revision ID: d4e6f8a0b1c3
Revises: c3d5e7f9a0b2
Create Date: 2026-11-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d4e6f8a0b1c3"
down_revision = "c3d5e7f9a0b2"
branch_labels = None
depends_on = None

COLD = (
    "Hi {{customer_name}}, this is Scalify Agency's sales assistant. I'm reaching out about "
    "{{service_needed}} for your business. If you'd like to discuss it, please call our team at "
    "{{callback_number}}. Again, that's {{callback_number}}. Thank you."
)
INQUIRY = (
    "Hi {{customer_name}}, this is Scalify Agency's sales assistant. We received your inquiry about "
    "{{service_needed}} and wanted to follow up. If you're still looking for help, please call our "
    "team at {{callback_number}}. Again, that's {{callback_number}}. Thank you."
)


def upgrade() -> None:
    with op.batch_alter_table("leads") as batch:
        batch.add_column(
            sa.Column("inquiry_confirmed", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    with op.batch_alter_table("call_attempts") as batch:
        batch.add_column(
            sa.Column("voicemail_left", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(sa.Column("voicemail_text", sa.Text(), nullable=False, server_default=""))
    op.create_table(
        "voicemail_policies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("callback_number_e164", sa.String(length=20), nullable=False, server_default=""),
        sa.Column("cold_template", sa.Text(), nullable=False, server_default=COLD),
        sa.Column("inquiry_template", sa.Text(), nullable=False, server_default=INQUIRY),
        sa.Column("allow_sms_after_voicemail", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("voicemail_policies")
    with op.batch_alter_table("call_attempts") as batch:
        batch.drop_column("voicemail_text")
        batch.drop_column("voicemail_left")
    with op.batch_alter_table("leads") as batch:
        batch.drop_column("inquiry_confirmed")
