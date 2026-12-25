"""Dashboard counts. Simulated activity is never added to live totals."""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from scalify_calling.models import CallAttempt, Lead  # Lead used in search_calls join


def dashboard_metrics(session: Session) -> dict[str, object]:
    def count_attempts(mode: str) -> int:
        return int(
            session.scalar(
                select(func.count()).select_from(CallAttempt).where(CallAttempt.mode == mode)
            )
            or 0
        )

    def count_interest(mode: str, outcome: str) -> int:
        return int(
            session.scalar(
                select(func.count(func.distinct(CallAttempt.lead_id))).where(
                    CallAttempt.mode == mode,
                    CallAttempt.interest_outcome == outcome,
                )
            )
            or 0
        )

    recent = (
        session.scalars(
            select(CallAttempt)
            .options(joinedload(CallAttempt.lead))
            .order_by(CallAttempt.created_at.desc(), CallAttempt.id.desc())
            .limit(8)
        )
        .unique()
        .all()
    )
    return {
        "lead_count": int(session.scalar(select(func.count()).select_from(Lead)) or 0),
        "example_lead_count": int(
            session.scalar(select(func.count()).select_from(Lead).where(Lead.example_record.is_(True))) or 0
        ),
        "simulated_attempts": count_attempts("simulation"),
        "live_attempts": count_attempts("live"),
        "simulated_interested": count_interest("simulation", "interested"),
        "live_interested": count_interest("live", "interested"),
        "simulated_callbacks": count_interest("simulation", "callback_requested"),
        "live_callbacks": count_interest("live", "callback_requested"),
        "recent": recent,
    }


def search_leads(session: Session, filters: dict[str, str]) -> list[Lead]:
    statement = select(Lead).order_by(Lead.updated_at.desc(), Lead.id.desc())
    query = filters.get("q", "").strip()
    if query:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        statement = statement.where(
            or_(
                Lead.name.ilike(pattern, escape="\\"),
                Lead.company.ilike(pattern, escape="\\"),
                Lead.phone_e164.ilike(pattern, escape="\\"),
            )
        )
    if filters.get("status"):
        statement = statement.where(Lead.status == filters["status"])
    if filters.get("service"):
        statement = statement.where(Lead.service_needed == filters["service"])
    if filters.get("permission"):
        statement = statement.where(Lead.contact_permission == filters["permission"])
    if filters.get("dnc") == "yes":
        statement = statement.where(Lead.do_not_contact.is_(True))
    elif filters.get("dnc") == "no":
        statement = statement.where(Lead.do_not_contact.is_(False))
    if filters.get("country"):
        statement = statement.where(Lead.country == filters["country"].upper())
    if filters.get("example") == "yes":
        statement = statement.where(Lead.example_record.is_(True))
    elif filters.get("example") == "no":
        statement = statement.where(Lead.example_record.is_(False))
    if filters.get("source"):
        statement = statement.where(Lead.source == filters["source"])
    return list(session.scalars(statement.limit(500)))


def search_calls(session: Session, filters: dict[str, str] | None = None, mode: str = "") -> list[CallAttempt]:
    filters = filters or {}
    mode = mode or filters.get("mode", "")
    statement = (
        select(CallAttempt)
        .options(joinedload(CallAttempt.lead))
        .order_by(CallAttempt.created_at.desc(), CallAttempt.id.desc())
    )
    if mode in {"simulation", "live"}:
        statement = statement.where(CallAttempt.mode == mode)
    if filters.get("technical_status"):
        statement = statement.where(CallAttempt.technical_status == filters["technical_status"])
    if filters.get("q"):
        pattern = f"%{filters['q'].strip()}%"
        statement = statement.join(Lead).where(
            or_(Lead.name.ilike(pattern), Lead.phone_e164.ilike(pattern), CallAttempt.to_number.ilike(pattern))
        )
    return list(session.scalars(statement.limit(500)).unique())
