"""knowledge_pitch_call_review

Revision ID: a7b9c1d3e5f7
Revises: f6a8b0c2d4e6
Create Date: 2026-11-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a7b9c1d3e5f7"
down_revision = "f6a8b0c2d4e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "knowledge_pitch_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("content_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("generated_prompt", sa.Text(), nullable=False, server_default=""),
        sa.Column("begin_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("kind", sa.String(length=32), nullable=False, server_default="snapshot"),
        sa.Column("remote_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("retell_llm_id", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("retell_agent_version", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("note", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("published_by", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "knowledge_pitch_workspaces",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("draft_content_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("draft_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("draft_updated_by", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("publish_status", sa.String(length=32), nullable=False, server_default="draft"),
        sa.Column("publish_error", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("published_version_id", sa.Integer(), sa.ForeignKey("knowledge_pitch_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("remote_prompt_fingerprint", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("remote_begin_fingerprint", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("remote_llm_modified_at", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("retell_llm_id", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("retell_agent_version", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("conflict_detected", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("conflict_detail", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "call_review_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("call_attempt_id", sa.Integer(), sa.ForeignKey("call_attempts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("review_status", sa.String(length=32), nullable=False, server_default="unreviewed"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("updated_by", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("call_attempt_id", name="uq_call_review_attempt"),
    )
    op.create_index("ix_call_review_records_call_attempt_id", "call_review_records", ["call_attempt_id"])
    op.create_table(
        "call_improvement_jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("call_attempt_id", sa.Integer(), sa.ForeignKey("call_attempts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("idempotency_key", sa.String(length=120), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False, server_default="none"),
        sa.Column("error_safe", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("idempotency_key", name="uq_call_improvement_idempotency"),
    )
    op.create_index("ix_call_improvement_jobs_call_attempt_id", "call_improvement_jobs", ["call_attempt_id"])
    op.create_index("ix_call_improvement_jobs_status", "call_improvement_jobs", ["status"])
    op.create_table(
        "call_improvement_suggestions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("call_improvement_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("call_attempt_id", sa.Integer(), sa.ForeignKey("call_attempts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("category", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("evidence_quote", sa.Text(), nullable=False, server_default=""),
        sa.Column("evidence_timestamp", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("timing_available", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("improvement", sa.Text(), nullable=False, server_default=""),
        sa.Column("suggested_replacement", sa.Text(), nullable=False, server_default=""),
        sa.Column("edited_replacement", sa.Text(), nullable=False, server_default=""),
        sa.Column("explanation", sa.Text(), nullable=False, server_default=""),
        sa.Column("knowledge_section", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("conflict_flag", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("conflict_detail", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("reviewed_by", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("applied_by", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_call_improvement_suggestions_job_id", "call_improvement_suggestions", ["job_id"])
    op.create_index("ix_call_improvement_suggestions_call_attempt_id", "call_improvement_suggestions", ["call_attempt_id"])
    op.create_index("ix_call_improvement_suggestions_status", "call_improvement_suggestions", ["status"])

    with op.batch_alter_table("call_attempts") as batch:
        batch.add_column(sa.Column("recording_url", sa.String(length=500), nullable=False, server_default=""))
        batch.add_column(sa.Column("prompt_version_label", sa.String(length=64), nullable=False, server_default="unknown"))
        batch.add_column(sa.Column("knowledge_pitch_version_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("retell_agent_version", sa.String(length=64), nullable=False, server_default=""))
        batch.add_column(sa.Column("transcript_object_json", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("call_attempts") as batch:
        batch.drop_column("transcript_object_json")
        batch.drop_column("retell_agent_version")
        batch.drop_column("knowledge_pitch_version_id")
        batch.drop_column("prompt_version_label")
        batch.drop_column("recording_url")
    op.drop_index("ix_call_improvement_suggestions_status", table_name="call_improvement_suggestions")
    op.drop_index("ix_call_improvement_suggestions_call_attempt_id", table_name="call_improvement_suggestions")
    op.drop_index("ix_call_improvement_suggestions_job_id", table_name="call_improvement_suggestions")
    op.drop_table("call_improvement_suggestions")
    op.drop_index("ix_call_improvement_jobs_status", table_name="call_improvement_jobs")
    op.drop_index("ix_call_improvement_jobs_call_attempt_id", table_name="call_improvement_jobs")
    op.drop_table("call_improvement_jobs")
    op.drop_index("ix_call_review_records_call_attempt_id", table_name="call_review_records")
    op.drop_table("call_review_records")
    op.drop_table("knowledge_pitch_workspaces")
    op.drop_table("knowledge_pitch_versions")
