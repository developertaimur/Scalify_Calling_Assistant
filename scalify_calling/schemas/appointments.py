from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from scalify_calling.schemas.common import ORMModel


class AvailabilityQuery(BaseModel):
    expert_id: int | None = None
    timezone_name: str = "America/New_York"
    days: int = 5


class SlotOut(BaseModel):
    starts_at: datetime
    ends_at: datetime
    timezone_name: str


class BookAppointmentIn(BaseModel):
    lead_id: int
    expert_id: int | None = None
    call_attempt_id: int | None = None
    timezone_name: str
    starts_at: datetime
    contact_email: str = ""
    duration_minutes: int | None = None


class AppointmentOut(ORMModel):
    id: int
    public_id: str
    lead_id: int
    expert_id: int | None
    status: str
    timezone_name: str
    starts_at: datetime | None
    ends_at: datetime | None
    duration_minutes: int
    calendar_event_id: str
    meeting_url: str
    contact_email: str
    error_detail: str
    created_at: datetime


class CallbackCreate(BaseModel):
    lead_id: int
    call_attempt_id: int | None = None
    preferred_window: str
    timezone_name: str | None = None
    preferred_at: datetime | None = None
    service_requested: str = ""
    main_requirement: str = ""
    conversation_summary: str = ""
    idempotency_key: str | None = None


class CallbackOut(BaseModel):
    id: int
    lead_id: int
    lead_name: str = ""
    lead_phone: str = ""
    call_attempt_id: int | None = None
    retell_call_id: str = ""
    preferred_window: str
    preferred_at: str | None = None
    timezone_name: str | None = None
    service_requested: str = ""
    main_requirement: str = ""
    conversation_summary: str = ""
    status: str
    assignee_user_id: int | None = None
    notes: str = ""
    idempotency_key: str | None = None
    created_at: str = ""
    updated_at: str | None = None
    overdue: bool = False
    upcoming: bool = False
    needs_time: bool = False
    outcome_label: str = "Interested — callback requested"


class CallbackUpdate(BaseModel):
    status: str | None = None
    preferred_window: str | None = None
    timezone_name: str | None = None
    preferred_at: datetime | None = None
    assignee_user_id: int | None = None
    notes: str | None = None
    service_requested: str | None = None
    main_requirement: str | None = None
    conversation_summary: str | None = None
