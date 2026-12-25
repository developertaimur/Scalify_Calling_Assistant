from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from scalify_calling.schemas.common import ORMModel


class ExpertCreate(BaseModel):
    title: str
    display_name: str = ""
    destination_e164: str
    destination_kind: str = "phone"
    notes: str = ""
    service_codes: list[str] = Field(default_factory=list)


class ExpertOut(ORMModel):
    id: int
    title: str
    display_name: str
    destination_e164: str
    destination_kind: str
    active: bool
    notes: str
    created_at: datetime
    service_codes: list[str] = Field(default_factory=list)


class ExpertUpdate(BaseModel):
    title: str | None = None
    display_name: str | None = None
    destination_e164: str | None = None
    destination_kind: str | None = None
    notes: str | None = None
    active: bool | None = None
    service_codes: list[str] | None = None


class HandoffCreate(BaseModel):
    lead_id: int
    call_attempt_id: int | None = None
    customer_name: str
    service_requested: str = ""
    main_need: str = ""
    requirements: str = ""
    timeline: str = ""
    questions: str = ""
    transfer_permission: bool = False
    expert_id: int | None = None
    destination: str = ""
    original_call_id: str = ""


class HandoffOut(ORMModel):
    id: int
    public_id: str
    lead_id: int
    call_attempt_id: int | None
    customer_name: str
    service_requested: str
    main_need: str
    requirements: str
    timeline: str
    questions: str
    transfer_permission: bool
    expert_id: int | None
    destination: str
    original_call_id: str
    reviewed_at: datetime | None = None
    created_at: datetime
