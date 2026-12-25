"""Missed-call SMS follow-up: schedule on dial_no_answer, send via worker only."""

from __future__ import annotations

import json
import logging
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from scalify_calling.adapters.messaging import get_messaging_adapter
from scalify_calling.config import Settings
from scalify_calling.domain.eligibility import is_suppressed
from scalify_calling.models import CallAttempt, Campaign, Job, Lead, MessageAttempt, SmsFollowUpPolicy
from scalify_calling.services.sms_policy_service import DEFAULT_MISSED_CALL_TEMPLATE, get_or_create_policy
from scalify_calling.timeutil import utcnow, within_local_hours

logger = logging.getLogger(__name__)

PURPOSE = "missed_call_follow_up"
JOB_TYPE = "follow_up_message"
COOLDOWN = timedelta(hours=24)

# Retell docs: unanswered outbound = call_status not_connected + disconnection_reason dial_no_answer.
# Explicitly exclude connected, voicemail, busy, declined, invalid, and technical failures.
UNANSWERED_REASON = "dial_no_answer"
EXCLUDED_REASONS = frozenset(
    {
        "user_hangup",
        "agent_hangup",
        "user_requested_dnc",
        "call_transfer",
        "transfer_bridged",
        "transfer_cancelled",
        "call_take_over",
        "voicemail_reached",
        "ivr_reached",
        "inactivity",
        "max_duration_reached",
        "dial_busy",
        "dial_failed",
        "invalid_destination",
        "telephony_provider_permission_denied",
        "telephony_provider_unavailable",
        "sip_routing_error",
        "marked_as_spam",
        "network_blocked",
        "user_declined",
        "concurrency_limit_reached",
        "error_llm_websocket_open",
        "error_llm_websocket_lost_connection",
        "error_llm_websocket_runtime",
        "error_llm_websocket_corrupt_payload",
        "error_no_audio_received",
        "error_asr",
        "error_retell",
        "error_unknown",
        "error_user_not_joined",
        "registered_call_timeout",
        "no_valid_payment",
        "credit_exhausted",
        "budget_reached",
        "scam_detected",
    }
)
ACTIVE_MESSAGE_STATUSES = ("scheduled", "pending", "queued", "sending", "provider_accepted", "simulated")
CANCELABLE_MESSAGE_STATUSES = ("scheduled", "pending", "queued", "sending")
CONNECTED_STATUSES = frozenset({"ongoing", "ended", "registered"})


def is_unanswered_no_answer(attempt: CallAttempt) -> bool:
    """True only for Retell's dial_no_answer / not_connected unanswered outcome."""
    reason = (attempt.disconnection_reason or "").strip()
    if reason != UNANSWERED_REASON or reason in EXCLUDED_REASONS:
        return False
    status = (attempt.provider_status or attempt.technical_status or "").strip()
    if status and status != "not_connected":
        return False
    return True


def render_template(
    template: str,
    lead: Lead,
    *,
    callback_number: str = "+13472014234",
) -> str:
    name = " ".join((lead.name or "").split()).strip()
    body = (template or DEFAULT_MISSED_CALL_TEMPLATE).strip() or DEFAULT_MISSED_CALL_TEMPLATE
    service = " ".join((lead.service_needed or "").replace("_", " ").split()).strip()
    inquiry = bool(getattr(lead, "inquiry_confirmed", False))
    if inquiry and service:
        service_phrase = f"your inquiry about {service}"
    elif service:
        service_phrase = f"our {service} services"
    else:
        service_phrase = "our marketing, website, and design services"
    # Never claim an inquiry unless inquiry_confirmed is true.
    if not inquiry:
        body = body.replace("your inquiry about", "our services regarding")
        body = body.replace("We received your inquiry", "We tried reaching you")
    replacements = {
        "{{customer_name}}": name or "there",
        "{{service_needed}}": service or "our services",
        "{{service_phrase}}": service_phrase,
        "{{callback_number}}": callback_number or "+13472014234",
    }
    for key, value in replacements.items():
        body = body.replace(key, value)
    if not name and "Hi there," in body:
        body = body.replace("Hi there,", "Hi,")
    body = " ".join(body.split())
    if "STOP" not in body.upper():
        body = f"{body} Reply STOP to opt out."
    return body[:1500]


def _cooldown_blocks(session: Session, lead_id: int) -> bool:
    since = utcnow() - COOLDOWN
    count = session.scalar(
        select(func.count())
        .select_from(MessageAttempt)
        .where(
            MessageAttempt.lead_id == lead_id,
            MessageAttempt.purpose == PURPOSE,
            MessageAttempt.status.in_(ACTIVE_MESSAGE_STATUSES),
            MessageAttempt.created_at >= since,
        )
    )
    return int(count or 0) > 0


def sms_eligibility_blockers(session: Session, settings: Settings, lead: Lead, policy: SmsFollowUpPolicy) -> list[str]:
    from scalify_calling.config import messaging_config_problems, sms_live_ready

    blockers: list[str] = []
    if not policy.enabled:
        blockers.append("Missed-call SMS is disabled.")
    if settings.messaging_provider == "stub" and not settings.dry_run:
        blockers.append("SMS provider not configured.")
    elif not settings.dry_run and not sms_live_ready(settings):
        problems = messaging_config_problems(settings)
        blockers.append(problems[0] if problems else "SMS provider is not ready for live sends.")
    if is_suppressed(session, lead.phone_e164) is not None:
        blockers.append("Phone is suppressed.")
    if lead.do_not_contact or lead.status == "do_not_contact":
        blockers.append("Lead is do-not-contact.")
    if lead.contact_permission != "granted":
        blockers.append("SMS requires prior contact permission (a missed call is not consent).")
    if lead.contact_permission == "denied":
        blockers.append("Contact permission denied.")
    if lead.example_record:
        blockers.append("Example leads cannot receive SMS.")
    return blockers


def maybe_schedule_missed_call_sms(
    session: Session,
    settings: Settings,
    attempt: CallAttempt,
    *,
    after_voicemail: bool = False,
) -> MessageAttempt | None:
    """Enqueue a delayed SMS job after dial_no_answer. Never sends inside the webhook.

    When after_voicemail=True (voicemail webhook path with allow_sms_after_voicemail),
    schedule one delayed SMS after answering-machine detection — even if a voicemail
    was also left. Dial_no_answer path never marks voicemail delivered.
    """
    if attempt is None or attempt.lead_id is None:
        return None
    if after_voicemail:
        reason = (attempt.disconnection_reason or "").strip()
        if reason != "voicemail_reached":
            return None
        if not getattr(attempt, "voicemail_detected", False) and not getattr(attempt, "voicemail_left", False):
            return None
    else:
        if not is_unanswered_no_answer(attempt):
            return None
        if getattr(attempt, "voicemail_detected", False) or getattr(attempt, "voicemail_left", False):
            logger.info("missed_sms skip lead=%s reason=voicemail_already_handled", attempt.lead_id)
            return None
    policy = get_or_create_policy(session)
    lead = session.get(Lead, attempt.lead_id)
    if lead is None:
        return None
    blockers = sms_eligibility_blockers(session, settings, lead, policy)
    if blockers:
        logger.info("missed_sms skip lead=%s reason=%s", lead.id, blockers[0])
        return None
    if _cooldown_blocks(session, lead.id):
        logger.info("missed_sms cooldown lead=%s", lead.id)
        return None
    existing = session.scalar(
        select(MessageAttempt).where(
            MessageAttempt.call_attempt_id == attempt.id,
            MessageAttempt.purpose == PURPOSE,
        )
    )
    if existing is not None:
        return existing
    delay = max(1, int(policy.delay_minutes_after_no_answer or 2))
    run_at = utcnow() + timedelta(minutes=delay)
    body = render_template(
        policy.template_body,
        lead,
        callback_number=settings.sms_callback_number or "+13472014234",
    )
    idempotency_key = f"missed-sms-call-{attempt.id}"
    if session.scalar(select(Job.id).where(Job.idempotency_key == idempotency_key)) is not None:
        return session.scalar(
            select(MessageAttempt).where(
                MessageAttempt.call_attempt_id == attempt.id,
                MessageAttempt.purpose == PURPOSE,
            )
        )
    job = Job(
        job_type=JOB_TYPE,
        lead_id=lead.id,
        campaign_id=attempt.campaign_id,
        call_attempt_id=attempt.id,
        run_at=run_at,
        state="pending",
        idempotency_key=idempotency_key,
        payload_json=json.dumps({"purpose": PURPOSE, "call_attempt_id": attempt.id}, separators=(",", ":")),
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(job)
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError:
        return session.scalar(
            select(MessageAttempt).where(
                MessageAttempt.call_attempt_id == attempt.id,
                MessageAttempt.purpose == PURPOSE,
            )
        )
    message = MessageAttempt(
        lead_id=lead.id,
        job_id=job.id,
        call_attempt_id=attempt.id,
        channel="sms",
        provider=settings.messaging_provider or "stub",
        status="scheduled",
        purpose=PURPOSE,
        to_number=lead.phone_e164,
        body=body,
        scheduled_for=run_at,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(message)
    session.flush()
    logger.info(
        "missed_sms scheduled lead=%s call_attempt=%s run_at=%s",
        lead.id,
        attempt.id,
        run_at.isoformat(),
    )
    return message


def cancel_pending_missed_sms(
    session: Session,
    *,
    lead_id: int | None = None,
    campaign_id: int | None = None,
    reason: str,
) -> int:
    now = utcnow()
    job_filter = [
        Job.job_type == JOB_TYPE,
        Job.state.in_(("pending", "claimed")),
    ]
    if lead_id is not None:
        job_filter.append(Job.lead_id == lead_id)
    if campaign_id is not None:
        job_filter.append(Job.campaign_id == campaign_id)
    result = session.execute(
        update(Job).where(*job_filter).values(state="cancelled", updated_at=now, last_error=reason[:500])
    )
    msg_filter = [
        MessageAttempt.purpose == PURPOSE,
        MessageAttempt.status.in_(CANCELABLE_MESSAGE_STATUSES),
    ]
    if lead_id is not None:
        msg_filter.append(MessageAttempt.lead_id == lead_id)
    if campaign_id is not None:
        msg_filter.append(
            MessageAttempt.job_id.in_(select(Job.id).where(Job.campaign_id == campaign_id, Job.job_type == JOB_TYPE))
        )
    session.execute(
        update(MessageAttempt)
        .where(*msg_filter)
        .values(status="cancelled", error_detail=reason[:500], updated_at=now)
    )
    return int(result.rowcount or 0)


def cancel_on_connected_call(session: Session, attempt: CallAttempt) -> None:
    """Cancel pending missed-call SMS when the customer connects with our team."""
    status = (attempt.provider_status or attempt.technical_status or "").strip()
    reason = (attempt.disconnection_reason or "").strip()
    # Voicemail / IVR / unanswered are not a live conversation — do not treat as connected.
    non_person = {
        UNANSWERED_REASON,
        "dial_busy",
        "dial_failed",
        "voicemail_reached",
        "ivr_reached",
        "user_declined",
        "invalid_destination",
    }
    if reason in non_person:
        return
    connected = status in {"ongoing", "ended"}
    if status == "ongoing" or connected:
        cancel_pending_missed_sms(
            session,
            lead_id=attempt.lead_id,
            reason="Cancelled: customer connected with our team.",
        )


def handle_sms_opt_out_reply(session: Session, phone_e164: str, *, source: str = "sms_reply") -> None:
    """Persist STOP/opt-out from SMS replies and cancel pending outreach."""
    from scalify_calling.domain.eligibility import add_suppression

    add_suppression(
        session,
        phone_e164=phone_e164,
        reason="sms_stop",
        source=source,
        notes="SMS opt-out reply",
    )


def process_follow_up_message_job(
    session: Session,
    settings: Settings,
    job: Job,
) -> str:
    """
    Returns terminal job state: done | failed | cancelled, or 'defer' to re-queue.
    """
    policy = get_or_create_policy(session)
    lead = session.get(Lead, job.lead_id) if job.lead_id else None
    message = session.scalar(select(MessageAttempt).where(MessageAttempt.job_id == job.id))
    if lead is None:
        if message:
            message.status = "cancelled"
            message.error_detail = "Lead missing."
            message.updated_at = utcnow()
        return "cancelled"
    if job.campaign_id:
        campaign = session.get(Campaign, job.campaign_id)
        if campaign is not None and campaign.status == "paused":
            job.state = "pending"
            job.run_at = utcnow() + timedelta(minutes=15)
            job.lease_owner = ""
            job.lease_until = None
            job.last_error = "Held: campaign paused."
            job.updated_at = utcnow()
            if message:
                message.error_detail = "Held: campaign paused."
                message.updated_at = utcnow()
            return "defer"
        if campaign is not None and campaign.status == "stopped":
            cancel_pending_missed_sms(session, campaign_id=campaign.id, reason="Cancelled: campaign stopped.")
            return "cancelled"

    blockers = sms_eligibility_blockers(session, settings, lead, policy)
    if blockers:
        if message:
            message.status = "cancelled"
            message.error_detail = blockers[0][:500]
            message.updated_at = utcnow()
        return "cancelled"

    # Recipient-local hours only — never invent a timezone when the lead has none.
    tz = (lead.timezone_name or "").strip()
    if not tz:
        job.state = "pending"
        job.run_at = utcnow() + timedelta(minutes=30)
        job.lease_owner = ""
        job.lease_until = None
        job.last_error = "Deferred: lead timezone unknown; will not guess a zone."
        job.updated_at = utcnow()
        if message:
            message.error_detail = "Deferred: lead timezone unknown; will not guess a zone."
            message.updated_at = utcnow()
        return "defer"
    try:
        in_window = within_local_hours(
            utcnow(), tz, policy.sending_hours_start, policy.sending_hours_end
        )
    except Exception:
        job.state = "pending"
        job.run_at = utcnow() + timedelta(minutes=30)
        job.lease_owner = ""
        job.lease_until = None
        job.last_error = "Deferred: lead timezone invalid."
        job.updated_at = utcnow()
        if message:
            message.error_detail = "Deferred: lead timezone invalid."
            message.updated_at = utcnow()
        return "defer"
    if not in_window:
        job.state = "pending"
        job.run_at = utcnow() + timedelta(minutes=30)
        job.lease_owner = ""
        job.lease_until = None
        job.last_error = "Deferred: outside recipient-local SMS hours."
        job.updated_at = utcnow()
        if message:
            message.error_detail = "Deferred: outside recipient-local SMS hours."
            message.updated_at = utcnow()
        return "defer"

    body = (
        message.body
        if message and message.body
        else render_template(
            policy.template_body,
            lead,
            callback_number=settings.sms_callback_number or "+13472014234",
        )
    )
    if message is None:
        message = MessageAttempt(
            lead_id=lead.id,
            job_id=job.id,
            call_attempt_id=job.call_attempt_id,
            channel="sms",
            provider=settings.messaging_provider or "stub",
            status="sending",
            purpose=PURPOSE,
            to_number=lead.phone_e164,
            body=body,
            scheduled_for=job.run_at,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(message)
    else:
        message.status = "sending"
        message.body = body
        message.updated_at = utcnow()
    session.flush()

    # DRY_RUN: simulate only — never hit a live provider.
    if settings.dry_run:
        message.status = "simulated"
        message.provider = settings.messaging_provider or "stub"
        message.provider_message_id = f"sim-{message.id}"
        message.error_detail = "[SIMULATED] DRY_RUN is true; message was not sent."
        message.body = f"[SIMULATED] {body}"[:1500]
        message.updated_at = utcnow()
        return "done"

    if settings.messaging_provider == "stub":
        message.status = "failed"
        message.error_detail = "SMS provider not configured."
        message.updated_at = utcnow()
        return "failed"

    from scalify_calling.config import sms_live_ready

    if not sms_live_ready(settings):
        message.status = "failed"
        message.error_detail = "SMS provider configuration incomplete or sender not attested ready."
        message.updated_at = utcnow()
        return "failed"

    allowed = settings.test_allowed_numbers
    if not allowed or lead.phone_e164 not in allowed:
        message.status = "failed"
        message.error_detail = "Live SMS restricted to TEST_ALLOWED_NUMBERS."
        message.updated_at = utcnow()
        return "failed"

    adapter = get_messaging_adapter(settings.messaging_provider, settings)
    try:
        result = adapter.send(to_e164=lead.phone_e164, body=body, channel="sms")
    except Exception as exc:  # noqa: BLE001
        message.status = "failed"
        message.error_detail = f"Provider error ({type(exc).__name__}); not auto-retried."[:500]
        message.updated_at = utcnow()
        return "failed"

    status = (result.status or "").lower()
    if status in {"blocked", "failed", "error"}:
        message.status = "failed"
        message.error_detail = (result.error or "Provider rejected send.")[:500]
        message.provider_message_id = result.provider_message_id or ""
        message.updated_at = utcnow()
        return "failed"
    if status == "queued":
        message.status = "queued"
        message.provider_message_id = result.provider_message_id or ""
        message.error_detail = ""
        message.updated_at = utcnow()
        return "done"
    if status in {"accepted", "sent", "provider_accepted"}:
        message.status = "provider_accepted"
        message.provider_message_id = result.provider_message_id or ""
        message.error_detail = ""
        message.updated_at = utcnow()
        # Delivered only after explicit provider delivery confirmation (webhook later).
        return "done"
    if status == "delivered":
        message.status = "delivered"
        message.provider_message_id = result.provider_message_id or ""
        message.updated_at = utcnow()
        return "done"
    # Uncertain — do not blindly resend.
    message.status = "failed"
    message.error_detail = f"Uncertain provider response ({result.status!r}); not auto-retried."[:500]
    message.provider_message_id = result.provider_message_id or ""
    message.updated_at = utcnow()
    return "failed"
