"""Persistence models. Timestamps are stored in UTC."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from scalify_calling.timeutil import utcnow


class Base(DeclarativeBase):
    pass


class Lead(Base):
    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    phone_e164: Mapped[str] = mapped_column(String(20), nullable=False, unique=True, index=True)
    phone_input: Mapped[str] = mapped_column(String(64), nullable=False)
    phone_region: Mapped[str | None] = mapped_column(String(2), nullable=True)
    company: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    service_needed: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    timezone_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    contact_permission: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    permission_source: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    permission_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    inquiry_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    do_not_contact: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="new")
    example_record: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="manual")
    stable_external_id: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    email: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    website: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    sheets_row_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    calls: Mapped[list[CallAttempt]] = relationship(back_populates="lead")


class Suppression(Base):
    __tablename__ = "suppressions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    phone_e164: Mapped[str] = mapped_column(String(20), nullable=False, unique=True, index=True)
    reason: Mapped[str] = mapped_column(String(64), nullable=False, default="opt_out")
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="manual")
    notes: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class CallAttempt(Base):
    __tablename__ = "call_attempts"
    __table_args__ = (UniqueConstraint("client_token", name="uq_call_client_token"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    client_token: Mapped[str] = mapped_column(String(80), nullable=False)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="RESTRICT"), nullable=False, index=True)
    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("campaigns.id", ondelete="SET NULL"), nullable=True)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    technical_status: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    business_outcome: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    intent: Mapped[str] = mapped_column(String(64), nullable=False, default="pending")
    retell_call_id: Mapped[str | None] = mapped_column(String(80), nullable=True, unique=True)
    from_number: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    to_number: Mapped[str] = mapped_column(String(20), nullable=False)
    retell_agent_id: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    service_requested: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    variables_json: Mapped[str] = mapped_column(Text, nullable=False, default="")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    disconnection_reason: Mapped[str | None] = mapped_column(String(80), nullable=True)
    voicemail_detected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    voicemail_left: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    voicemail_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    transcript_object_json: Mapped[str] = mapped_column(Text, nullable=False, default="")
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    recording_url: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    prompt_version_label: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    knowledge_pitch_version_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retell_agent_version: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    interest_outcome: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    callback_preference: Mapped[str | None] = mapped_column(String(500), nullable=True)
    callback_timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    transfer_status: Mapped[str] = mapped_column(String(32), nullable=False, default="not_requested")
    transfer_destination: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    transfer_failure_reason: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    transfer_whisper_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    provisional_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    provisional_summary_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    scenario: Mapped[str | None] = mapped_column(String(32), nullable=True)
    analysis_state: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    lead: Mapped[Lead] = relationship(back_populates="calls")


class LiveCallLock(Base):
    __tablename__ = "live_call_lock"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    call_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("call_attempts.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
    )


class WebhookDelivery(Base):
    __tablename__ = "webhook_deliveries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dedupe_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    retell_call_id: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    call_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("call_attempts.id", ondelete="SET NULL"),
        nullable=True,
    )
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ProviderEvent(Base):
    __tablename__ = "provider_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="retell")
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    retell_call_id: Mapped[str] = mapped_column(String(80), nullable=False, default="", index=True)
    call_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("call_attempts.id", ondelete="SET NULL"),
        nullable=True,
    )
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ToolInvocation(Base):
    __tablename__ = "tool_invocations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tool_name: Mapped[str] = mapped_column(String(80), nullable=False)
    retell_call_id: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    call_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("call_attempts.id", ondelete="SET NULL"),
        nullable=True,
    )
    request_json: Mapped[str] = mapped_column(Text, nullable=False, default="")
    response_json: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ok")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ImportBatch(Base):
    __tablename__ = "import_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    original_name: Mapped[str] = mapped_column(String(120), nullable=False, default="upload.csv")
    mapping_json: Mapped[str] = mapped_column(Text, nullable=False, default="")
    default_region: Mapped[str] = mapped_column(String(2), nullable=False, default="")
    force_example: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="uploaded")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Expert(Base):
    __tablename__ = "experts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(80), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    destination_e164: Mapped[str] = mapped_column(String(40), nullable=False)
    destination_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="phone")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ServiceRoute(Base):
    __tablename__ = "service_routes"
    __table_args__ = (UniqueConstraint("service_code", name="uq_service_route_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    service_code: Mapped[str] = mapped_column(String(80), nullable=False)
    expert_id: Mapped[int] = mapped_column(ForeignKey("experts.id", ondelete="RESTRICT"), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class HandoffSummary(Base):
    __tablename__ = "handoff_summaries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="RESTRICT"), nullable=False)
    call_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("call_attempts.id", ondelete="SET NULL"),
        nullable=True,
    )
    customer_name: Mapped[str] = mapped_column(String(200), nullable=False)
    service_requested: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    main_need: Mapped[str] = mapped_column(Text, nullable=False, default="")
    requirements: Mapped[str] = mapped_column(Text, nullable=False, default="")
    timeline: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    questions: Mapped[str] = mapped_column(Text, nullable=False, default="")
    transfer_permission: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    expert_id: Mapped[int | None] = mapped_column(ForeignKey("experts.id", ondelete="SET NULL"), nullable=True)
    destination: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    original_call_id: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class CallbackRequest(Base):
    __tablename__ = "callback_requests"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_callback_idempotency_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="RESTRICT"), nullable=False)
    call_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("call_attempts.id", ondelete="SET NULL"),
        nullable=True,
    )
    retell_call_id: Mapped[str] = mapped_column(String(80), nullable=False, default="", index=True)
    preferred_window: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    preferred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    timezone_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    service_requested: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    main_requirement: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    conversation_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="requested")
    assignee_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("user_accounts.id", ondelete="SET NULL"),
        nullable=True,
    )
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Appointment(Base):
    __tablename__ = "appointments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="RESTRICT"), nullable=False)
    expert_id: Mapped[int | None] = mapped_column(ForeignKey("experts.id", ondelete="SET NULL"), nullable=True)
    call_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("call_attempts.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="requested")
    timezone_name: Mapped[str] = mapped_column(String(64), nullable=False)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    calendar_event_id: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    meeting_url: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    contact_email: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    error_detail: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Campaign(Base):
    __tablename__ = "campaigns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    service_filter: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    timezone_name: Mapped[str] = mapped_column(String(64), nullable=False, default="America/New_York")
    calling_hours_start: Mapped[int] = mapped_column(Integer, nullable=False, default=9)
    calling_hours_end: Mapped[int] = mapped_column(Integer, nullable=False, default=17)
    daily_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    concurrency_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    attempt_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class CampaignLead(Base):
    __tablename__ = "campaign_leads"
    __table_args__ = (UniqueConstraint("campaign_id", "lead_id", name="uq_campaign_lead"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_job_idempotency"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_type: Mapped[str] = mapped_column(String(64), nullable=False)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"), nullable=True)
    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("campaigns.id", ondelete="SET NULL"), nullable=True)
    call_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("call_attempts.id", ondelete="SET NULL"),
        nullable=True,
    )
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lease_owner: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_error: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class MessageAttempt(Base):
    __tablename__ = "message_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="RESTRICT"), nullable=False)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True)
    call_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("call_attempts.id", ondelete="SET NULL"),
        nullable=True,
    )
    channel: Mapped[str] = mapped_column(String(32), nullable=False, default="sms")
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="stub")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="scheduled")
    purpose: Mapped[str] = mapped_column(String(64), nullable=False, default="missed_call_follow_up")
    to_number: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    provider_message_id: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    error_detail: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class UserAccount(Base):
    __tablename__ = "user_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="operator")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    working_hours_start: Mapped[int] = mapped_column(Integer, nullable=False, default=9)
    working_hours_end: Mapped[int] = mapped_column(Integer, nullable=False, default=17)
    timezone_name: Mapped[str] = mapped_column(String(64), nullable=False, default="America/New_York")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ApiSession(Base):
    __tablename__ = "api_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_accounts.id", ondelete="CASCADE"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    worker_id: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    detail: Mapped[str] = mapped_column(String(200), nullable=False, default="")


class SmsFollowUpPolicy(Base):
    __tablename__ = "sms_follow_up_policies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    delay_minutes_after_no_answer: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    max_follow_ups: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    sending_hours_start: Mapped[int] = mapped_column(Integer, nullable=False, default=9)
    sending_hours_end: Mapped[int] = mapped_column(Integer, nullable=False, default=17)
    timezone_name: Mapped[str] = mapped_column(String(64), nullable=False, default="America/New_York")
    template_body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class VoicemailPolicy(Base):
    __tablename__ = "voicemail_policies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    callback_number_e164: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    cold_template: Mapped[str] = mapped_column(Text, nullable=False, default="")
    inquiry_template: Mapped[str] = mapped_column(Text, nullable=False, default="")
    allow_sms_after_voicemail: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class KnowledgePitchWorkspace(Base):
    """Singleton workspace (id=1) for Knowledge & Pitch draft/publish state."""

    __tablename__ = "knowledge_pitch_workspaces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    draft_content_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    draft_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    draft_updated_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    publish_status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    publish_error: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    published_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("knowledge_pitch_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    remote_prompt_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    remote_begin_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    remote_llm_modified_at: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    retell_llm_id: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    retell_agent_version: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    conflict_detected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    conflict_detail: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class KnowledgePitchVersion(Base):
    __tablename__ = "knowledge_pitch_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    content_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    generated_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    begin_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="snapshot")
    remote_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    retell_llm_id: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    retell_agent_version: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    note: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    published_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CallReviewRecord(Base):
    __tablename__ = "call_review_records"
    __table_args__ = (UniqueConstraint("call_attempt_id", name="uq_call_review_attempt"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    call_attempt_id: Mapped[int] = mapped_column(
        ForeignKey("call_attempts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    review_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unreviewed")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class CallImprovementJob(Base):
    __tablename__ = "call_improvement_jobs"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_call_improvement_idempotency"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    call_attempt_id: Mapped[int] = mapped_column(
        ForeignKey("call_attempts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="none")
    error_safe: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CallImprovementSuggestion(Base):
    __tablename__ = "call_improvement_suggestions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("call_improvement_jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    call_attempt_id: Mapped[int] = mapped_column(
        ForeignKey("call_attempts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    category: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    evidence_quote: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence_timestamp: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    timing_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    improvement: Mapped[str] = mapped_column(Text, nullable=False, default="")
    suggested_replacement: Mapped[str] = mapped_column(Text, nullable=False, default="")
    edited_replacement: Mapped[str] = mapped_column(Text, nullable=False, default="")
    explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    knowledge_section: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    conflict_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    conflict_detail: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    reviewed_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    applied_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

class OperatorSettings(Base):
    """Singleton operator identity settings (id=1)."""

    __tablename__ = "operator_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    agent_display_name: Mapped[str] = mapped_column(String(80), nullable=False, default="Amy")
    specialist_name: Mapped[str] = mapped_column(String(80), nullable=False, default="Jim")
    specialist_named_person: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    shared_sales_queue: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
