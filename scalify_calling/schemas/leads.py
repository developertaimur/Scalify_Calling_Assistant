from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field

from scalify_calling.schemas.common import ORMModel


class LeadCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    phone: str
    parse_country: str | None = None
    company: str = ""
    service_needed: str = ""
    notes: str = ""
    country: str | None = None
    timezone_name: str | None = None
    contact_permission: str = "unknown"
    permission_source: str = ""
    permission_date: date | None = None
    inquiry_confirmed: bool = False
    do_not_contact: bool = False
    status: str = "new"
    example_record: bool = False
    source: str = "manual"
    stable_external_id: str | None = None
    email: str = ""
    website: str = ""


class LeadUpdate(BaseModel):
    name: str | None = None
    phone: str | None = None
    parse_country: str | None = None
    company: str | None = None
    service_needed: str | None = None
    notes: str | None = None
    country: str | None = None
    timezone_name: str | None = None
    contact_permission: str | None = None
    permission_source: str | None = None
    permission_date: date | None = None
    inquiry_confirmed: bool | None = None
    do_not_contact: bool | None = None
    status: str | None = None
    source: str | None = None
    stable_external_id: str | None = None
    email: str | None = None
    website: str | None = None


class LeadOut(ORMModel):
    id: int
    name: str
    phone_e164: str
    phone_region: str | None
    company: str
    service_needed: str
    notes: str
    country: str | None
    timezone_name: str | None
    contact_permission: str
    permission_source: str
    permission_date: date | None
    inquiry_confirmed: bool
    do_not_contact: bool
    status: str
    example_record: bool
    source: str
    stable_external_id: str | None
    email: str
    website: str
    created_at: datetime
    updated_at: datetime
    # Populated by detail/search enrichment (not an ORM column).
    call_blockers: list[str] = []
    live_status: str = "Idle"
    live_call_id: int | None = None


class SuppressionCreate(BaseModel):
    phone: str
    parse_country: str | None = None
    reason: str = "opt_out"
    source: str = "manual"
    notes: str = ""


class SuppressionOut(ORMModel):
    id: int
    phone_e164: str
    reason: str
    source: str
    notes: str
    lead_id: int | None
    created_at: datetime
