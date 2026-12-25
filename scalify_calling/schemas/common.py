from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class MessageOut(BaseModel):
    message: str


class HealthOut(BaseModel):
    status: str
    dry_run: bool
    mode: str
    alembic_version: str | None = None
