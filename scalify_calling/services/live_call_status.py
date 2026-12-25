"""Map CallAttempt technical/transfer state to operator-facing live status labels."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from scalify_calling.constants import ACTIVE_LIVE_STATUSES
from scalify_calling.models import CallAttempt, ToolInvocation
from scalify_calling.timeutil import as_utc, utcnow

# Operator-facing statuses for the Leads UI.
LIVE_STATUS_QUEUED = "Queued"
LIVE_STATUS_DIALING = "Dialing"
LIVE_STATUS_CONNECTED = "Connected"
LIVE_STATUS_TRANSFERRING = "Transferring"
LIVE_STATUS_ENDED = "Ended"
LIVE_STATUS_FAILED = "Failed"
LIVE_STATUS_IDLE = "Idle"


def map_live_status(attempt: CallAttempt | None) -> str:
    if attempt is None:
        return LIVE_STATUS_IDLE
    tech = (attempt.technical_status or "").lower()
    transfer = (attempt.transfer_status or "").lower()

    if transfer in {"requested", "started"} and tech in ACTIVE_LIVE_STATUSES:
        return LIVE_STATUS_TRANSFERRING
    if tech in {"dispatching"}:
        return LIVE_STATUS_QUEUED
    if tech in {"registered"}:
        return LIVE_STATUS_DIALING
    if tech in {"ongoing"}:
        return LIVE_STATUS_CONNECTED
    if tech in {"uncertain", "needs_review"} and attempt.retell_call_id:
        return LIVE_STATUS_DIALING
    if tech in {"uncertain", "needs_review", "closed_unconfirmed"} or (
        attempt.error_category and tech not in {"ended", "not_connected", "simulated"}
    ):
        if tech in {"ended", "not_connected", "simulated"}:
            return LIVE_STATUS_ENDED
        if not attempt.retell_call_id and tech in {"uncertain", "closed_unconfirmed", "needs_review"}:
            return LIVE_STATUS_FAILED
    if tech in {"failed"} or (attempt.error_category and tech not in ACTIVE_LIVE_STATUSES | {"ended", "not_connected", "simulated"}):
        if tech in {"ended", "not_connected"}:
            return LIVE_STATUS_ENDED
    if transfer == "failed" and tech in ACTIVE_LIVE_STATUSES:
        return LIVE_STATUS_CONNECTED  # still on the line; transfer failed
    if tech in {"ended", "not_connected", "simulated"}:
        return LIVE_STATUS_ENDED
    if tech in ACTIVE_LIVE_STATUSES:
        return LIVE_STATUS_CONNECTED
    if attempt.error_category or tech in {"closed_unconfirmed"}:
        return LIVE_STATUS_FAILED
    return LIVE_STATUS_ENDED if attempt.ended_at else LIVE_STATUS_IDLE


def elapsed_seconds(attempt: CallAttempt | None) -> int | None:
    if attempt is None:
        return None
    start = as_utc(attempt.started_at) or as_utc(attempt.dispatched_at)
    if start is None:
        return None
    end = as_utc(attempt.ended_at) or utcnow()
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    return max(0, int((end - start).total_seconds()))


def latest_attempt_for_lead(session: Session, lead_id: int) -> CallAttempt | None:
    return session.scalar(
        select(CallAttempt)
        .where(CallAttempt.lead_id == lead_id)
        .order_by(CallAttempt.id.desc())
        .limit(1)
    )


def active_attempt_for_lead(session: Session, lead_id: int) -> CallAttempt | None:
    return session.scalar(
        select(CallAttempt)
        .where(
            CallAttempt.lead_id == lead_id,
            CallAttempt.mode == "live",
            CallAttempt.technical_status.in_(tuple(ACTIVE_LIVE_STATUSES)),
        )
        .order_by(CallAttempt.id.desc())
        .limit(1)
    )


def tool_invocations_for_attempt(session: Session, attempt_id: int) -> list[dict[str, Any]]:
    rows = list(
        session.scalars(
            select(ToolInvocation)
            .where(ToolInvocation.call_attempt_id == attempt_id)
            .order_by(ToolInvocation.id.asc())
        )
    )
    return [
        {
            "id": r.id,
            "tool_name": r.tool_name,
            "status": r.status,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "response_json": (r.response_json or "")[:2000],
        }
        for r in rows
    ]


def lead_live_snapshot(session: Session, lead_id: int) -> dict[str, Any]:
    """Payload for Leads detail: current/latest call status, transcript, summaries."""
    from scalify_calling.models import Lead
    from scalify_calling.services.operator_settings_service import get_or_create_settings, settings_public_dict
    from scalify_calling.services.transcript_redaction import parse_speaker_turns

    lead = session.get(Lead, lead_id)
    if lead is None:
        raise ValueError("Lead not found")

    active = active_attempt_for_lead(session, lead_id)
    attempt = active or latest_attempt_for_lead(session, lead_id)
    status = map_live_status(attempt)
    ops = settings_public_dict(get_or_create_settings(session))

    final_summary = (attempt.summary or "").strip() if attempt else ""
    provisional = (attempt.provisional_summary or "").strip() if attempt else ""
    analysis_done = bool(attempt and attempt.analysis_state in {"received", "simulated"} and final_summary)

    transcript = ""
    turns: list[dict[str, Any]] = []
    live_transcript_available = False
    if attempt:
        transcript = (attempt.transcript or "").strip()
        turns = parse_speaker_turns(attempt.transcript, attempt.transcript_object_json)
        live_transcript_available = bool(transcript or turns) and status in {
            LIVE_STATUS_CONNECTED,
            LIVE_STATUS_TRANSFERRING,
            LIVE_STATUS_DIALING,
            LIVE_STATUS_QUEUED,
            LIVE_STATUS_ENDED,
        }

    transfer_progress = None
    if attempt:
        tools = tool_invocations_for_attempt(session, attempt.id)
        handoff_saved = any(
            t.get("tool_name") == "save_handoff" and t.get("status") == "ok" for t in tools
        )
        transfer_connected = attempt.transfer_status == "bridged"
        transfer_progress = {
            "status": attempt.transfer_status,
            "destination_masked": _mask(attempt.transfer_destination),
            "failure_reason": attempt.transfer_failure_reason or "",
            "whisper_summary": attempt.transfer_whisper_summary or "",
            # Distinct signals — never treat handoff alone as connected.
            "handoff_saved": handoff_saved,
            "transfer_connected": transfer_connected,
            "successful": transfer_connected,
            "tools": tools,
        }

    return {
        "lead": {
            "id": lead.id,
            "name": lead.name,
            "phone_e164": lead.phone_e164,
            "service_needed": lead.service_needed,
            "company": lead.company,
            "timezone_name": lead.timezone_name,
        },
        "live_status": status,
        "elapsed_seconds": elapsed_seconds(attempt),
        "call": None
        if attempt is None
        else {
            "id": attempt.id,
            "public_id": attempt.public_id,
            "mode": attempt.mode,
            "technical_status": attempt.technical_status,
            "provider_status": attempt.provider_status,
            "retell_call_id": attempt.retell_call_id,
            "retell_agent_version": attempt.retell_agent_version,
            "interest_outcome": attempt.interest_outcome,
            "callback_preference": attempt.callback_preference,
            "callback_timezone": attempt.callback_timezone,
            "transfer_status": attempt.transfer_status,
            "analysis_state": attempt.analysis_state,
            "dispatched_at": attempt.dispatched_at.isoformat() if attempt.dispatched_at else None,
            "started_at": attempt.started_at.isoformat() if attempt.started_at else None,
            "ended_at": attempt.ended_at.isoformat() if attempt.ended_at else None,
            "duration_ms": attempt.duration_ms,
            "error_category": attempt.error_category,
            "error_detail": attempt.error_detail,
        },
        "transcript": transcript,
        "transcript_turns": turns,
        "live_transcript_available": live_transcript_available,
        "live_transcript_note": (
            None
            if live_transcript_available
            else (
                "Live transcript is not available for this call yet. "
                "When Retell streams mid-call text, it appears here. "
                "Otherwise the final transcript and summary appear after post-call analysis."
            )
        ),
        "provisional_summary": provisional if provisional and not analysis_done else "",
        "provisional_label": "Live — provisional." if provisional and not analysis_done else None,
        "final_summary": final_summary if analysis_done else "",
        "transfer": transfer_progress,
        "operator": ops,
        "event_seq": (
            0
            if attempt is None
            else attempt.id * 1000
            + (attempt.updated_at.timestamp() if attempt.updated_at else 0)
        ),
    }


def _mask(number: str) -> str:
    raw = (number or "").strip()
    if len(raw) < 4:
        return raw
    return raw[:2] + "•" * max(0, len(raw) - 6) + raw[-4:]
