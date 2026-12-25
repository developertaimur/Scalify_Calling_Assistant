"""Operator-facing agent/specialist display names (Amy / Jim)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from scalify_calling.models import OperatorSettings
from scalify_calling.timeutil import utcnow

DEFAULTS = {
    "agent_display_name": "Amy",
    "specialist_name": "Jim",
    "specialist_named_person": True,
    "shared_sales_queue": False,
}


def get_or_create_settings(session: Session) -> OperatorSettings:
    row = session.get(OperatorSettings, 1)
    if row is None:
        row = OperatorSettings(id=1, updated_at=utcnow(), **DEFAULTS)
        session.add(row)
        session.commit()
        session.refresh(row)
    return row


def settings_public_dict(row: OperatorSettings) -> dict:
    return {
        "agent_display_name": row.agent_display_name or "Amy",
        "specialist_name": row.specialist_name or "Jim",
        "specialist_named_person": bool(row.specialist_named_person),
        "shared_sales_queue": bool(row.shared_sales_queue),
        "speak_specialist_name": bool(row.specialist_named_person) and not bool(row.shared_sales_queue),
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def update_settings(session: Session, data: dict) -> OperatorSettings:
    row = get_or_create_settings(session)
    if "agent_display_name" in data and data["agent_display_name"] is not None:
        name = str(data["agent_display_name"]).strip() or "Amy"
        row.agent_display_name = name[:80]
    if "specialist_name" in data and data["specialist_name"] is not None:
        name = str(data["specialist_name"]).strip() or "Jim"
        row.specialist_name = name[:80]
    if "specialist_named_person" in data and data["specialist_named_person"] is not None:
        row.specialist_named_person = bool(data["specialist_named_person"])
    if "shared_sales_queue" in data and data["shared_sales_queue"] is not None:
        row.shared_sales_queue = bool(data["shared_sales_queue"])
    row.updated_at = utcnow()
    session.commit()
    session.refresh(row)
    return row


def specialist_spoken_name(row: OperatorSettings) -> str:
    """Name Amy may promise on-call. Shared queues must not promise a specific person."""
    if row.shared_sales_queue or not row.specialist_named_person:
        return "our specialist"
    return (row.specialist_name or "Jim").strip() or "our specialist"
