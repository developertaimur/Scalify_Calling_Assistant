"""Persist Retell webhook events, then update the matching call attempt."""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from scalify_calling.call_service import merge_provider_snapshot
from scalify_calling.models import CallAttempt, ProviderEvent, WebhookDelivery
from scalify_calling.timeutil import utcnow

logger = logging.getLogger(__name__)

LIFECYCLE_EVENTS = {"call_started", "call_ended", "call_analyzed"}
MAX_WEBHOOK_BYTES = 2_000_000


class WebhookRejected(Exception):
    def __init__(self, status_code: int, message: str, *, reason: str = "") -> None:
        self.status_code = status_code
        self.message = message
        self.reason = reason
        super().__init__(message)


def accept_webhook(
    *,
    session_factory: sessionmaker[Session],
    gateway: Any,
    raw_body: bytes,
    signature: str | None,
    settings: Any = None,
) -> int:
    if len(raw_body) > MAX_WEBHOOK_BYTES:
        raise WebhookRejected(413, "Payload too large.", reason="payload_too_large")
    try:
        # Keep original UTF-8 text for SDK verify; never json.dumps after parse.
        raw_text = raw_body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise WebhookRejected(400, "Payload must be UTF-8 JSON.", reason="invalid_encoding") from exc
    classify = getattr(gateway, "classify_webhook_signature", None)
    if callable(classify):
        reason = str(classify(raw_text, signature))
        verified = reason == "verified"
    else:
        verified = bool(gateway.verify_webhook(raw_text, signature))
        reason = "verified" if verified else "invalid_signature"
    if not verified:
        logger.warning(
            "retell_webhook rejected reason=%s body_bytes=%s has_signature=%s",
            reason,
            len(raw_body),
            bool(signature and str(signature).strip()),
        )
        raise WebhookRejected(401, "Unauthorized", reason=reason)
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise WebhookRejected(400, "Payload must be JSON.", reason="invalid_json") from exc
    if not isinstance(payload, dict):
        raise WebhookRejected(400, "Payload must be a JSON object.", reason="invalid_json")
    event = str(payload.get("event") or "")
    call = payload.get("call") if isinstance(payload.get("call"), dict) else {}
    call_id = str(call.get("call_id") or "")
    dedupe_key = _dedupe_key(event, call_id, raw_text)
    with session_factory() as session:
        try:
            existing = session.scalar(
                select(WebhookDelivery).where(WebhookDelivery.dedupe_key == dedupe_key)
            )
            if existing is not None:
                session.rollback()
                logger.info(
                    "retell_webhook duplicate ignored event=%s has_call_id=%s",
                    event or "unknown",
                    bool(call_id),
                )
                return 204
            attempt = _match_attempt(session, call_id, call.get("metadata"))
            delivery = WebhookDelivery(
                dedupe_key=dedupe_key,
                event_type=event or "unknown",
                retell_call_id=call_id,
                call_attempt_id=attempt.id if attempt else None,
                payload_json=raw_text,
                received_at=utcnow(),
            )
            session.add(delivery)
            session.add(
                ProviderEvent(
                    provider="retell",
                    event_type=event or "unknown",
                    retell_call_id=call_id,
                    call_attempt_id=attempt.id if attempt else None,
                    payload_json=raw_text,
                    received_at=utcnow(),
                )
            )
            session.flush()
            if attempt is not None and event in LIFECYCLE_EVENTS:
                merge_provider_snapshot(session, attempt, call, event=event)
                if settings is not None:
                    from scalify_calling.services.sms_followup_service import (
                        cancel_on_connected_call,
                        maybe_schedule_missed_call_sms,
                    )

                    if event == "call_started":
                        cancel_on_connected_call(session, attempt)
                    elif event == "call_ended":
                        reason = (attempt.disconnection_reason or "").strip()
                        if reason == "voicemail_reached":
                            from scalify_calling.services.voicemail_service import (
                                get_or_create_policy as get_vm_policy,
                                record_voicemail_reached,
                            )

                            record_voicemail_reached(
                                session,
                                attempt,
                                spoken_text=attempt.voicemail_text or "",
                            )
                            vm_policy = get_vm_policy(session)
                            # Dual follow-up: after voicemail, schedule one delayed SMS when enabled.
                            if vm_policy.allow_sms_after_voicemail:
                                maybe_schedule_missed_call_sms(
                                    session, settings, attempt, after_voicemail=True
                                )
                            else:
                                from scalify_calling.services.sms_followup_service import (
                                    cancel_pending_missed_sms,
                                )

                                cancel_pending_missed_sms(
                                    session,
                                    lead_id=attempt.lead_id,
                                    reason="Cancelled: voicemail already left.",
                                )
                        else:
                            maybe_schedule_missed_call_sms(session, settings, attempt)
                        cancel_on_connected_call(session, attempt)
            if attempt is not None and event in {
                "transfer_started",
                "transfer_bridged",
                "transfer_cancelled",
                "transfer_ended",
            }:
                _apply_transfer_event(attempt, event, call)
            session.commit()
        except IntegrityError:
            session.rollback()
            logger.info(
                "retell_webhook duplicate race ignored event=%s has_call_id=%s",
                event or "unknown",
                bool(call_id),
            )
            return 204
    logger.info(
        "retell_webhook verified event=%s has_call_id=%s matched_attempt=%s body_bytes=%s",
        event or "unknown",
        bool(call_id),
        attempt is not None,
        len(raw_body),
    )
    return 204


def _dedupe_key(event: str, call_id: str, raw_text: str) -> str:
    if event in LIFECYCLE_EVENTS and call_id:
        return f"{event}:{call_id}"
    digest = str(abs(hash(raw_text)))
    return f"{event or 'unknown'}:{call_id}:{digest}"[:200]


def _apply_transfer_event(attempt: CallAttempt, event: str, call: dict[str, Any]) -> None:
    mapping = {
        "transfer_started": "started",
        "transfer_bridged": "bridged",
        "transfer_cancelled": "cancelled",
        "transfer_ended": "ended",
    }
    attempt.transfer_status = mapping.get(event, attempt.transfer_status)
    destination = call.get("transfer_destination")
    if isinstance(destination, dict):
        number = destination.get("number")
        if isinstance(number, str) and number.strip():
            attempt.transfer_destination = number.strip()[:80]
    elif isinstance(destination, str) and destination.strip():
        attempt.transfer_destination = destination.strip()[:80]
    if event == "transfer_cancelled":
        attempt.transfer_failure_reason = (
            attempt.transfer_failure_reason
            or "Retell reported transfer_cancelled. Offer request_callback; do not claim success."
        )[:500]
    if event == "transfer_bridged":
        attempt.transfer_failure_reason = ""
    attempt.updated_at = utcnow()


def _match_attempt(session: Session, call_id: str, metadata: Any) -> CallAttempt | None:
    if call_id:
        found = session.scalar(select(CallAttempt).where(CallAttempt.retell_call_id == call_id))
        if found is not None:
            return found
    if isinstance(metadata, dict):
        public_id = str(metadata.get("call_attempt_id") or "")
        if public_id:
            return session.scalar(select(CallAttempt).where(CallAttempt.public_id == public_id))
    return None
