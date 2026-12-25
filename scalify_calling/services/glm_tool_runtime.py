"""Execute Amy tool actions for the GLM Custom LLM bridge (server-side, no Retell signature)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from scalify_calling.domain.eligibility import add_suppression
from scalify_calling.models import CallAttempt, Lead, ToolInvocation
from scalify_calling.services.appointment_service import cancel_callbacks_for_lead, save_callback_from_tool
from scalify_calling.services.handoff_service import handoff_transfer_guidance, save_handoff
from scalify_calling.services.operator_settings_service import get_or_create_settings, specialist_spoken_name
from scalify_calling.services.sms_followup_service import cancel_pending_missed_sms
from scalify_calling.timeutil import utcnow


def resolve_attempt(session: Session, call_id: str) -> CallAttempt | None:
    if not call_id:
        return None
    return session.scalar(select(CallAttempt).where(CallAttempt.retell_call_id == call_id))


def execute_glm_tool(
    session_factory: sessionmaker[Session],
    *,
    call_id: str,
    name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    name = (name or "").strip()
    with session_factory() as session:
        attempt = resolve_attempt(session, call_id)
        if name == "save_handoff":
            body = _save_handoff(session, attempt, call_id, arguments)
        elif name == "request_callback":
            body = _request_callback(session, attempt, call_id, arguments)
        elif name == "opt_out":
            body = _opt_out(session, attempt, call_id, arguments)
        elif name == "transfer_call":
            body = _transfer_call(session, attempt, arguments)
        elif name == "end_call":
            body = {
                "ok": True,
                "end_call": True,
                "spoken_line": str(arguments.get("spoken_line") or "Thank you for your time. Goodbye."),
                "message": "End the call after speaking the closing line.",
            }
        else:
            body = {"ok": False, "message": f"Unknown tool: {name}"}
        session.add(
            ToolInvocation(
                tool_name=f"glm:{name}",
                retell_call_id=call_id,
                call_attempt_id=attempt.id if attempt else None,
                request_json=json.dumps({"name": name, "args": arguments})[:5000],
                response_json=json.dumps(body)[:5000],
                status="ok" if body.get("ok") else "error",
                created_at=utcnow(),
            )
        )
        session.commit()
        return body


def _save_handoff(
    session: Session,
    attempt: CallAttempt | None,
    call_id: str,
    args: dict[str, Any],
) -> dict[str, Any]:
    if attempt is None:
        return {"ok": False, "message": "Unknown call. Handoff was not saved.", "can_transfer": False}
    summary = save_handoff(
        session,
        {
            "lead_id": attempt.lead_id,
            "call_attempt_id": attempt.id,
            "customer_name": args.get("customer_name") or (attempt.lead.name if attempt.lead else ""),
            "service_requested": args.get("service_requested") or attempt.service_requested,
            "main_need": str(args.get("main_need") or args.get("conversation_summary") or "").strip(),
            "requirements": str(args.get("requirements") or args.get("summary") or "").strip(),
            "timeline": args.get("timeline") or "",
            "questions": args.get("questions") or "",
            "transfer_permission": bool(args.get("transfer_permission")),
            "original_call_id": call_id,
        },
    )
    ops = get_or_create_settings(session)
    guidance = handoff_transfer_guidance(summary, specialist_spoken=specialist_spoken_name(ops))
    can = bool(guidance.get("can_transfer"))
    return {
        "ok": True,
        "handoff_saved": True,
        "can_transfer": can,
        "destination": summary.destination,
        "next_action": guidance.get("next_action"),
        "transfer": guidance,
        "transfer_completed": False,
        "message": (
            "Handoff saved. Immediately call transfer_call now."
            if can
            else "Handoff saved but transfer is not available. Offer request_callback."
        ),
    }


def _request_callback(
    session: Session,
    attempt: CallAttempt | None,
    call_id: str,
    args: dict[str, Any],
) -> dict[str, Any]:
    if attempt is None:
        return {
            "ok": False,
            "message": "Unknown call. Callback was not saved. Do not tell the customer it was recorded.",
        }
    try:
        row, created = save_callback_from_tool(session, attempt=attempt, args=args)
    except ValueError as exc:
        return {
            "ok": False,
            "message": str(exc),
            "hint": "Ask the customer to confirm day, time, and timezone, then call request_callback again.",
        }
    return {
        "ok": True,
        "callback_id": row.id,
        "duplicate": not created,
        "preferred_window": row.preferred_window,
        "timezone_name": row.timezone_name,
        "status": row.status,
        "message": (
            "Callback request saved for the sales team. "
            "This is not a confirmed calendar appointment."
        ),
    }


def _opt_out(
    session: Session,
    attempt: CallAttempt | None,
    call_id: str,
    args: dict[str, Any],
) -> dict[str, Any]:
    lead = None
    if attempt is not None:
        lead = session.get(Lead, attempt.lead_id)
    phone = str(args.get("phone_e164") or (lead.phone_e164 if lead else "") or "")
    if not phone and lead is None:
        return {"ok": False, "message": "Could not identify the contact to suppress.", "end_call": False}
    if lead is None and phone:
        lead = session.scalar(select(Lead).where(Lead.phone_e164 == phone))
    if lead is not None:
        phone = lead.phone_e164
    add_suppression(
        session,
        phone_e164=phone,
        reason="opt_out",
        source="glm_custom_llm",
        lead_id=lead.id if lead else None,
        notes="Recorded during GLM Custom LLM test call.",
    )
    if lead is not None:
        cancel_callbacks_for_lead(
            session,
            lead_id=lead.id,
            reason="Cancelled: customer opted out during the call.",
        )
        cancel_pending_missed_sms(
            session,
            lead_id=lead.id,
            reason="Cancelled: customer opted out during the call.",
        )
    if attempt is not None:
        attempt.intent = "opted_out"
        attempt.business_outcome = "opted_out"
        attempt.interest_outcome = "opted_out"
        attempt.updated_at = utcnow()
    return {
        "ok": True,
        "end_call": True,
        "spoken_line": str(
            args.get("spoken_line")
            or "Understood — I will make sure we do not contact this number again. Goodbye."
        ),
        "suppressed_phone": phone,
        "message": "Number suppressed. Speak the closing line then end the call.",
    }


def _transfer_call(
    session: Session,
    attempt: CallAttempt | None,
    args: dict[str, Any],
) -> dict[str, Any]:
    if attempt is None:
        return {"ok": False, "message": "Unknown call. Transfer not started.", "can_transfer": False}
    destination = (attempt.transfer_destination or "").strip()
    if attempt.transfer_status not in {"requested", "started"} or not destination:
        return {
            "ok": False,
            "can_transfer": False,
            "message": (
                "Transfer is not ready. Call save_handoff with transfer_permission=true first "
                "and wait for can_transfer=true."
            ),
        }
    return {
        "ok": True,
        "can_transfer": True,
        "transfer_number": destination,
        "spoken_line": str(args.get("spoken_line") or "Perfect — connecting you with our specialist now."),
        "message": "Speak the connecting line; the platform will transfer after it finishes.",
        "no_interruption_allowed": True,
    }
