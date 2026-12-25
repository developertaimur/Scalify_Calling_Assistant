from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from scalify_calling.schemas.common import ORMModel


class SimulateCallIn(BaseModel):
    scenario: str
    client_token: str = Field(min_length=16, max_length=64)


class LiveCallIn(BaseModel):
    client_token: str = Field(min_length=16, max_length=64)
    confirm_paid: bool = False
    # Optional GLM Custom LLM test agent — never used by campaigns; production Amy stays default.
    use_glm_test: bool = False


class CallAttemptOut(ORMModel):
    id: int
    public_id: str
    lead_id: int
    campaign_id: int | None = None
    mode: str
    technical_status: str
    provider_status: str | None
    business_outcome: str
    intent: str
    retell_call_id: str | None
    from_number: str
    to_number: str
    service_requested: str
    started_at: datetime | None
    ended_at: datetime | None
    duration_ms: int | None
    disconnection_reason: str | None
    voicemail_detected: bool = False
    voicemail_left: bool = False
    voicemail_text: str = ""
    transcript: str | None
    summary: str | None
    recording_url: str = ""
    prompt_version_label: str = "unknown"
    knowledge_pitch_version_id: int | None = None
    retell_agent_version: str = ""
    interest_outcome: str
    callback_preference: str | None
    callback_timezone: str | None
    transfer_status: str
    transfer_destination: str
    transfer_failure_reason: str = ""
    transfer_whisper_summary: str = ""
    provisional_summary: str = ""
    error_category: str | None
    error_detail: str | None
    analysis_state: str
    live_status: str = ""
    created_at: datetime
    updated_at: datetime
    # Populated by API enrichment (not ORM columns).
    follow_up_sms_status: str | None = None
    follow_up_sms_scheduled_for: datetime | None = None
    follow_up_sms_id: int | None = None
    lead_name: str = ""
    lead_phone: str = ""
    outcome_label: str = ""
    summary_processing: bool = False
    callback: dict | None = None
    recording_available: bool = False


class ActionResultOut(BaseModel):
    ok: bool
    attempt_id: int | None = None
    error_code: str | None = None
    error_message: str | None = None
    duplicate: bool = False


class TransferOutcomeIn(BaseModel):
    outcome: str
    destination: str = ""
    detail: str = ""
