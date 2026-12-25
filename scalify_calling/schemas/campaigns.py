from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from scalify_calling.schemas.common import ORMModel


class CampaignCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    service_filter: str = ""
    timezone_name: str = "America/New_York"
    calling_hours_start: int = 9
    calling_hours_end: int = 17
    daily_limit: int = 50
    concurrency_limit: int = 1
    attempt_limit: int = 1
    lead_ids: list[int] = Field(default_factory=list)


class CampaignUpdate(BaseModel):
    name: str | None = None
    service_filter: str | None = None
    timezone_name: str | None = None
    calling_hours_start: int | None = None
    calling_hours_end: int | None = None
    daily_limit: int | None = None
    concurrency_limit: int | None = None
    attempt_limit: int | None = None
    add_lead_ids: list[int] = Field(default_factory=list)


class CampaignOut(ORMModel):
    id: int
    name: str
    status: str
    service_filter: str
    timezone_name: str
    calling_hours_start: int
    calling_hours_end: int
    daily_limit: int
    concurrency_limit: int
    attempt_limit: int
    created_at: datetime
    updated_at: datetime


class CampaignActionOut(BaseModel):
    ok: bool
    status: str
    message: str
