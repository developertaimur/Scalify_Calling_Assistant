from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from scalify_calling.domain.eligibility import add_suppression, is_suppressed
from scalify_calling.models import Suppression
from scalify_calling.phones import normalize_phone


def create_suppression_from_phone(
    session: Session,
    *,
    phone: str,
    parse_country: str | None,
    reason: str,
    source: str,
    notes: str = "",
    lead_id: int | None = None,
) -> Suppression:
    parsed = normalize_phone(phone, parse_country)
    return add_suppression(
        session,
        phone_e164=parsed.e164,
        reason=reason,
        source=source,
        lead_id=lead_id,
        notes=notes,
    )


def list_suppressions(session: Session) -> list[Suppression]:
    return list(session.scalars(select(Suppression).order_by(Suppression.created_at.desc()).limit(500)))


def phone_is_blocked(session: Session, phone_e164: str) -> bool:
    return is_suppressed(session, phone_e164) is not None
