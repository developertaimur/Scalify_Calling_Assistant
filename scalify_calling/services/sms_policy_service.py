"""SMS follow-up policy. Live sending stays off without a ready Telnyx config."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from scalify_calling.config import Settings, messaging_config_problems, sms_live_ready
from scalify_calling.models import MessageAttempt, SmsFollowUpPolicy
from scalify_calling.timeutil import utcnow, validate_timezone

DEFAULT_MISSED_CALL_TEMPLATE = (
    "Hi {{customer_name}}, this is Scalify Agency. We tried calling about {{service_phrase}}. "
    "If you'd like to talk, call us at {{callback_number}}. Reply STOP to opt out."
)


def get_or_create_policy(session: Session) -> SmsFollowUpPolicy:
    row = session.scalar(select(SmsFollowUpPolicy).order_by(SmsFollowUpPolicy.id.asc()))
    if row is None:
        row = SmsFollowUpPolicy(
            enabled=False,
            delay_minutes_after_no_answer=2,
            max_follow_ups=1,
            sending_hours_start=9,
            sending_hours_end=17,
            timezone_name="America/New_York",
            template_body=DEFAULT_MISSED_CALL_TEMPLATE,
            updated_at=utcnow(),
        )
        session.add(row)
        session.commit()
        return row
    changed = False
    if not (row.template_body or "").strip():
        row.template_body = DEFAULT_MISSED_CALL_TEMPLATE
        changed = True
    if changed:
        row.updated_at = utcnow()
        session.commit()
    return row


def provider_configured(settings: Settings) -> bool:
    """True when a non-stub provider is selected (may still have readiness blockers)."""
    return (settings.messaging_provider or "stub").strip().lower() not in {"", "stub"}


def update_policy(session: Session, settings: Settings, data: dict) -> SmsFollowUpPolicy:
    row = get_or_create_policy(session)
    if "delay_minutes_after_no_answer" in data and data["delay_minutes_after_no_answer"] is not None:
        row.delay_minutes_after_no_answer = max(1, min(24 * 60, int(data["delay_minutes_after_no_answer"])))
    if "max_follow_ups" in data and data["max_follow_ups"] is not None:
        row.max_follow_ups = max(1, min(5, int(data["max_follow_ups"])))
    if "sending_hours_start" in data and data["sending_hours_start"] is not None:
        row.sending_hours_start = max(0, min(23, int(data["sending_hours_start"])))
    if "sending_hours_end" in data and data["sending_hours_end"] is not None:
        row.sending_hours_end = max(0, min(23, int(data["sending_hours_end"])))
    if "timezone_name" in data and data["timezone_name"]:
        row.timezone_name = validate_timezone(str(data["timezone_name"])) or row.timezone_name
    if "template_body" in data and data["template_body"] is not None:
        text = str(data["template_body"]).strip()
        row.template_body = text or DEFAULT_MISSED_CALL_TEMPLATE
    want_enabled = bool(data["enabled"]) if "enabled" in data and data["enabled"] is not None else row.enabled
    # Stub provider can never enable auto-SMS. DRY_RUN may enable only when a real provider is selected
    # (sends stay [SIMULATED]). Live enable requires sms_live_ready.
    if not provider_configured(settings):
        row.enabled = False
    elif settings.dry_run:
        row.enabled = want_enabled
    elif not sms_live_ready(settings):
        row.enabled = False
    else:
        row.enabled = want_enabled
    row.updated_at = utcnow()
    session.commit()
    return row


def list_messages(session: Session) -> list[MessageAttempt]:
    return list(session.scalars(select(MessageAttempt).order_by(MessageAttempt.created_at.desc()).limit(200)))


def policy_public_dict(row: SmsFollowUpPolicy, settings: Settings) -> dict:
    configured = provider_configured(settings)
    ready = sms_live_ready(settings)
    blockers = messaging_config_problems(settings) if configured or settings.messaging_provider == "telnyx" else [
        "SMS provider not configured. Live sending is disabled."
    ]
    if settings.dry_run:
        note = "DRY_RUN is on: scheduled SMS will be labeled [SIMULATED] and not delivered."
    elif ready:
        note = "Live SMS is limited to TEST_ALLOWED_NUMBERS. Delivery requires Telnyx webhooks."
    elif configured:
        note = "Telnyx selected but not ready for live SMS. See blockers."
    else:
        note = "SMS provider not configured. Live sending is disabled."
    webhook_url = ""
    if settings.public_base_url:
        webhook_url = settings.public_base_url.rstrip("/") + "/api/webhooks/telnyx/messaging"
    return {
        "id": row.id,
        "enabled": row.enabled,
        "provider_configured": configured,
        "live_ready": ready,
        "messaging_provider": settings.messaging_provider,
        "dry_run": settings.dry_run,
        "delay_minutes_after_no_answer": row.delay_minutes_after_no_answer,
        "max_follow_ups": row.max_follow_ups,
        "sending_hours_start": row.sending_hours_start,
        "sending_hours_end": row.sending_hours_end,
        "timezone_name": row.timezone_name,
        "template_body": row.template_body or DEFAULT_MISSED_CALL_TEMPLATE,
        "default_template": DEFAULT_MISSED_CALL_TEMPLATE,
        "sms_from_masked": _mask(settings.telnyx_sms_from_number),
        "sms_callback_number": settings.sms_callback_number or "+13472014234",
        "sender_ready_attested": bool(settings.telnyx_sms_sender_ready),
        "webhook_public_url": webhook_url,
        "blockers": blockers if not ready and not settings.dry_run else [],
        "note": note,
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }


def _mask(number: str) -> str:
    text = (number or "").strip()
    if len(text) < 4:
        return ""
    return text[:2] + "••••••" + text[-4:]
