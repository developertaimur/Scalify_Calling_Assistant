"""Personalized Retell voicemail policy (per-call override; does not auto-edit the agent)."""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from scalify_calling.constants import SERVICE_LABELS
from scalify_calling.models import CallAttempt, Lead, VoicemailPolicy
from scalify_calling.phones import PhoneError, normalize_phone
from scalify_calling.timeutil import utcnow

DEFAULT_COLD_TEMPLATE = (
    "Hi {{customer_name}}, this is Scalify Agency's sales assistant. I'm reaching out about "
    "{{service_needed}} for your business. If you'd like to discuss it, please call our team at "
    "{{callback_number}}. Again, that's {{callback_number}}. Thank you."
)
DEFAULT_INQUIRY_TEMPLATE = (
    "Hi {{customer_name}}, this is Scalify Agency's sales assistant. We received your inquiry about "
    "{{service_needed}} and wanted to follow up. If you're still looking for help, please call our "
    "team at {{callback_number}}. Again, that's {{callback_number}}. Thank you."
)


def get_or_create_policy(session: Session) -> VoicemailPolicy:
    row = session.scalar(select(VoicemailPolicy).order_by(VoicemailPolicy.id.asc()))
    if row is None:
        row = VoicemailPolicy(
            enabled=False,
            callback_number_e164="",
            cold_template=DEFAULT_COLD_TEMPLATE,
            inquiry_template=DEFAULT_INQUIRY_TEMPLATE,
            allow_sms_after_voicemail=True,
            updated_at=utcnow(),
        )
        session.add(row)
        session.commit()
        return row
    changed = False
    if not (row.cold_template or "").strip():
        row.cold_template = DEFAULT_COLD_TEMPLATE
        changed = True
    if not (row.inquiry_template or "").strip():
        row.inquiry_template = DEFAULT_INQUIRY_TEMPLATE
        changed = True
    if changed:
        row.updated_at = utcnow()
        session.commit()
    return row


def callback_configured(policy: VoicemailPolicy) -> bool:
    return bool((policy.callback_number_e164 or "").strip())


def voicemail_ready(policy: VoicemailPolicy) -> bool:
    return bool(policy.enabled and callback_configured(policy))


def _spoken_service(lead: Lead) -> str:
    raw = (lead.service_needed or "").strip()
    if not raw or raw in {"other", "not provided"}:
        return "our business services"
    return SERVICE_LABELS.get(raw, raw.replace("_", " "))


def render_voicemail_text(policy: VoicemailPolicy, lead: Lead) -> str:
    inquiry = bool(getattr(lead, "inquiry_confirmed", False))
    # Never treat service_needed alone as a confirmed prior inquiry.
    template = (policy.inquiry_template if inquiry else policy.cold_template) or (
        DEFAULT_INQUIRY_TEMPLATE if inquiry else DEFAULT_COLD_TEMPLATE
    )
    name = " ".join((lead.name or "").split()).strip()
    service = _spoken_service(lead)
    callback = (policy.callback_number_e164 or "").strip()
    text = template
    if "{{customer_name}}" in text:
        if name:
            text = text.replace("{{customer_name}}", name)
        else:
            text = text.replace("Hi {{customer_name}},", "Hi,").replace("{{customer_name}}", "")
    text = text.replace("{{service_needed}}", service)
    text = text.replace("{{callback_number}}", callback)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:1000]


def build_retell_voicemail_override(policy: VoicemailPolicy, lead: Lead) -> dict | None:
    """
    Per-call agent_override payload for create_phone_call.

    When ready: leave one static personalized message after answering-machine detection.
    When not ready: hang up on voicemail so we never invent a callback number.
    Returns None only if caller should omit override entirely (not used currently).
    """
    if voicemail_ready(policy):
        return {
            "agent": {
                "voicemail_option": {
                    "action": {
                        "type": "static_text",
                        "text": render_voicemail_text(policy, lead),
                    }
                }
            }
        }
    return {
        "agent": {
            "voicemail_option": {
                "action": {"type": "hangup"},
            }
        }
    }


def update_policy(session: Session, data: dict) -> VoicemailPolicy:
    row = get_or_create_policy(session)
    if "cold_template" in data and data["cold_template"] is not None:
        row.cold_template = str(data["cold_template"]).strip() or DEFAULT_COLD_TEMPLATE
    if "inquiry_template" in data and data["inquiry_template"] is not None:
        row.inquiry_template = str(data["inquiry_template"]).strip() or DEFAULT_INQUIRY_TEMPLATE
    if "allow_sms_after_voicemail" in data and data["allow_sms_after_voicemail"] is not None:
        row.allow_sms_after_voicemail = bool(data["allow_sms_after_voicemail"])
    if "callback_number_e164" in data and data["callback_number_e164"] is not None:
        raw = str(data["callback_number_e164"]).strip()
        if not raw:
            row.callback_number_e164 = ""
        else:
            try:
                parsed = normalize_phone(raw if raw.startswith("+") else raw, "US" if not raw.startswith("+") else None)
                row.callback_number_e164 = parsed.e164
            except PhoneError as exc:
                raise ValueError(exc.message or "Callback number must be a valid E.164 business number.") from exc
    want_enabled = bool(data["enabled"]) if "enabled" in data and data["enabled"] is not None else row.enabled
    if want_enabled and not callback_configured(row):
        row.enabled = False
    else:
        row.enabled = want_enabled
    row.updated_at = utcnow()
    session.commit()
    return row


def policy_public_dict(row: VoicemailPolicy) -> dict:
    ready = voicemail_ready(row)
    setup = []
    if not callback_configured(row):
        setup.append("Configure a verified business callback number before enabling voicemail.")
    if row.enabled and not ready:
        setup.append("Voicemail stays disabled until a callback number is saved.")
    return {
        "id": row.id,
        "enabled": row.enabled,
        "ready": ready,
        "callback_number_e164": row.callback_number_e164,
        "cold_template": row.cold_template or DEFAULT_COLD_TEMPLATE,
        "inquiry_template": row.inquiry_template or DEFAULT_INQUIRY_TEMPLATE,
        "allow_sms_after_voicemail": row.allow_sms_after_voicemail,
        "setup_requirements": setup,
        "retell_apply": {
            "mode": "per_call_override",
            "saved_in_scalify": True,
            "applied_to_retell_agent_config": False,
            "applied_on_outbound_create": ready,
            "note": (
                "Scalify applies voicemail_option on each outbound create_phone_call via agent_override. "
                "It does not rewrite the Retell agent automatically. Also enable Voicemail Detection in "
                "Retell Call settings (Leave a message / Static Sentence) so detection is on for the agent. "
                "When allow_sms_after_voicemail is on, one delayed missed-call SMS is scheduled after "
                "voicemail_reached (delay editable on the SMS page)."
            ),
        },
        "default_cold_template": DEFAULT_COLD_TEMPLATE,
        "default_inquiry_template": DEFAULT_INQUIRY_TEMPLATE,
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }


def record_voicemail_reached(session: Session, attempt: CallAttempt, *, spoken_text: str = "") -> None:
    """Record answering-machine detection; mark left only when a message was prepared."""
    attempt.voicemail_detected = True
    prepared = (attempt.voicemail_text or "").strip() or (spoken_text or "").strip()
    if prepared:
        attempt.voicemail_left = True
        if spoken_text and not (attempt.voicemail_text or "").strip():
            attempt.voicemail_text = spoken_text[:2000]
    attempt.updated_at = utcnow()
