"""In-call Retell custom function endpoints. Signature-verified; no auth bypass."""

from __future__ import annotations

import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select

from scalify_calling.domain.eligibility import add_suppression
from scalify_calling.models import CallAttempt, Lead, ToolInvocation
from scalify_calling.services.appointment_service import cancel_callbacks_for_lead, save_callback_from_tool
from scalify_calling.services.handoff_service import handoff_transfer_guidance, save_handoff
from scalify_calling.services.sms_followup_service import cancel_pending_missed_sms
from scalify_calling.timeutil import utcnow

router = APIRouter(prefix="/api/retell/tools")


async def _verified_payload(request: Request) -> dict | JSONResponse:
    raw = await request.body()
    signature = request.headers.get("x-retell-signature")
    gateway = request.app.state.gateway
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return JSONResponse({"message": "Invalid body"}, status_code=400)
    if not gateway.verify_webhook(text, signature):
        return JSONResponse({"message": "Unauthorized"}, status_code=401)
    try:
        payload = json.loads(text) if text else {}
    except json.JSONDecodeError:
        return JSONResponse({"message": "Invalid JSON"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"message": "Invalid payload"}, status_code=400)
    return payload


def _args(payload: dict) -> dict:
    if "args" in payload and isinstance(payload["args"], dict):
        return payload["args"]
    return {key: value for key, value in payload.items() if key not in {"name", "call"}}


def _call_id(payload: dict) -> str:
    call = payload.get("call")
    if isinstance(call, dict):
        return str(call.get("call_id") or "")
    return ""


@router.post("/opt_out")
async def opt_out(request: Request):
    payload = await _verified_payload(request)
    if isinstance(payload, JSONResponse):
        return payload
    args = _args(payload)
    call_id = _call_id(payload)
    with request.app.state.session_factory() as session:
        attempt = None
        lead = None
        if call_id:
            attempt = session.scalar(select(CallAttempt).where(CallAttempt.retell_call_id == call_id))
        if attempt is not None:
            lead = session.get(Lead, attempt.lead_id)
        phone = str(args.get("phone_e164") or (lead.phone_e164 if lead else "") or "")
        if not phone and lead is None:
            body = {"ok": False, "message": "Could not identify the contact to suppress."}
            session.add(
                ToolInvocation(
                    tool_name="opt_out",
                    retell_call_id=call_id,
                    request_json=json.dumps(payload)[:5000],
                    response_json=json.dumps(body),
                    status="error",
                    created_at=utcnow(),
                )
            )
            session.commit()
            return JSONResponse(body, status_code=200)
        if lead is None and phone:
            lead = session.scalar(select(Lead).where(Lead.phone_e164 == phone))
        if lead is not None:
            phone = lead.phone_e164
        add_suppression(
            session,
            phone_e164=phone,
            reason="opt_out",
            source="in_call_tool",
            lead_id=lead.id if lead else None,
            notes="Recorded during live call via Retell custom function.",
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
        body = {
            "ok": True,
            "message": "The number has been suppressed. End the sales conversation politely.",
            "suppressed_phone": phone,
        }
        session.add(
            ToolInvocation(
                tool_name="opt_out",
                retell_call_id=call_id,
                call_attempt_id=attempt.id if attempt else None,
                request_json=json.dumps(payload)[:5000],
                response_json=json.dumps(body),
                status="ok",
                created_at=utcnow(),
            )
        )
        session.commit()
    return JSONResponse(body)


@router.post("/request_callback")
async def request_callback_tool(request: Request):
    """Interested-but-busy: save a callback request (not a calendar booking)."""
    payload = await _verified_payload(request)
    if isinstance(payload, JSONResponse):
        return payload
    args = _args(payload)
    call_id = _call_id(payload)
    with request.app.state.session_factory() as session:
        attempt = None
        if call_id:
            attempt = session.scalar(select(CallAttempt).where(CallAttempt.retell_call_id == call_id))
        if attempt is None:
            body = {
                "ok": False,
                "message": "Unknown call. Callback was not saved. Do not tell the customer it was recorded.",
            }
            session.add(
                ToolInvocation(
                    tool_name="request_callback",
                    retell_call_id=call_id,
                    request_json=json.dumps(payload)[:5000],
                    response_json=json.dumps(body),
                    status="error",
                    created_at=utcnow(),
                )
            )
            session.commit()
            return JSONResponse(body)
        try:
            row, created = save_callback_from_tool(session, attempt=attempt, args=args)
        except ValueError as exc:
            body = {
                "ok": False,
                "message": str(exc),
                "hint": "Ask the customer to confirm day, time, and timezone, then call request_callback again.",
            }
            session.add(
                ToolInvocation(
                    tool_name="request_callback",
                    retell_call_id=call_id,
                    call_attempt_id=attempt.id,
                    request_json=json.dumps(payload)[:5000],
                    response_json=json.dumps(body),
                    status="error",
                    created_at=utcnow(),
                )
            )
            session.commit()
            return JSONResponse(body)
        body = {
            "ok": True,
            "callback_id": row.id,
            "duplicate": not created,
            "preferred_window": row.preferred_window,
            "timezone_name": row.timezone_name,
            "preferred_at_utc": row.preferred_at.isoformat() if row.preferred_at else None,
            "status": row.status,
            "message": (
                "Callback request saved for the sales team. "
                "This is not a confirmed calendar appointment. "
                "You may tell the customer the request was recorded."
            ),
        }
        session.add(
            ToolInvocation(
                tool_name="request_callback",
                retell_call_id=call_id,
                call_attempt_id=attempt.id,
                request_json=json.dumps(payload)[:5000],
                response_json=json.dumps(body),
                status="ok",
                created_at=utcnow(),
            )
        )
        session.commit()
    return JSONResponse(body)


@router.post("/save_handoff")
async def save_handoff_tool(request: Request):
    payload = await _verified_payload(request)
    if isinstance(payload, JSONResponse):
        return payload
    args = _args(payload)
    call_id = _call_id(payload)
    with request.app.state.session_factory() as session:
        attempt = None
        if call_id:
            attempt = session.scalar(select(CallAttempt).where(CallAttempt.retell_call_id == call_id))
        if attempt is None:
            body = {"ok": False, "message": "Unknown call. Handoff was not saved."}
            session.add(
                ToolInvocation(
                    tool_name="save_handoff",
                    retell_call_id=call_id,
                    request_json=json.dumps(payload)[:5000],
                    response_json=json.dumps(body),
                    status="error",
                    created_at=utcnow(),
                )
            )
            session.commit()
            return JSONResponse(body)
        from scalify_calling.services.operator_settings_service import (
            get_or_create_settings,
            specialist_spoken_name,
        )

        main_need = str(args.get("main_need") or args.get("conversation_summary") or "").strip()
        requirements = str(args.get("requirements") or args.get("summary") or "").strip()
        summary = save_handoff(
            session,
            {
                "lead_id": attempt.lead_id,
                "call_attempt_id": attempt.id,
                "customer_name": args.get("customer_name") or attempt.lead.name,
                "service_requested": args.get("service_requested") or attempt.service_requested,
                "main_need": main_need,
                "requirements": requirements,
                "timeline": args.get("timeline") or "",
                "questions": args.get("questions") or "",
                "transfer_permission": bool(args.get("transfer_permission")),
                "original_call_id": call_id,
            },
        )
        ops = get_or_create_settings(session)
        guidance = handoff_transfer_guidance(summary, specialist_spoken=specialist_spoken_name(ops))
        can = bool(guidance.get("can_transfer"))
        body = {
            "ok": True,
            "handoff_saved": True,
            "transfer_connected": False,
            "handoff_id": summary.id,
            "lead_id": summary.lead_id,
            "call_attempt_id": attempt.id,
            "retell_call_id": call_id,
            "customer_name": summary.customer_name,
            "service_requested": summary.service_requested,
            "main_need": summary.main_need,
            "requirements": summary.requirements,
            "timeline": summary.timeline,
            "questions": summary.questions,
            "transfer_permission": summary.transfer_permission,
            "destination": summary.destination,
            "whisper_summary": attempt.transfer_whisper_summary or "",
            "can_transfer": can,
            "next_action": guidance.get("next_action"),
            "message": (
                "Handoff saved. Immediately call transfer_call now. "
                "Do not tell the customer the transfer connected until the platform bridges."
                if can
                else "Handoff saved but transfer is not available. Follow transfer.fallback and offer request_callback."
            ),
            "transfer": guidance,
            # save_handoff success alone is NOT a successful transfer.
            "transfer_completed": False,
        }
        session.add(
            ToolInvocation(
                tool_name="save_handoff",
                retell_call_id=call_id,
                call_attempt_id=attempt.id,
                request_json=json.dumps(payload)[:5000],
                response_json=json.dumps(body),
                status="ok",
                created_at=utcnow(),
            )
        )
        session.commit()
    return JSONResponse(body)
