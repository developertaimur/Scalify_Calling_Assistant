from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from scalify_calling.models import CallAttempt, Expert, HandoffSummary, ServiceRoute
from scalify_calling.timeutil import utcnow


def create_expert(
    session: Session,
    *,
    title: str,
    display_name: str,
    destination_e164: str,
    destination_kind: str,
    notes: str,
    service_codes: list[str],
) -> Expert:
    expert = Expert(
        title=title,
        display_name=display_name or title,
        destination_e164=destination_e164,
        destination_kind=destination_kind,
        notes=notes,
        active=True,
        created_at=utcnow(),
    )
    session.add(expert)
    session.flush()
    for code in service_codes:
        session.add(ServiceRoute(service_code=code, expert_id=expert.id, active=True))
    session.commit()
    return expert


def resolve_route(session: Session, service_code: str) -> Expert | None:
    route = session.scalar(
        select(ServiceRoute).where(ServiceRoute.service_code == service_code, ServiceRoute.active.is_(True))
    )
    if route is None:
        # Fall back to any active sales route.
        route = session.scalar(select(ServiceRoute).where(ServiceRoute.active.is_(True)))
    if route is None:
        return session.scalar(select(Expert).where(Expert.active.is_(True)))
    return session.get(Expert, route.expert_id)


def save_handoff(session: Session, data: dict) -> HandoffSummary:
    destination = data.get("destination") or ""
    expert_id = data.get("expert_id")
    if not destination and expert_id:
        expert = session.get(Expert, expert_id)
        if expert is not None and expert.active:
            destination = expert.destination_e164
    if not destination and data.get("service_requested"):
        expert = resolve_route(session, str(data["service_requested"]))
        if expert is not None:
            expert_id = expert.id
            destination = expert.destination_e164
    permission = bool(data.get("transfer_permission"))
    summary = HandoffSummary(
        public_id="ho" + uuid.uuid4().hex,
        lead_id=int(data["lead_id"]),
        call_attempt_id=data.get("call_attempt_id"),
        customer_name=str(data["customer_name"]),
        service_requested=str(data.get("service_requested") or ""),
        main_need=str(data.get("main_need") or ""),
        requirements=str(data.get("requirements") or ""),
        timeline=str(data.get("timeline") or ""),
        questions=str(data.get("questions") or ""),
        transfer_permission=permission,
        expert_id=expert_id,
        destination=destination,
        original_call_id=str(data.get("original_call_id") or ""),
        created_at=utcnow(),
    )
    session.add(summary)
    attempt_id = data.get("call_attempt_id")
    if attempt_id:
        attempt = session.get(CallAttempt, attempt_id)
        if attempt is not None:
            if permission and destination:
                attempt.transfer_status = "requested"
                attempt.transfer_destination = destination
                attempt.transfer_failure_reason = ""
                # Private warm-transfer whisper text for the specialist (never invent success).
                need = str(data.get("main_need") or data.get("service_requested") or "").strip()
                attempt.transfer_whisper_summary = (
                    f"Warm transfer from Amy. Customer {summary.customer_name}. "
                    f"Need: {need or 'confirmed during call'}. "
                    f"Permission granted. Stay on for handoff."
                )[:2000]
            elif permission and not destination:
                attempt.transfer_status = "failed"
                attempt.transfer_destination = ""
                attempt.transfer_failure_reason = (
                    "save_handoff succeeded with permission but no Expert destination is configured."
                )
            attempt.updated_at = utcnow()
    session.commit()
    return summary


def record_transfer_outcome(
    session: Session,
    attempt: CallAttempt,
    *,
    outcome: str,
    destination: str = "",
    detail: str = "",
) -> CallAttempt:
    allowed = {"requested", "started", "bridged", "cancelled", "failed", "ended", "not_requested"}
    if outcome not in allowed:
        raise ValueError(f"Unsupported transfer outcome: {outcome}")
    attempt.transfer_status = outcome
    if destination:
        attempt.transfer_destination = destination[:80]
    if detail and attempt.error_detail == "":
        attempt.error_detail = detail[:500]
    attempt.updated_at = utcnow()
    session.commit()
    return attempt


def list_handoffs(
    session: Session,
    *,
    needs_attention: bool | None = None,
    limit: int = 100,
) -> list[HandoffSummary]:
    stmt = select(HandoffSummary).order_by(HandoffSummary.created_at.desc())
    if needs_attention is True:
        stmt = stmt.where(HandoffSummary.reviewed_at.is_(None))
    elif needs_attention is False:
        stmt = stmt.where(HandoffSummary.reviewed_at.is_not(None))
    return list(session.scalars(stmt.limit(min(limit, 200))))


def mark_handoff_reviewed(session: Session, summary: HandoffSummary) -> HandoffSummary:
    summary.reviewed_at = utcnow()
    session.commit()
    return summary


def update_expert(session: Session, expert: Expert, data: dict) -> Expert:
    for key in ("title", "display_name", "destination_e164", "destination_kind", "notes", "active"):
        if key in data and data[key] is not None:
            setattr(expert, key, data[key])
    if "service_codes" in data and data["service_codes"] is not None:
        for route in list(session.scalars(select(ServiceRoute).where(ServiceRoute.expert_id == expert.id))):
            session.delete(route)
        for code in data["service_codes"]:
            session.add(ServiceRoute(service_code=str(code), expert_id=expert.id, active=True))
    session.commit()
    return expert


def expert_service_codes(session: Session, expert_id: int) -> list[str]:
    return list(
        session.scalars(select(ServiceRoute.service_code).where(ServiceRoute.expert_id == expert_id))
    )


def handoff_transfer_guidance(summary: HandoffSummary, *, specialist_spoken: str = "our specialist") -> dict[str, object]:
    """Provider-boundary guidance. Zoom Phone vs Meetings is still an operator decision."""
    if not summary.transfer_permission:
        return {
            "can_transfer": False,
            "reason": "Customer has not explicitly agreed to a transfer.",
            "next_action": "continue_or_callback",
            "fallback": "Continue the conversation or offer a callback/meeting.",
        }
    if not summary.destination:
        return {
            "can_transfer": False,
            "reason": "No configured E.164/SIP expert destination for this service.",
            "next_action": "request_callback",
            "fallback": (
                "Do not invent a number. Apologize, keep the caller if possible, collect day/time/timezone, "
                "and call request_callback. Zoom Meeting links are not Retell Transfer Call destinations."
            ),
        }
    return {
        "can_transfer": True,
        "destination": summary.destination,
        "destination_kind": "e164_or_sip",
        "specialist_spoken_name": specialist_spoken,
        "next_action": "transfer_call",
        "note": (
            "Path A only: destination must match the Retell Transfer Call tool number. "
            "Immediately call transfer_call (warm + whisper when configured). "
            "Do not tell the customer the transfer succeeded until the platform bridges."
        ),
        "fallback_if_unanswered": (
            "If transfer_call fails or no specialist answers, apologize, stay on the line if possible, "
            "collect day/time/timezone, call request_callback, and do not claim a successful transfer."
        ),
    }
