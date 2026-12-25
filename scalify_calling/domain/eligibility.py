"""Contact eligibility and suppression checks separate from lead basics."""

from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from scalify_calling.config import Settings
from scalify_calling.models import Job, Lead, MessageAttempt, Suppression
from scalify_calling.timeutil import utcnow


def is_suppressed(session: Session, phone_e164: str) -> Suppression | None:
    return session.scalar(select(Suppression).where(Suppression.phone_e164 == phone_e164))


def cancel_outreach_for_lead(session: Session, lead_id: int) -> int:
    """Cancel pending/claimed outreach jobs and unsent follow-up messages for a lead."""
    now = utcnow()
    result = session.execute(
        update(Job)
        .where(
            Job.lead_id == lead_id,
            Job.state.in_(("pending", "claimed")),
            Job.job_type.in_(("campaign_dispatch", "follow_up_message")),
        )
        .values(state="cancelled", updated_at=now, last_error="Cancelled: contact suppressed.")
    )
    session.execute(
        update(MessageAttempt)
        .where(
            MessageAttempt.lead_id == lead_id,
            MessageAttempt.status.in_(("scheduled", "pending", "queued", "sending")),
        )
        .values(
            status="cancelled",
            error_detail="Cancelled: contact suppressed.",
            updated_at=now,
        )
    )
    return int(result.rowcount or 0)


def add_suppression(
    session: Session,
    *,
    phone_e164: str,
    reason: str,
    source: str,
    lead_id: int | None = None,
    notes: str = "",
) -> Suppression:
    existing = is_suppressed(session, phone_e164)
    if existing is not None:
        if lead_id is not None:
            cancel_outreach_for_lead(session, lead_id)
        return existing
    row = Suppression(
        phone_e164=phone_e164,
        reason=reason,
        source=source,
        notes=notes,
        lead_id=lead_id,
        created_at=utcnow(),
    )
    session.add(row)
    if lead_id is not None:
        lead = session.get(Lead, lead_id)
        if lead is not None:
            lead.do_not_contact = True
            lead.status = "do_not_contact"
            lead.updated_at = utcnow()
            cancel_outreach_for_lead(session, lead_id)
    else:
        lead = session.scalar(select(Lead).where(Lead.phone_e164 == phone_e164))
        if lead is not None:
            lead.do_not_contact = True
            lead.status = "do_not_contact"
            lead.updated_at = utcnow()
            cancel_outreach_for_lead(session, lead.id)
            if row.lead_id is None:
                row.lead_id = lead.id
    session.flush()
    return row


def lead_call_blockers(session: Session, settings: Settings, lead: Lead) -> list[str]:
    blockers: list[str] = []
    if is_suppressed(session, lead.phone_e164) is not None:
        blockers.append("This phone number is on the suppression list.")
    if lead.do_not_contact or lead.contact_permission == "denied" or lead.status == "do_not_contact":
        blockers.append("This lead is marked do-not-contact or permission was denied.")
    elif lead.contact_permission != "granted":
        blockers.append("Live calls require contact permission to be granted.")
    if lead.example_record:
        blockers.append("Fictional example leads cannot be used for live calls.")
    region = lead.phone_region or ""
    if region and region not in settings.allowed_destination_countries:
        blockers.append(
            "The number's country is not in ALLOWED_DESTINATION_COUNTRIES. "
            "+1 is not treated as USA by itself."
        )
    elif region == "CA":
        blockers.append("Canadian +1 numbers are not USA campaign destinations.")
    return blockers
