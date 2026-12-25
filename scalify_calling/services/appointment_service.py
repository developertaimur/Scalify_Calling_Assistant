from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from scalify_calling.adapters.calendar import get_calendar_adapter
from scalify_calling.config import Settings
from scalify_calling.models import Appointment, CallbackRequest, CallAttempt, Lead
from scalify_calling.timeutil import as_utc, utcnow, validate_timezone

_CALLBACK_STATUSES = frozenset(
    {"requested", "reviewed", "assigned", "completed", "cancelled", "rescheduled"}
)
_ACTIVE_CALLBACK_STATUSES = frozenset({"requested", "reviewed", "assigned", "rescheduled"})


def parse_preferred_local_datetime(value: str, timezone_name: str) -> datetime:
    """Parse a customer-local datetime string into an aware UTC datetime."""
    text = " ".join((value or "").strip().split())
    if not text:
        raise ValueError("preferred_datetime_local is required.")
    tz = validate_timezone(timezone_name)
    if tz is None:
        raise ValueError("A confirmed IANA timezone is required.")
    local_tz = ZoneInfo(tz)
    candidates = [
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
    ]
    parsed: datetime | None = None
    for fmt in candidates:
        try:
            parsed = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue
    if parsed is None:
        # Allow trailing Z / offset by letting fromisoformat try.
        try:
            iso = text.replace("Z", "+00:00")
            parsed = datetime.fromisoformat(iso)
        except ValueError as exc:
            raise ValueError(
                "preferred_datetime_local must look like YYYY-MM-DD HH:MM in the customer timezone."
            ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=local_tz)
    return as_utc(parsed)  # type: ignore[return-value]


def _idempotency_key(
    *,
    retell_call_id: str,
    preferred_at: datetime | None,
    preferred_window: str,
    explicit: str | None,
) -> str:
    if explicit and str(explicit).strip():
        return str(explicit).strip()[:120]
    stamp = preferred_at.isoformat() if preferred_at is not None else preferred_window.strip().lower()
    raw = f"{retell_call_id}|{stamp}"
    return "cb-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]


def create_callback(
    session: Session,
    *,
    lead_id: int,
    preferred_window: str,
    timezone_name: str | None,
    call_attempt_id: int | None,
    preferred_at: datetime | None = None,
    retell_call_id: str = "",
    service_requested: str = "",
    main_requirement: str = "",
    conversation_summary: str = "",
    idempotency_key: str | None = None,
    notes: str = "",
) -> CallbackRequest:
    lead = session.get(Lead, lead_id)
    if lead is None:
        raise ValueError("Lead not found.")
    if lead.do_not_contact or lead.status == "do_not_contact":
        raise ValueError("Lead is do-not-contact; callback was not saved.")
    tz = validate_timezone(timezone_name) if timezone_name else None
    window = (preferred_window or "").strip()[:500]
    if not window and preferred_at is None:
        raise ValueError("preferred_window or preferred_at is required.")
    key = _idempotency_key(
        retell_call_id=retell_call_id or "",
        preferred_at=preferred_at,
        preferred_window=window,
        explicit=idempotency_key,
    )
    existing = session.scalar(select(CallbackRequest).where(CallbackRequest.idempotency_key == key))
    if existing is not None:
        return existing

    row = CallbackRequest(
        lead_id=lead_id,
        call_attempt_id=call_attempt_id,
        retell_call_id=(retell_call_id or "")[:80],
        preferred_window=window or (preferred_at.isoformat() if preferred_at else ""),
        preferred_at=preferred_at,
        timezone_name=tz,
        service_requested=(service_requested or "")[:120],
        main_requirement=(main_requirement or "")[:500],
        conversation_summary=(conversation_summary or "")[:8000],
        status="requested",
        notes=(notes or "")[:2000],
        idempotency_key=key,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(row)
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError:
        existing = session.scalar(select(CallbackRequest).where(CallbackRequest.idempotency_key == key))
        if existing is not None:
            return existing
        raise
    session.commit()
    return row


def save_callback_from_tool(
    session: Session,
    *,
    attempt: CallAttempt,
    args: dict,
) -> tuple[CallbackRequest, bool]:
    """Save a callback from the Retell tool. Returns (row, created_new)."""
    lead = session.get(Lead, attempt.lead_id)
    if lead is None:
        raise ValueError("Lead not found for this call.")
    if lead.do_not_contact or lead.status == "do_not_contact":
        raise ValueError("This contact is on do-not-contact. Do not schedule a callback.")

    tz_raw = str(args.get("timezone_name") or attempt.callback_timezone or lead.timezone_name or "").strip()
    tz = validate_timezone(tz_raw) if tz_raw else None
    if tz is None:
        raise ValueError("Confirm an IANA timezone with the customer (for example America/New_York).")

    local_raw = str(
        args.get("preferred_datetime_local")
        or args.get("preferred_at_local")
        or args.get("preferred_at")
        or ""
    ).strip()
    preferred_at = parse_preferred_local_datetime(local_raw, tz) if local_raw else None
    window = str(args.get("preferred_window") or "").strip()
    if not window and preferred_at is not None:
        window = preferred_at.astimezone(ZoneInfo(tz)).strftime("%Y-%m-%d %H:%M %Z")
    if not window:
        raise ValueError("Confirm the preferred day and time with the customer before saving.")

    key = _idempotency_key(
        retell_call_id=attempt.retell_call_id or "",
        preferred_at=preferred_at,
        preferred_window=window,
        explicit=str(args.get("idempotency_key") or "") or None,
    )
    existing = session.scalar(select(CallbackRequest).where(CallbackRequest.idempotency_key == key))
    if existing is not None:
        return existing, False

    service = str(
        args.get("service_requested") or attempt.service_requested or lead.service_needed or ""
    ).strip()
    main_need = str(args.get("main_requirement") or args.get("main_need") or "").strip()
    summary = str(args.get("conversation_summary") or args.get("summary") or "").strip()

    row = CallbackRequest(
        lead_id=lead.id,
        call_attempt_id=attempt.id,
        retell_call_id=(attempt.retell_call_id or "")[:80],
        preferred_window=window[:500],
        preferred_at=preferred_at,
        timezone_name=tz,
        service_requested=service[:120],
        main_requirement=main_need[:500],
        conversation_summary=summary[:8000],
        status="requested",
        notes="",
        idempotency_key=key,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(row)
    created = True
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError:
        existing = session.scalar(select(CallbackRequest).where(CallbackRequest.idempotency_key == key))
        if existing is None:
            raise
        return existing, False

    # Mark attempt / lead immediately so dashboard shows outcome without waiting for analysis.
    attempt.interest_outcome = "callback_requested"
    attempt.business_outcome = "callback_requested"
    attempt.intent = "callback_requested"
    attempt.callback_preference = window[:500]
    attempt.callback_timezone = tz
    attempt.updated_at = utcnow()
    if not lead.do_not_contact and not lead.example_record:
        lead.status = "callback_requested"
        lead.updated_at = utcnow()
    session.commit()
    session.refresh(row)
    return row, created


def list_callbacks(session: Session, *, status: str | None = None) -> list[CallbackRequest]:
    stmt = select(CallbackRequest).order_by(
        CallbackRequest.preferred_at.asc().nulls_last(),
        CallbackRequest.created_at.desc(),
    )
    if status:
        stmt = stmt.where(CallbackRequest.status == status)
    return list(session.scalars(stmt.limit(200)))


def update_callback(session: Session, row: CallbackRequest, data: dict) -> CallbackRequest:
    if "status" in data and data["status"] is not None:
        status = str(data["status"])
        if status not in _CALLBACK_STATUSES:
            raise ValueError(f"Unsupported callback status: {status}")
        row.status = status
    if "preferred_window" in data and data["preferred_window"] is not None:
        row.preferred_window = str(data["preferred_window"])[:500]
    if "timezone_name" in data:
        row.timezone_name = validate_timezone(data["timezone_name"]) if data["timezone_name"] else None
    if "preferred_at" in data and data["preferred_at"] is not None:
        row.preferred_at = as_utc(data["preferred_at"])
    if "assignee_user_id" in data:
        row.assignee_user_id = data["assignee_user_id"]
    if "notes" in data and data["notes"] is not None:
        row.notes = str(data["notes"])
    if "service_requested" in data and data["service_requested"] is not None:
        row.service_requested = str(data["service_requested"])[:120]
    if "main_requirement" in data and data["main_requirement"] is not None:
        row.main_requirement = str(data["main_requirement"])[:500]
    if "conversation_summary" in data and data["conversation_summary"] is not None:
        row.conversation_summary = str(data["conversation_summary"])[:8000]
    row.updated_at = utcnow()
    session.commit()
    return row


def cancel_callbacks_for_lead(
    session: Session,
    *,
    lead_id: int,
    reason: str,
) -> int:
    now = utcnow()
    result = session.execute(
        update(CallbackRequest)
        .where(
            CallbackRequest.lead_id == lead_id,
            CallbackRequest.status.in_(tuple(_ACTIVE_CALLBACK_STATUSES)),
        )
        .values(
            status="cancelled",
            notes=reason[:2000],
            updated_at=now,
        )
    )
    return int(result.rowcount or 0)


def callback_for_attempt(session: Session, attempt_id: int) -> CallbackRequest | None:
    return session.scalar(
        select(CallbackRequest)
        .where(CallbackRequest.call_attempt_id == attempt_id)
        .order_by(CallbackRequest.id.desc())
    )


_FOLLOWUP_PHRASES = (
    "follow up",
    "follow-up",
    "callback",
    "call back",
    "call you back",
    "specialist can follow",
    "team will call",
    "we'll call",
    "we will call",
    "someone will call",
)


def call_implies_promised_followup(attempt: CallAttempt) -> bool:
    """True when the call text indicates a specialist follow-up was promised or agreed."""
    if (attempt.interest_outcome or "") == "callback_requested":
        return True
    if (attempt.callback_preference or "").strip():
        return True
    text = f"{attempt.summary or ''}\n{attempt.transcript or ''}".lower()
    return any(phrase in text for phrase in _FOLLOWUP_PHRASES)


def ensure_board_callback_for_attempt(
    session: Session,
    attempt: CallAttempt,
    *,
    source: str = "post_call",
) -> CallbackRequest | None:
    """Create a board callback when a follow-up was promised but request_callback never ran.

    Does not invent an exact appointment time. Window text makes the gap obvious for operators.
    """
    existing = callback_for_attempt(session, attempt.id)
    if existing is not None:
        return existing
    if not call_implies_promised_followup(attempt):
        return None
    lead = session.get(Lead, attempt.lead_id)
    if lead is None or lead.do_not_contact or lead.status == "do_not_contact":
        return None

    preference = (attempt.callback_preference or "").strip()
    if preference:
        window = preference[:500]
        notes = f"Captured from {source}. Confirm exact time with the customer if needed."
    else:
        window = "Follow-up promised — exact day/time not confirmed on the call"
        notes = (
            f"Captured from {source} because the agent promised a follow-up without "
            "calling request_callback. Collect and confirm a day, time, and timezone."
        )

    tz = attempt.callback_timezone or lead.timezone_name or None
    service = (attempt.service_requested or lead.service_needed or "").strip()
    # Prefer service mentioned in summary/transcript when lead CRM service differs.
    blob = f"{attempt.summary or ''}\n{attempt.transcript or ''}".lower()
    if "graphic design" in blob or "poster" in blob:
        service = "graphic_design"
    elif "website" in blob:
        service = "website_development"
    elif "google ads" in blob:
        service = "google_ads"
    elif "meta ads" in blob:
        service = "meta_ads"

    main_need = ""
    if "poster" in blob:
        main_need = "Posters / graphic design"

    row = create_callback(
        session,
        lead_id=lead.id,
        preferred_window=window,
        timezone_name=tz,
        call_attempt_id=attempt.id,
        preferred_at=None,
        retell_call_id=attempt.retell_call_id or "",
        service_requested=service,
        main_requirement=main_need,
        conversation_summary=(attempt.summary or "")[:8000],
        idempotency_key=f"cb-followup-{attempt.id}",
        notes=notes,
    )
    attempt.interest_outcome = "callback_requested"
    attempt.business_outcome = "callback_requested"
    attempt.intent = "callback_requested"
    if not (attempt.callback_preference or "").strip():
        attempt.callback_preference = window[:500]
    if tz and not (attempt.callback_timezone or "").strip():
        try:
            attempt.callback_timezone = validate_timezone(tz)
        except ValueError:
            pass
    if not lead.do_not_contact and not lead.example_record:
        lead.status = "callback_requested"
        lead.updated_at = utcnow()
    attempt.updated_at = utcnow()
    session.commit()
    return row


def serialize_callback(session: Session, row: CallbackRequest) -> dict:
    lead = session.get(Lead, row.lead_id)
    now = utcnow()
    overdue = bool(
        row.preferred_at is not None
        and row.status in _ACTIVE_CALLBACK_STATUSES
        and as_utc(row.preferred_at) < now
    )
    upcoming = bool(
        row.preferred_at is not None
        and row.status in _ACTIVE_CALLBACK_STATUSES
        and as_utc(row.preferred_at) >= now
    )
    needs_time = bool(row.preferred_at is None and row.status in _ACTIVE_CALLBACK_STATUSES)
    return {
        "id": row.id,
        "lead_id": row.lead_id,
        "lead_name": lead.name if lead else "",
        "lead_phone": lead.phone_e164 if lead else "",
        "call_attempt_id": row.call_attempt_id,
        "retell_call_id": row.retell_call_id,
        "preferred_window": row.preferred_window,
        "preferred_at": row.preferred_at.isoformat() if row.preferred_at else None,
        "timezone_name": row.timezone_name,
        "service_requested": row.service_requested,
        "main_requirement": row.main_requirement,
        "conversation_summary": row.conversation_summary,
        "status": row.status,
        "needs_time": needs_time,
        "assignee_user_id": row.assignee_user_id,
        "notes": row.notes,
        "idempotency_key": row.idempotency_key,
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "overdue": overdue,
        "upcoming": upcoming,
        "outcome_label": "Interested — callback requested"
        if row.status in _ACTIVE_CALLBACK_STATUSES or row.status == "completed"
        else f"Callback {row.status}",
    }


def list_availability(settings: Settings, *, timezone_name: str, days: int) -> list[dict]:
    validate_timezone(timezone_name)
    adapter = get_calendar_adapter(settings.calendar_provider)
    slots = adapter.availability(
        timezone_name=timezone_name,
        days=days,
        duration_minutes=settings.meeting_duration_minutes,
    )
    return [
        {
            "starts_at": slot.starts_at,
            "ends_at": slot.ends_at,
            "timezone_name": slot.timezone_name,
        }
        for slot in slots
    ]


def book_appointment(session: Session, settings: Settings, data: dict) -> Appointment:
    lead = session.get(Lead, data["lead_id"])
    if lead is None:
        raise ValueError("Lead not found.")
    timezone_name = validate_timezone(data["timezone_name"])
    if timezone_name is None:
        raise ValueError("A confirmed IANA timezone is required.")
    starts = as_utc(data["starts_at"])
    if starts is None:
        raise ValueError("starts_at is required.")
    duration = int(data.get("duration_minutes") or settings.meeting_duration_minutes)
    appointment = Appointment(
        public_id="ap" + uuid.uuid4().hex,
        lead_id=lead.id,
        expert_id=data.get("expert_id"),
        call_attempt_id=data.get("call_attempt_id"),
        status="calendar_pending",
        timezone_name=timezone_name,
        starts_at=starts,
        ends_at=starts + timedelta(minutes=duration),
        duration_minutes=duration,
        contact_email=str(data.get("contact_email") or ""),
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(appointment)
    session.commit()

    adapter = get_calendar_adapter(settings.calendar_provider)
    result = adapter.book(
        starts_at=starts,
        duration_minutes=duration,
        timezone_name=timezone_name,
        title=f"Scalify meeting with {lead.name}",
        attendee_email=appointment.contact_email,
    )
    appointment.calendar_event_id = result.event_id
    appointment.meeting_url = result.meeting_url
    appointment.error_detail = result.error
    if result.status == "booked":
        appointment.status = "booked"
    elif result.status == "stub_recorded":
        # Local placeholder only — not a confirmed provider booking.
        appointment.status = "stub_recorded"
    else:
        appointment.status = "failed"
    appointment.updated_at = utcnow()
    session.commit()
    return appointment
