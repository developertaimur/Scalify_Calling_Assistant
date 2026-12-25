"""Active live-call monitor payload for the dashboard."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from scalify_calling.call_service import ACTIVE_LIVE_STATUSES, refresh_attempt
from scalify_calling.config import Settings
from scalify_calling.constants import SERVICE_LABELS
from scalify_calling.models import CallAttempt, CallbackRequest, KnowledgePitchVersion, Lead, LiveCallLock
from scalify_calling.services.appointment_service import callback_for_attempt, serialize_callback
from scalify_calling.services.knowledge_pitch_service import get_or_create_workspace
from scalify_calling.services.prompt_composer import compose_prompt, content_from_json
from scalify_calling.services.transcript_redaction import parse_speaker_turns

_ACTIVE_CALLBACK_STATUSES = frozenset({"requested", "reviewed", "assigned", "rescheduled"})

_HOT_PHRASES = (
    "yes",
    "sure",
    "interested",
    "connect me",
    "transfer me",
    "talk to",
    "speak to",
    "i need",
    "we need",
    "sounds good",
    "let's do",
    "go ahead",
)
_WARM_PHRASES = (
    "tell me more",
    "what do you",
    "how does",
    "maybe",
    "possibly",
    "looking for",
    "graphic design",
    "website",
    "google ads",
    "meta ads",
    "poster",
)
_BUSY_PHRASES = (
    "busy",
    "call back",
    "callback",
    "later",
    "not a good time",
    "another time",
)
_COLD_PHRASES = (
    "not interested",
    "no thanks",
    "don't call",
    "do not call",
    "remove me",
    "stop calling",
)


def _phase(status: str) -> str:
    if status == "ongoing":
        return "connected"
    if status in {"registered", "dispatching"}:
        return "dialing"
    if status in {"uncertain", "needs_review"}:
        return "reconciling"
    return status or "unknown"


def _active_attempt(session: Session) -> CallAttempt | None:
    lock = session.get(LiveCallLock, 1)
    if lock and lock.call_attempt_id:
        attempt = session.get(CallAttempt, lock.call_attempt_id)
        if attempt is not None and attempt.technical_status in ACTIVE_LIVE_STATUSES:
            return attempt
    return session.scalar(
        select(CallAttempt)
        .where(
            CallAttempt.mode == "live",
            CallAttempt.technical_status.in_(tuple(ACTIVE_LIVE_STATUSES)),
        )
        .order_by(CallAttempt.id.desc())
    )


def _user_lines(transcript: str | None, turns: list[dict[str, Any]]) -> str:
    if turns:
        parts = [
            str(t.get("text") or "")
            for t in turns
            if str(t.get("speaker") or "").lower() in {"user", "customer", "human"}
        ]
        if parts:
            return " ".join(parts).lower()
    text = (transcript or "").lower()
    # Prefer lines after "User:" when present.
    user_bits: list[str] = []
    for line in text.splitlines():
        if line.strip().startswith("user:"):
            user_bits.append(line.split(":", 1)[-1].strip())
    return " ".join(user_bits) if user_bits else text


def _live_interest_signal(
    attempt: CallAttempt,
    *,
    turns: list[dict[str, Any]],
    phase: str,
) -> dict[str, Any]:
    """Operator-facing warmth for the live panel (heuristic until analysis lands)."""
    outcome = (attempt.interest_outcome or "").strip().lower()
    if outcome == "callback_requested":
        return {
            "code": "callback",
            "label": "Callback requested",
            "tone": "ok",
            "hint": "Customer wants a follow-up — confirm day/time is on the Callbacks board.",
        }
    if outcome == "interested":
        return {
            "code": "interested",
            "label": "Interested",
            "tone": "ok",
            "hint": "Customer is interested — transfer or save a callback for sales.",
        }
    if outcome == "not_interested":
        return {
            "code": "cold",
            "label": "Not interested",
            "tone": "neutral",
            "hint": "Do not push. End politely unless they ask a new question.",
        }

    user_text = _user_lines(attempt.transcript, turns)
    if any(p in user_text for p in _COLD_PHRASES):
        return {
            "code": "cold",
            "label": "Cooling off",
            "tone": "neutral",
            "hint": "Customer may be declining — respect opt-out language immediately.",
        }
    if any(p in user_text for p in _BUSY_PHRASES):
        return {
            "code": "busy",
            "label": "Busy / call back",
            "tone": "warn",
            "hint": "Collect day, time, and timezone, then save request_callback.",
        }
    if any(p in user_text for p in _HOT_PHRASES):
        return {
            "code": "interested",
            "label": "Interested (warm+)",
            "tone": "ok",
            "hint": "Strong interest signals — prepare transfer or specialist callback.",
        }
    if any(p in user_text for p in _WARM_PHRASES) or (phase == "connected" and user_text.strip()):
        return {
            "code": "warm",
            "label": "Warm",
            "tone": "info",
            "hint": "Customer is engaging — keep clarifying need, then transfer or callback.",
        }
    if phase == "connected":
        return {
            "code": "connected",
            "label": "Call connected",
            "tone": "ok",
            "hint": "Live conversation in progress. Follow the script.",
        }
    if phase == "dialing":
        return {
            "code": "dialing",
            "label": "Dialing",
            "tone": "warn",
            "hint": "Ringing the prospect. Script is ready when they answer.",
        }
    return {
        "code": "unknown",
        "label": "In progress",
        "tone": "neutral",
        "hint": "Waiting for clearer interest signals from the live transcript.",
    }


def operator_script(session: Session) -> dict[str, Any]:
    """Script operators can follow while a live call is connected.

    Uses the verified published Knowledge & Pitch version when available; otherwise the draft.
    """
    ws = get_or_create_workspace(session)
    source = "draft"
    content = content_from_json(ws.draft_content_json)
    version_label = "draft"
    if ws.published_version_id:
        published = session.get(KnowledgePitchVersion, ws.published_version_id)
        if published and published.remote_verified:
            content = content_from_json(published.content_json)
            source = "published"
            version_label = f"v{published.version_number}"
    from scalify_calling.services.prompt_composer import compose_prompt_for_session

    composed = compose_prompt_for_session(session, content)
    convo = content.get("conversation") or {}
    return {
        "source": source,
        "version_label": version_label,
        "begin_message": composed.get("begin_message") or "",
        "opening_greeting": str(convo.get("opening_greeting") or ""),
        "main_pitch": str(convo.get("main_pitch") or ""),
        "service_questions": convo.get("service_questions") or {},
        "objection_responses": str(convo.get("objection_responses") or ""),
        "interested_guidance": str(convo.get("interested_guidance") or ""),
        "busy_guidance": str(convo.get("busy_guidance") or ""),
        "callback_guidance": str(convo.get("callback_guidance") or ""),
        "transfer_guidance": str(convo.get("transfer_guidance") or ""),
    }


def _sales_queue(session: Session, *, exclude_attempt_id: int | None = None) -> list[dict[str, Any]]:
    """Recent live customers sales should call back (callbacks + warm/interested ends)."""
    rows: list[dict[str, Any]] = []
    seen_leads: set[int] = set()

    callbacks = session.scalars(
        select(CallbackRequest)
        .where(CallbackRequest.status.in_(tuple(_ACTIVE_CALLBACK_STATUSES)))
        .order_by(CallbackRequest.created_at.desc())
        .limit(8)
    ).all()
    for cb in callbacks:
        if cb.lead_id in seen_leads:
            continue
        seen_leads.add(cb.lead_id)
        payload = serialize_callback(session, cb)
        rows.append(
            {
                "kind": "callback",
                "lead_id": payload["lead_id"],
                "lead_name": payload["lead_name"],
                "lead_phone": payload["lead_phone"],
                "service_requested": payload["service_requested"],
                "preferred_window": payload["preferred_window"],
                "preferred_at": payload["preferred_at"],
                "timezone_name": payload["timezone_name"],
                "needs_time": payload.get("needs_time", False),
                "call_attempt_id": payload["call_attempt_id"],
                "status": payload["status"],
                "signal_label": "Callback requested",
                "summary": payload.get("conversation_summary") or "",
            }
        )

    warm_outcomes = ("interested", "callback_requested")
    recent = session.scalars(
        select(CallAttempt)
        .where(
            CallAttempt.mode == "live",
            CallAttempt.interest_outcome.in_(warm_outcomes),
        )
        .order_by(CallAttempt.id.desc())
        .limit(12)
    ).all()
    for attempt in recent:
        if exclude_attempt_id and attempt.id == exclude_attempt_id:
            continue
        if attempt.lead_id in seen_leads:
            continue
        lead = session.get(Lead, attempt.lead_id) if attempt.lead_id else None
        if lead is None or lead.do_not_contact:
            continue
        seen_leads.add(lead.id)
        service = attempt.service_requested or lead.service_needed or ""
        rows.append(
            {
                "kind": "warm_call",
                "lead_id": lead.id,
                "lead_name": lead.name,
                "lead_phone": lead.phone_e164,
                "service_requested": service,
                "preferred_window": attempt.callback_preference or "",
                "preferred_at": None,
                "timezone_name": attempt.callback_timezone or lead.timezone_name,
                "needs_time": not bool((attempt.callback_preference or "").strip()),
                "call_attempt_id": attempt.id,
                "status": attempt.interest_outcome,
                "signal_label": "Interested" if attempt.interest_outcome == "interested" else "Callback requested",
                "summary": (attempt.summary or "")[:500],
            }
        )
        if len(rows) >= 8:
            break
    return rows[:8]


def live_call_monitor(session: Session, settings: Settings) -> dict[str, Any]:
    script = operator_script(session)
    attempt = _active_attempt(session)
    sales_queue = _sales_queue(session, exclude_attempt_id=attempt.id if attempt else None)

    if attempt is None:
        return {
            "active": False,
            "phase": "idle",
            "phase_label": "No live call",
            "connection_label": "Idle",
            "signal": {
                "code": "idle",
                "label": "No live call",
                "tone": "neutral",
                "hint": "When a live call connects, interest/warm signals and the script appear here.",
            },
            "call": None,
            "script": script,
            "script_visible": False,
            "sales_queue": sales_queue,
            "note": "Live calling appears here when a Retell outbound call is active. Sales callback queue stays visible below.",
        }

    lead = session.get(Lead, attempt.lead_id) if attempt.lead_id else None
    service = attempt.service_requested or (lead.service_needed if lead else "")
    turns = parse_speaker_turns(attempt.transcript, attempt.transcript_object_json)
    phase = _phase(attempt.technical_status)
    connected = phase == "connected"
    signal = _live_interest_signal(attempt, turns=turns, phase=phase)
    cb = callback_for_attempt(session, attempt.id)
    cb_payload = serialize_callback(session, cb) if cb is not None else None

    connection_label = {
        "connected": "Call connected",
        "dialing": "Dialing…",
        "reconciling": "Reconciling…",
    }.get(phase, "Live call active")

    return {
        "active": True,
        "phase": phase,
        "phase_label": connection_label,
        "connection_label": connection_label,
        "signal": signal,
        "call": {
            "id": attempt.id,
            "public_id": attempt.public_id,
            "retell_call_id": attempt.retell_call_id,
            "technical_status": attempt.technical_status,
            "provider_status": attempt.provider_status,
            "interest_outcome": attempt.interest_outcome,
            "from_number": attempt.from_number,
            "to_number": attempt.to_number,
            "lead_id": attempt.lead_id,
            "lead_name": lead.name if lead else "",
            "lead_company": lead.company if lead else "",
            "lead_email": lead.email if lead else "",
            "lead_timezone": lead.timezone_name if lead else None,
            "lead_notes": (lead.notes if lead else "")[:500],
            "service": service,
            "service_label": SERVICE_LABELS.get(service, service or "—"),
            "prompt_version_label": attempt.prompt_version_label or "unknown",
            "started_at": attempt.started_at.isoformat() if attempt.started_at else None,
            "dispatched_at": attempt.dispatched_at.isoformat() if attempt.dispatched_at else None,
            "duration_ms": attempt.duration_ms,
            "transfer_status": attempt.transfer_status,
            "callback_preference": attempt.callback_preference,
            "callback_timezone": attempt.callback_timezone,
            "callback": cb_payload,
            "transcript": attempt.transcript or "",
            "transcript_turns": turns,
            "summary": attempt.summary or "",
        },
        "script": script,
        "script_visible": True,
        "sales_queue": sales_queue,
        "note": (
            f"{connection_label}. Signal: {signal['label']}. {signal['hint']} Script is below for the live conversation."
            if connected
            else f"{connection_label}. {signal['hint']} Script is ready for when the call connects."
        ),
    }


def refresh_and_monitor(
    session_factory: sessionmaker[Session],
    settings: Settings,
    gateway: Any,
    session: Session,
) -> dict[str, Any]:
    """Refresh the active live attempt from Retell, then return monitor payload."""
    attempt = _active_attempt(session)
    if attempt is not None and attempt.retell_call_id:
        attempt_id = attempt.id
        session.commit()
        refresh_attempt(
            session_factory=session_factory,
            settings=settings,
            gateway=gateway,
            attempt_id=attempt_id,
        )
        session.expire_all()
    return live_call_monitor(session, settings)
