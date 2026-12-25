"""Enrich call attempts with voicemail + missed-call SMS + callback follow-up status."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from scalify_calling.models import CallAttempt, MessageAttempt
from scalify_calling.schemas.calls import CallAttemptOut
from scalify_calling.services.appointment_service import callback_for_attempt, serialize_callback
from scalify_calling.services.sms_followup_service import PURPOSE


def enrich_call_attempt(session: Session, attempt: CallAttempt) -> dict:
    payload = CallAttemptOut.model_validate(attempt).model_dump()
    payload["voicemail_detected"] = bool(getattr(attempt, "voicemail_detected", False))
    payload["voicemail_left"] = bool(getattr(attempt, "voicemail_left", False))
    payload["voicemail_text"] = getattr(attempt, "voicemail_text", "") or ""
    recording = getattr(attempt, "recording_url", "") or ""
    payload["recording_url"] = recording if attempt.mode == "live" and recording else ""
    payload["recording_available"] = bool(payload["recording_url"])
    payload["prompt_version_label"] = getattr(attempt, "prompt_version_label", None) or "unknown"
    lead = attempt.lead
    payload["lead_name"] = lead.name if lead else ""
    payload["lead_phone"] = lead.phone_e164 if lead else (attempt.to_number or "")
    if attempt.interest_outcome == "callback_requested":
        payload["outcome_label"] = "Interested — callback requested"
    else:
        payload["outcome_label"] = attempt.interest_outcome or attempt.business_outcome or ""
    msg = session.scalar(
        select(MessageAttempt)
        .where(
            MessageAttempt.call_attempt_id == attempt.id,
            MessageAttempt.purpose == PURPOSE,
        )
        .order_by(MessageAttempt.id.desc())
    )
    if msg is None:
        payload["follow_up_sms_status"] = None
        payload["follow_up_sms_scheduled_for"] = None
        payload["follow_up_sms_id"] = None
    else:
        payload["follow_up_sms_status"] = msg.status
        payload["follow_up_sms_scheduled_for"] = msg.scheduled_for
        payload["follow_up_sms_id"] = msg.id
    cb = callback_for_attempt(session, attempt.id)
    if cb is None:
        payload["callback"] = None
        payload["summary_processing"] = bool(
            (attempt.analysis_state or "") == "pending" and not (attempt.summary or "").strip()
        )
    else:
        payload["callback"] = serialize_callback(session, cb)
        payload["summary_processing"] = bool(
            not (cb.conversation_summary or "").strip()
            and (attempt.analysis_state or "") == "pending"
            and not (attempt.summary or "").strip()
        )
    return payload
