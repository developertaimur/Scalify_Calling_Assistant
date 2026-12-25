"""Telnyx messaging webhooks: delivery receipts and inbound STOP/opt-out."""

from __future__ import annotations

import base64
import json
import logging
import re
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from scalify_calling.config import Settings
from scalify_calling.models import MessageAttempt
from scalify_calling.phones import PhoneError, normalize_phone
from scalify_calling.services.sms_followup_service import cancel_pending_missed_sms, handle_sms_opt_out_reply
from scalify_calling.timeutil import utcnow

logger = logging.getLogger(__name__)

STOP_PATTERN = re.compile(
    r"(?:^|\b)(stop|stopall|unsubscribe|cancel|end|quit)(?:\b|$)",
    re.IGNORECASE,
)

DELIVERED_STATUSES = frozenset({"delivered"})
FAILED_STATUSES = frozenset({"sending_failed", "delivery_failed"})
QUEUED_STATUSES = frozenset({"queued", "sending"})
SENT_STATUSES = frozenset({"sent"})


class TelnyxWebhookRejected(Exception):
    def __init__(self, message: str, *, status_code: int = 401, reason: str = "rejected") -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.reason = reason


def verify_telnyx_signature(
    *,
    raw_body: bytes,
    signature_b64: str | None,
    timestamp: str | None,
    public_key_b64: str,
    max_age_seconds: int = 300,
) -> None:
    """Verify Telnyx Ed25519 webhook signature over `{timestamp}|{payload}`."""
    if not public_key_b64.strip():
        raise TelnyxWebhookRejected("TELNYX_PUBLIC_KEY is not configured.", status_code=503, reason="config")
    if not signature_b64 or not str(signature_b64).strip():
        raise TelnyxWebhookRejected("Missing telnyx-signature-ed25519 header.", reason="signature")
    if not timestamp or not str(timestamp).strip():
        raise TelnyxWebhookRejected("Missing telnyx-timestamp header.", reason="signature")
    try:
        ts = int(str(timestamp).strip())
    except ValueError as exc:
        raise TelnyxWebhookRejected("Invalid telnyx-timestamp.", reason="signature") from exc
    now = int(utcnow().timestamp())
    if abs(now - ts) > max_age_seconds:
        raise TelnyxWebhookRejected("Webhook timestamp outside allowed skew.", reason="signature")

    try:
        public_bytes = base64.b64decode(public_key_b64.strip())
        signature = base64.b64decode(str(signature_b64).strip())
        key = Ed25519PublicKey.from_public_bytes(public_bytes)
        signed = f"{ts}|".encode("utf-8") + raw_body
        key.verify(signature, signed)
    except (InvalidSignature, ValueError, TypeError) as exc:
        raise TelnyxWebhookRejected("Invalid Telnyx webhook signature.", reason="signature") from exc


def accept_telnyx_messaging_webhook(
    *,
    session_factory: sessionmaker[Session],
    settings: Settings,
    raw_body: bytes,
    signature: str | None,
    timestamp: str | None,
) -> int:
    verify_telnyx_signature(
        raw_body=raw_body,
        signature_b64=signature,
        timestamp=timestamp,
        public_key_b64=settings.telnyx_public_key,
    )
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TelnyxWebhookRejected("Invalid JSON body.", status_code=400, reason="body") from exc

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        # Ack empty/unknown shapes so Telnyx does not retry forever.
        return 204

    event_type = str(data.get("event_type") or "")
    payload_obj = data.get("payload") if isinstance(data.get("payload"), dict) else {}

    with session_factory() as session:
        if event_type == "message.received":
            _handle_inbound(session, payload_obj)
        elif event_type in {"message.sent", "message.finalized"}:
            _handle_delivery(session, event_type, payload_obj)
        session.commit()
    return 204


def _handle_inbound(session: Session, payload: dict[str, Any]) -> None:
    text = str(payload.get("text") or "")
    if not STOP_PATTERN.search(text):
        return
    from_number = _extract_e164(payload.get("from"))
    if not from_number:
        logger.info("telnyx_inbound_stop missing_from")
        return
    handle_sms_opt_out_reply(session, from_number, source="telnyx_sms_reply")
    # Cancel any queued missed-call SMS for leads with this phone.
    from scalify_calling.models import Lead

    lead_ids = list(
        session.scalars(select(Lead.id).where(Lead.phone_e164 == from_number))
    )
    for lead_id in lead_ids:
        cancel_pending_missed_sms(
            session,
            lead_id=lead_id,
            reason="Cancelled: SMS STOP/opt-out reply.",
        )
    logger.info("telnyx_inbound_stop processed phone_suffix=%s", from_number[-4:])


def _handle_delivery(session: Session, event_type: str, payload: dict[str, Any]) -> None:
    message_id = str(payload.get("id") or "")
    if not message_id:
        return
    message = session.scalar(
        select(MessageAttempt).where(MessageAttempt.provider_message_id == message_id)
    )
    if message is None:
        logger.info("telnyx_delivery unknown_message_id suffix=%s", message_id[-8:])
        return

    status = _recipient_status(payload)
    now = utcnow()
    if event_type == "message.sent" or status in SENT_STATUSES | QUEUED_STATUSES:
        if message.status not in {"delivered", "failed"}:
            if status in QUEUED_STATUSES:
                message.status = "queued"
            else:
                message.status = "provider_accepted"
            message.error_detail = ""
            message.updated_at = now
        return

    if status in DELIVERED_STATUSES:
        message.status = "delivered"
        message.error_detail = ""
        message.updated_at = now
        return

    if status in FAILED_STATUSES or status == "delivery_unconfirmed":
        message.status = "failed"
        message.error_detail = (f"Telnyx delivery status={status}"[:500])
        message.updated_at = now
        return


def _recipient_status(payload: dict[str, Any]) -> str:
    to_list = payload.get("to")
    if isinstance(to_list, list) and to_list:
        first = to_list[0]
        if isinstance(first, dict):
            return str(first.get("status") or "").lower()
    return str(payload.get("status") or "").lower()


def _extract_e164(value: Any) -> str:
    if isinstance(value, dict):
        raw = value.get("phone_number") or value.get("number") or ""
    else:
        raw = value or ""
    text = str(raw).strip()
    if not text:
        return ""
    try:
        return normalize_phone(text, None).e164
    except PhoneError:
        return ""
