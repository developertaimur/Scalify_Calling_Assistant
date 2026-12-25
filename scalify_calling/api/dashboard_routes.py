"""Additional /api/v1 routes for the Next.js dashboard."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from scalify_calling.call_service import release_reviewed_attempt
from scalify_calling.config import Settings
from scalify_calling.deps import get_db, get_settings, optional_user, require_api_access
from scalify_calling.metrics import search_calls, search_leads
from scalify_calling.models import (
    CallAttempt,
    CallbackRequest,
    Campaign,
    Expert,
    HandoffSummary,
    Lead,
    UserAccount,
)
from scalify_calling.schemas.appointments import CallbackOut, CallbackUpdate
from scalify_calling.schemas.campaigns import CampaignOut, CampaignUpdate
from scalify_calling.schemas.calls import ActionResultOut, CallAttemptOut
from scalify_calling.schemas.handoff import ExpertOut, ExpertUpdate, HandoffOut
from scalify_calling.schemas.leads import LeadOut
from scalify_calling.services.appointment_service import list_callbacks, serialize_callback, update_callback
from scalify_calling.services.auth_service import logout, update_availability
from scalify_calling.services.campaign_service import campaign_detail, update_campaign
from scalify_calling.services.dashboard_service import (
    build_readiness,
    campaign_preflight,
    dashboard_bundle,
    paginate,
    worker_status,
)
from scalify_calling.services.handoff_service import (
    expert_service_codes,
    list_handoffs,
    mark_handoff_reviewed,
    update_expert,
)
from scalify_calling.services.sms_policy_service import (
    get_or_create_policy,
    list_messages,
    policy_public_dict,
    update_policy,
)
from scalify_calling.services.voicemail_service import (
    get_or_create_policy as get_voicemail_policy,
    policy_public_dict as voicemail_policy_public_dict,
    update_policy as update_voicemail_policy,
)
from scalify_calling.call_service import live_call_blockers

router = APIRouter(prefix="/api/v1")


def _expert_out(session: Session, expert: Expert) -> dict:
    data = ExpertOut.model_validate(expert).model_dump()
    data["service_codes"] = expert_service_codes(session, expert.id)
    return data


@router.get("/metrics")
def api_metrics(
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user=Depends(require_api_access),
):
    return dashboard_bundle(session, settings)


@router.get("/readiness")
def api_readiness(
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user=Depends(require_api_access),
):
    return build_readiness(settings, session)


@router.get("/ops/worker")
def api_worker(session: Session = Depends(get_db), _user=Depends(require_api_access)):
    return worker_status(session)


@router.get("/ops/live-call")
def api_live_call(
    request: Request,
    refresh: bool = Query(False),
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user=Depends(require_api_access),
):
    """Active live call monitor: status, script, and latest transcript snapshot."""
    from scalify_calling.services.live_call_monitor import live_call_monitor, refresh_and_monitor

    if refresh:
        return refresh_and_monitor(
            request.app.state.session_factory,
            settings,
            request.app.state.gateway,
            session,
        )
    return live_call_monitor(session, settings)


@router.get("/auth/me")
def api_me(user: UserAccount | None = Depends(optional_user), settings: Settings = Depends(get_settings)):
    if user is None:
        if settings.require_auth_for_api:
            raise HTTPException(status_code=401, detail="Authentication required.")
        return {"authenticated": False, "user": None, "auth_required": False}
    return {
        "authenticated": True,
        "auth_required": settings.require_auth_for_api,
        "user": {
            "id": user.id,
            "username": user.username,
            "role": user.role,
            "available": user.available,
            "working_hours_start": user.working_hours_start,
            "working_hours_end": user.working_hours_end,
            "timezone_name": user.timezone_name,
        },
    }


@router.post("/auth/logout")
def api_logout(request: Request, session: Session = Depends(get_db)):
    token = request.headers.get("X-Session-Token") or request.cookies.get("scalify_session")
    logout(session, token)
    return {"ok": True}


@router.patch("/auth/me")
def api_patch_me(
    body: dict,
    session: Session = Depends(get_db),
    user: UserAccount | None = Depends(optional_user),
    settings: Settings = Depends(get_settings),
):
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    updated = update_availability(session, user, body)
    return {
        "id": updated.id,
        "username": updated.username,
        "available": updated.available,
        "working_hours_start": updated.working_hours_start,
        "working_hours_end": updated.working_hours_end,
        "timezone_name": updated.timezone_name,
    }


@router.get("/search/leads")
def api_search_leads(
    q: str = "",
    status: str = "",
    service: str = "",
    source: str = "",
    dnc: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user=Depends(require_api_access),
):
    filters = {"q": q, "status": status, "service": service, "source": source, "dnc": dnc}
    leads = search_leads(session, filters)
    page_data = paginate(leads, page, page_size)
    from scalify_calling.services.live_call_status import (
        active_attempt_for_lead,
        latest_attempt_for_lead,
        map_live_status,
    )

    items = []
    for lead in page_data["items"]:
        blockers = live_call_blockers(settings, lead, session)
        payload = LeadOut.model_validate(lead).model_dump()
        payload["call_blockers"] = blockers
        attempt = active_attempt_for_lead(session, lead.id) or latest_attempt_for_lead(session, lead.id)
        payload["live_status"] = map_live_status(attempt)
        payload["live_call_id"] = attempt.id if attempt else None
        items.append(payload)
    return {**page_data, "items": items}


@router.get("/search/calls")
def api_search_calls(
    q: str = "",
    mode: str = "",
    technical_status: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    rows = search_calls(session, {"q": q, "mode": mode, "technical_status": technical_status})
    page_data = paginate(rows, page, page_size)
    items = []
    from scalify_calling.services.call_followup_status import enrich_call_attempt

    for attempt in page_data["items"]:
        payload = enrich_call_attempt(session, attempt)
        payload["lead_name"] = attempt.lead.name if attempt.lead else ""
        items.append(payload)
    return {**page_data, "items": items}


@router.post("/calls/{attempt_id}/release", response_model=ActionResultOut)
def api_release_call(attempt_id: int, confirmed: bool = True, session: Session = Depends(get_db), _user=Depends(require_api_access)):
    attempt = session.get(CallAttempt, attempt_id)
    if attempt is None:
        raise HTTPException(status_code=404, detail="Call attempt not found.")
    result = release_reviewed_attempt(session, attempt, confirmed=confirmed)
    return ActionResultOut(
        ok=result.ok,
        attempt_id=result.attempt_id,
        error_code=result.error_code,
        error_message=result.error_message,
    )


@router.get("/campaigns/{campaign_id}")
def api_get_campaign(campaign_id: int, session: Session = Depends(get_db), _user=Depends(require_api_access)):
    campaign = session.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    detail = campaign_detail(session, campaign)
    return {
        "campaign": CampaignOut.model_validate(detail["campaign"]).model_dump(),
        "leads": detail["leads"],
        "counts": detail["counts"],
    }


@router.patch("/campaigns/{campaign_id}", response_model=CampaignOut)
def api_patch_campaign(
    campaign_id: int,
    body: CampaignUpdate,
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    campaign = session.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return update_campaign(session, campaign, body.model_dump(exclude_unset=True))


@router.get("/campaigns/{campaign_id}/preflight")
def api_campaign_preflight(
    campaign_id: int,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user=Depends(require_api_access),
):
    campaign = session.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return campaign_preflight(session, settings, campaign)


@router.get("/callbacks", response_model=list[CallbackOut])
def api_list_callbacks(status: str = "", session: Session = Depends(get_db), _user=Depends(require_api_access)):
    rows = list_callbacks(session, status=status or None)
    return [CallbackOut.model_validate(serialize_callback(session, row)) for row in rows]


@router.patch("/callbacks/{callback_id}", response_model=CallbackOut)
def api_patch_callback(
    callback_id: int,
    body: CallbackUpdate,
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    row = session.get(CallbackRequest, callback_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Callback not found.")
    try:
        updated = update_callback(session, row, body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return CallbackOut.model_validate(serialize_callback(session, updated))


@router.get("/handoffs", response_model=list[HandoffOut])
def api_list_handoffs(
    needs_attention: bool | None = None,
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    return list_handoffs(session, needs_attention=needs_attention)


@router.patch("/handoffs/{handoff_id}/reviewed", response_model=HandoffOut)
def api_review_handoff(handoff_id: int, session: Session = Depends(get_db), _user=Depends(require_api_access)):
    row = session.get(HandoffSummary, handoff_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Handoff not found.")
    return mark_handoff_reviewed(session, row)


@router.patch("/experts/{expert_id}")
def api_patch_expert(
    expert_id: int,
    body: ExpertUpdate,
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    expert = session.get(Expert, expert_id)
    if expert is None:
        raise HTTPException(status_code=404, detail="Expert not found.")
    updated = update_expert(session, expert, body.model_dump(exclude_unset=True))
    return _expert_out(session, updated)


@router.get("/sms/policy")
def api_get_sms_policy(session: Session = Depends(get_db), settings: Settings = Depends(get_settings), _user=Depends(require_api_access)):
    row = get_or_create_policy(session)
    return policy_public_dict(row, settings)


@router.put("/sms/policy")
def api_put_sms_policy(
    body: dict,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user=Depends(require_api_access),
):
    row = update_policy(session, settings, body)
    return policy_public_dict(row, settings)


@router.get("/sms/messages")
def api_list_sms(session: Session = Depends(get_db), _user=Depends(require_api_access)):
    rows = list_messages(session)
    return [
        {
            "id": m.id,
            "lead_id": m.lead_id,
            "call_attempt_id": m.call_attempt_id,
            "job_id": m.job_id,
            "channel": m.channel,
            "provider": m.provider,
            "status": m.status,
            "purpose": m.purpose,
            "to_number": m.to_number,
            "body": m.body,
            "provider_message_id": m.provider_message_id,
            "error_detail": m.error_detail,
            "scheduled_for": m.scheduled_for.isoformat() if m.scheduled_for else None,
            "created_at": m.created_at.isoformat(),
            "updated_at": m.updated_at.isoformat() if m.updated_at else None,
        }
        for m in rows
    ]


@router.get("/voicemail/policy")
def api_get_voicemail_policy(session: Session = Depends(get_db), _user=Depends(require_api_access)):
    row = get_voicemail_policy(session)
    return voicemail_policy_public_dict(row)


@router.put("/voicemail/policy")
def api_put_voicemail_policy(
    body: dict,
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    try:
        row = update_voicemail_policy(session, body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return voicemail_policy_public_dict(row)


@router.get("/leads/{lead_id}/live")
def api_lead_live(
    lead_id: int,
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    from scalify_calling.services.live_call_status import lead_live_snapshot

    try:
        return lead_live_snapshot(session, lead_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/leads/{lead_id}/live/stream")
async def api_lead_live_stream(
    lead_id: int,
    request: Request,
    _user=Depends(require_api_access),
):
    """SSE stream of lead live status + transcript snapshots (server-side Retell refresh)."""
    from fastapi.responses import StreamingResponse

    from scalify_calling.services.live_event_stream import lead_live_event_stream

    last_event_id = request.headers.get("last-event-id")

    async def gen():
        async for chunk in lead_live_event_stream(
            session_factory=request.app.state.session_factory,
            settings=request.app.state.settings,
            gateway=request.app.state.gateway,
            lead_id=lead_id,
            last_event_id=last_event_id,
        ):
            if await request.is_disconnected():
                break
            yield chunk

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/ops/transfer-diagnosis")
def api_transfer_diagnosis(
    request: Request,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user=Depends(require_api_access),
):
    from scalify_calling.services.transfer_diagnosis import diagnose_transfer

    return diagnose_transfer(session, settings, gateway=request.app.state.gateway)


@router.get("/ops/operator-settings")
def api_get_operator_settings(session: Session = Depends(get_db), _user=Depends(require_api_access)):
    from scalify_calling.services.operator_settings_service import get_or_create_settings, settings_public_dict

    return settings_public_dict(get_or_create_settings(session))


@router.put("/ops/operator-settings")
def api_put_operator_settings(
    body: dict,
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    from scalify_calling.services.operator_settings_service import settings_public_dict, update_settings

    row = update_settings(session, body or {})
    return settings_public_dict(row)
