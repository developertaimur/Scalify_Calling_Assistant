"""REST API used by tests, OpenAPI docs, and the later dashboard."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from scalify_calling.call_service import (
    initiate_live_call,
    new_client_token,
    end_live_attempt,
    end_live_attempt_for_lead,
    reconcile_attempt,
    refresh_attempt,
    simulate_call,
)
from scalify_calling.config import Settings
from scalify_calling.csv_import import (
    batch_mapping,
    commit_import,
    csv_headers,
    parse_mapping,
    preview_import,
    read_csv_text,
    sanitize_filename,
    suggest_mapping,
)
from scalify_calling.db import sqlite_status
from scalify_calling.deps import get_db, get_gateway, get_settings, require_api_access
from scalify_calling.lead_service import (
    LeadValidationError,
    create_lead,
    parse_country,
    parse_permission,
    parse_permission_date,
    parse_service,
    update_lead,
)
from scalify_calling.models import (
    Appointment,
    CallAttempt,
    Campaign,
    Expert,
    HandoffSummary,
    ImportBatch,
    Lead,
)
from scalify_calling.services.call_followup_status import enrich_call_attempt
from scalify_calling.phones import PhoneError, normalize_phone
from scalify_calling.schemas.appointments import (
    AppointmentOut,
    AvailabilityQuery,
    BookAppointmentIn,
    CallbackCreate,
    CallbackOut,
    SlotOut,
)
from scalify_calling.schemas.calls import (
    ActionResultOut,
    CallAttemptOut,
    LiveCallIn,
    SimulateCallIn,
    TransferOutcomeIn,
)
from scalify_calling.schemas.campaigns import CampaignActionOut, CampaignCreate, CampaignOut
from scalify_calling.schemas.common import HealthOut, MessageOut
from scalify_calling.schemas.handoff import ExpertCreate, ExpertOut, HandoffCreate, HandoffOut
from scalify_calling.schemas.leads import LeadCreate, LeadOut, LeadUpdate, SuppressionCreate, SuppressionOut
from scalify_calling.services.appointment_service import book_appointment, create_callback, list_availability
from scalify_calling.services.auth_service import login
from scalify_calling.services.campaign_service import (
    create_campaign,
    pause_campaign,
    resume_campaign,
    start_campaign,
    stop_campaign,
)
from scalify_calling.domain.knowledge import (
    knowledge_is_placeholder,
    load_approved_knowledge_text,
    prompt_variable_names,
    service_sections,
)
from scalify_calling.services.handoff_service import (
    create_expert,
    handoff_transfer_guidance,
    record_transfer_outcome,
    save_handoff,
)
from scalify_calling.services.suppression_service import create_suppression_from_phone, list_suppressions
from scalify_calling.timeutil import utcnow, validate_timezone

router = APIRouter(prefix="/api/v1")


@router.get("/health", response_model=HealthOut)
def api_health(request: Request) -> HealthOut:
    status = sqlite_status(request.app.state.engine)
    settings: Settings = request.app.state.settings
    ok = status["foreign_keys"] == 1 and status["journal_mode"] == "wal"
    return HealthOut(
        status="ok" if ok else "degraded",
        dry_run=settings.dry_run,
        mode="simulation" if settings.dry_run else "live_test",
        alembic_version=str(status.get("alembic_version") or "") or None,
    )


@router.get("/glm-live/readiness")
async def api_glm_live_readiness(request: Request, probe: bool = False):
    """Optional GLM Custom LLM test readiness. Does not place Retell calls."""
    from scalify_calling.adapters.glm_live import probe_glm_latency
    from scalify_calling.api.custom_llm_ws import glm_readiness_payload

    settings: Settings = request.app.state.settings
    probe_payload = None
    if probe and settings.glm_live_enabled and settings.glm_api_key:
        result = await probe_glm_latency(settings)
        probe_payload = {
            "ok": result.ok,
            "model": result.model,
            "latency_ms": result.latency_ms,
            "error_safe": result.error_safe,
            "live_retell_proven": False,
        }
    return glm_readiness_payload(settings, probe=probe_payload)


@router.post("/auth/login")
def api_login(
    username: str = Form(...),
    password: str = Form(...),
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    row = login(session, settings, username, password)
    if row is None:
        raise HTTPException(status_code=401, detail="Invalid credentials.")
    return {"token": row.token, "expires_at": row.expires_at.isoformat()}


def _lead_payload(body: LeadCreate | LeadUpdate, *, partial: bool) -> dict:
    try:
        raw = body.model_dump(exclude_unset=partial)
        if not partial:
            if not raw.get("name"):
                raise ValueError("Customer name is required.")
            if not raw.get("phone"):
                raise PhoneError("required", "A phone number is required.")
        data: dict = {}
        if "name" in raw:
            data["name"] = raw["name"]
        if "phone" in raw:
            parsed = normalize_phone(raw["phone"], raw.get("parse_country"))
            data["phone_e164"] = parsed.e164
            data["phone_input"] = parsed.input_value
            data["phone_region"] = parsed.region
        simple = (
            "company",
            "notes",
            "permission_source",
            "inquiry_confirmed",
            "do_not_contact",
            "status",
            "example_record",
            "source",
            "stable_external_id",
            "email",
            "website",
            "permission_date",
        )
        for field in simple:
            if field in raw:
                data[field] = raw[field]
            elif not partial and field in LeadCreate.model_fields:
                data[field] = LeadCreate.model_fields[field].default
        if "service_needed" in raw or not partial:
            data["service_needed"] = parse_service(raw.get("service_needed") or "")
        if "contact_permission" in raw or not partial:
            data["contact_permission"] = parse_permission(raw.get("contact_permission") or "unknown")
        if "country" in raw or not partial:
            data["country"] = parse_country(raw.get("country"))
        if "timezone_name" in raw or not partial:
            data["timezone_name"] = validate_timezone(raw.get("timezone_name"))
        if data.get("do_not_contact"):
            data["status"] = "do_not_contact"
        return data
    except (PhoneError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(getattr(exc, "message", None) or exc)) from exc


@router.get("/leads", response_model=list[LeadOut])
def api_list_leads(
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    return list(session.scalars(select(Lead).order_by(Lead.id.desc()).limit(200)))


@router.post("/leads", response_model=LeadOut, status_code=201)
def api_create_lead(
    body: LeadCreate,
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    try:
        lead = create_lead(session, _lead_payload(body, partial=False))
    except LeadValidationError as exc:
        raise HTTPException(status_code=400, detail="; ".join(exc.errors)) from exc
    return lead


@router.get("/leads/{lead_id}", response_model=LeadOut)
def api_get_lead(
    lead_id: int,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user=Depends(require_api_access),
):
    from scalify_calling.call_service import live_call_blockers
    from scalify_calling.services.live_call_status import (
        active_attempt_for_lead,
        latest_attempt_for_lead,
        map_live_status,
    )

    lead = session.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found.")
    payload = LeadOut.model_validate(lead).model_dump()
    payload["call_blockers"] = live_call_blockers(settings, lead, session)
    attempt = active_attempt_for_lead(session, lead.id) or latest_attempt_for_lead(session, lead.id)
    payload["live_status"] = map_live_status(attempt)
    payload["live_call_id"] = attempt.id if attempt else None
    return payload


@router.patch("/leads/{lead_id}", response_model=LeadOut)
def api_patch_lead(
    lead_id: int,
    body: LeadUpdate,
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    lead = session.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found.")
    try:
        update_lead(session, lead, _lead_payload(body, partial=True))
    except LeadValidationError as exc:
        raise HTTPException(status_code=400, detail="; ".join(exc.errors)) from exc
    return lead


@router.get("/suppressions", response_model=list[SuppressionOut])
def api_list_suppressions(session: Session = Depends(get_db), _user=Depends(require_api_access)):
    return list_suppressions(session)


@router.post("/suppressions", response_model=SuppressionOut, status_code=201)
def api_create_suppression(
    body: SuppressionCreate,
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    try:
        row = create_suppression_from_phone(
            session,
            phone=body.phone,
            parse_country=body.parse_country,
            reason=body.reason,
            source=body.source,
            notes=body.notes,
        )
        session.commit()
    except PhoneError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    return row


@router.post("/leads/{lead_id}/simulate", response_model=ActionResultOut)
def api_simulate(
    lead_id: int,
    body: SimulateCallIn,
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    lead = session.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found.")
    result = simulate_call(session, lead, body.scenario, body.client_token)
    return ActionResultOut(
        ok=result.ok,
        attempt_id=result.attempt_id,
        error_code=result.error_code,
        error_message=result.error_message,
        duplicate=result.duplicate,
    )


@router.post("/leads/{lead_id}/call", response_model=ActionResultOut)
def api_live_call(
    lead_id: int,
    body: LiveCallIn,
    request: Request,
    _user=Depends(require_api_access),
):
    try:
        result = initiate_live_call(
            session_factory=request.app.state.session_factory,
            settings=request.app.state.settings,
            gateway=request.app.state.gateway,
            lead_id=lead_id,
            client_token=body.client_token,
            confirm_paid=body.confirm_paid,
            use_glm_test=bool(body.use_glm_test),
        )
    except Exception as exc:
        return ActionResultOut(
            ok=False,
            attempt_id=None,
            error_code="provider_error",
            error_message=f"Live call failed unexpectedly ({exc.__class__.__name__}). Try lead #1, not the Retell from-number.",
            duplicate=False,
        )
    return ActionResultOut(
        ok=result.ok,
        attempt_id=result.attempt_id,
        error_code=result.error_code,
        error_message=result.error_message,
        duplicate=result.duplicate,
    )


@router.get("/calls", response_model=list[CallAttemptOut])
def api_list_calls(
    mode: str | None = None,
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    statement = select(CallAttempt).order_by(CallAttempt.id.desc()).limit(200)
    if mode in {"simulation", "live"}:
        statement = statement.where(CallAttempt.mode == mode)
    return [enrich_call_attempt(session, row) for row in session.scalars(statement)]


@router.get("/calls/{attempt_id}", response_model=CallAttemptOut)
def api_get_call(attempt_id: int, session: Session = Depends(get_db), _user=Depends(require_api_access)):
    attempt = session.get(CallAttempt, attempt_id)
    if attempt is None:
        raise HTTPException(status_code=404, detail="Call not found.")
    return enrich_call_attempt(session, attempt)


@router.post("/calls/{attempt_id}/refresh", response_model=ActionResultOut)
def api_refresh_call(attempt_id: int, request: Request, _user=Depends(require_api_access)):
    result = refresh_attempt(
        session_factory=request.app.state.session_factory,
        settings=request.app.state.settings,
        gateway=request.app.state.gateway,
        attempt_id=attempt_id,
    )
    return ActionResultOut(ok=result.ok, attempt_id=result.attempt_id, error_code=result.error_code, error_message=result.error_message)


@router.post("/calls/{attempt_id}/reconcile", response_model=ActionResultOut)
def api_reconcile_call(attempt_id: int, request: Request, _user=Depends(require_api_access)):
    result = reconcile_attempt(
        session_factory=request.app.state.session_factory,
        settings=request.app.state.settings,
        gateway=request.app.state.gateway,
        attempt_id=attempt_id,
    )
    return ActionResultOut(ok=result.ok, attempt_id=result.attempt_id, error_code=result.error_code, error_message=result.error_message)


@router.post("/calls/{attempt_id}/end", response_model=ActionResultOut)
def api_end_call(attempt_id: int, request: Request, _user=Depends(require_api_access)):
    """Stop an in-progress Retell call, or release an uncertain attempt with no call id."""
    result = end_live_attempt(
        session_factory=request.app.state.session_factory,
        settings=request.app.state.settings,
        gateway=request.app.state.gateway,
        attempt_id=attempt_id,
    )
    if not result.ok and result.error_code in {"missing", "state"}:
        raise HTTPException(status_code=400, detail=result.error_message or "Cannot end this call.")
    return ActionResultOut(
        ok=result.ok,
        attempt_id=result.attempt_id,
        error_code=result.error_code,
        error_message=result.error_message,
    )


@router.post("/leads/{lead_id}/end-call", response_model=ActionResultOut)
def api_end_lead_call(lead_id: int, request: Request, _user=Depends(require_api_access)):
    result = end_live_attempt_for_lead(
        session_factory=request.app.state.session_factory,
        settings=request.app.state.settings,
        gateway=request.app.state.gateway,
        lead_id=lead_id,
    )
    if not result.ok and result.error_code in {"missing", "state"}:
        raise HTTPException(status_code=400, detail=result.error_message or "No call to end.")
    return ActionResultOut(
        ok=result.ok,
        attempt_id=result.attempt_id,
        error_code=result.error_code,
        error_message=result.error_message,
    )


@router.post("/imports/upload")
async def api_import_upload(
    request: Request,
    file: UploadFile = File(...),
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user=Depends(require_api_access),
):
    filename = sanitize_filename(file.filename or "")
    if not filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Upload a .csv file.")
    payload = await file.read(settings.max_upload_bytes + 1)
    if len(payload) > settings.max_upload_bytes:
        raise HTTPException(status_code=400, detail="The CSV is larger than 1 MB.")
    try:
        text = read_csv_text(payload)
        headers = csv_headers(text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    token = uuid.uuid4().hex
    path = (settings.data_dir / "uploads" / f"{token}.csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    session.add(
        ImportBatch(
            token=token,
            original_name=filename,
            mapping_json=json.dumps(suggest_mapping(headers)),
            status="uploaded",
            created_at=utcnow(),
        )
    )
    session.commit()
    return {"token": token, "headers": headers, "suggested_mapping": suggest_mapping(headers)}


@router.post("/imports/{token}/preview")
def api_import_preview(
    token: str,
    request: Request,
    default_region: str = Form(""),
    mapping_json: str = Form(...),
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user=Depends(require_api_access),
):
    batch = session.scalar(select(ImportBatch).where(ImportBatch.token == token))
    if batch is None:
        raise HTTPException(status_code=404, detail="Import not found.")
    path = settings.data_dir / "uploads" / f"{token}.csv"
    text = read_csv_text(path.read_bytes())
    mapping = json.loads(mapping_json)
    batch.mapping_json = json.dumps(mapping)
    batch.default_region = default_region.upper()
    batch.status = "mapped"
    session.commit()
    preview = preview_import(
        session,
        text,
        mapping,
        batch.default_region,
        force_example=batch.force_example,
        max_rows=settings.max_csv_rows,
    )
    return {
        "valid_count": preview.valid_count,
        "error_count": preview.error_count,
        "file_errors": preview.file_errors,
        "rows": [
            {
                "line_number": row.line_number,
                "phone_e164": row.phone_e164,
                "errors": row.errors,
                "duplicate": row.duplicate,
                "existing_lead_id": row.existing_lead_id,
            }
            for row in preview.rows
        ],
    }


@router.post("/imports/{token}/commit")
def api_import_commit(
    token: str,
    duplicate_policy: str = Form(...),
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user=Depends(require_api_access),
):
    batch = session.scalar(select(ImportBatch).where(ImportBatch.token == token))
    if batch is None:
        raise HTTPException(status_code=404, detail="Import not found.")
    path = settings.data_dir / "uploads" / f"{token}.csv"
    text = read_csv_text(path.read_bytes())
    mapping = batch_mapping(batch)
    preview = preview_import(
        session,
        text,
        mapping,
        batch.default_region,
        force_example=batch.force_example,
        max_rows=settings.max_csv_rows,
    )
    try:
        counts = commit_import(
            session,
            preview,
            duplicate_policy,
            mapping,
            force_example=batch.force_example,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    batch.status = "imported"
    session.commit()
    path.unlink(missing_ok=True)
    return counts


@router.post("/experts", response_model=ExpertOut, status_code=201)
def api_create_expert(body: ExpertCreate, session: Session = Depends(get_db), _user=Depends(require_api_access)):
    from scalify_calling.services.handoff_service import expert_service_codes

    expert = create_expert(
        session,
        title=body.title,
        display_name=body.display_name,
        destination_e164=body.destination_e164,
        destination_kind=body.destination_kind,
        notes=body.notes,
        service_codes=body.service_codes,
    )
    out = ExpertOut.model_validate(expert)
    return out.model_copy(update={"service_codes": expert_service_codes(session, expert.id)})


@router.get("/experts", response_model=list[ExpertOut])
def api_list_experts(session: Session = Depends(get_db), _user=Depends(require_api_access)):
    from scalify_calling.services.handoff_service import expert_service_codes

    rows = list(session.scalars(select(Expert).order_by(Expert.id.desc())))
    return [
        ExpertOut.model_validate(row).model_copy(update={"service_codes": expert_service_codes(session, row.id)})
        for row in rows
    ]


@router.post("/handoffs", response_model=HandoffOut, status_code=201)
def api_create_handoff(body: HandoffCreate, session: Session = Depends(get_db), _user=Depends(require_api_access)):
    return save_handoff(session, body.model_dump())


@router.get("/handoffs/{handoff_id}", response_model=HandoffOut)
def api_get_handoff(handoff_id: int, session: Session = Depends(get_db), _user=Depends(require_api_access)):
    row = session.get(HandoffSummary, handoff_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Handoff not found.")
    return row


@router.get("/handoffs/{handoff_id}/transfer-guidance")
def api_handoff_transfer_guidance(
    handoff_id: int,
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    row = session.get(HandoffSummary, handoff_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Handoff not found.")
    return handoff_transfer_guidance(row)


@router.post("/calls/{attempt_id}/transfer-outcome", response_model=CallAttemptOut)
def api_transfer_outcome(
    attempt_id: int,
    body: TransferOutcomeIn,
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    attempt = session.get(CallAttempt, attempt_id)
    if attempt is None:
        raise HTTPException(status_code=404, detail="Call attempt not found.")
    try:
        return record_transfer_outcome(
            session,
            attempt,
            outcome=body.outcome,
            destination=body.destination,
            detail=body.detail,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/knowledge/status")
def api_knowledge_status(_user=Depends(require_api_access)):
    return {
        "source_file": "docs/APPROVED_KNOWLEDGE.md",
        "prompt_draft_file": "docs/RETELL_PROMPT_DRAFT.md",
        "tuning_checklist_file": "docs/RETELL_TUNING_CHECKLIST.md",
        "placeholder": knowledge_is_placeholder(),
        "prompt_variables": prompt_variable_names(),
        "services": service_sections(),
        "char_count": len(load_approved_knowledge_text()),
        "note": "Cursor markdown does not configure Retell automatically. Paste approved copy into Retell after review.",
    }


@router.post("/callbacks", response_model=CallbackOut, status_code=201)
def api_create_callback(body: CallbackCreate, session: Session = Depends(get_db), _user=Depends(require_api_access)):
    from scalify_calling.services.appointment_service import serialize_callback

    try:
        row = create_callback(
            session,
            lead_id=body.lead_id,
            preferred_window=body.preferred_window,
            timezone_name=body.timezone_name,
            call_attempt_id=body.call_attempt_id,
            preferred_at=body.preferred_at,
            service_requested=body.service_requested,
            main_requirement=body.main_requirement,
            conversation_summary=body.conversation_summary,
            idempotency_key=body.idempotency_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return CallbackOut.model_validate(serialize_callback(session, row))


@router.post("/appointments/availability", response_model=list[SlotOut])
def api_availability(
    body: AvailabilityQuery,
    settings: Settings = Depends(get_settings),
    _user=Depends(require_api_access),
):
    try:
        return list_availability(settings, timezone_name=body.timezone_name, days=body.days)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/appointments", response_model=AppointmentOut, status_code=201)
def api_book(
    body: BookAppointmentIn,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user=Depends(require_api_access),
):
    try:
        return book_appointment(session, settings, body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/appointments/{appointment_id}", response_model=AppointmentOut)
def api_get_appointment(
    appointment_id: int,
    session: Session = Depends(get_db),
    _user=Depends(require_api_access),
):
    row = session.get(Appointment, appointment_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Appointment not found.")
    return row


@router.post("/campaigns", response_model=CampaignOut, status_code=201)
def api_create_campaign(body: CampaignCreate, session: Session = Depends(get_db), _user=Depends(require_api_access)):
    return create_campaign(session, body.model_dump())


@router.get("/campaigns", response_model=list[CampaignOut])
def api_list_campaigns(session: Session = Depends(get_db), _user=Depends(require_api_access)):
    return list(session.scalars(select(Campaign).order_by(Campaign.id.desc())))


@router.post("/campaigns/{campaign_id}/start", response_model=CampaignActionOut)
def api_start_campaign(
    campaign_id: int,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user=Depends(require_api_access),
):
    campaign = session.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    message = start_campaign(session, campaign, settings)
    return CampaignActionOut(ok=campaign.status == "running", status=campaign.status, message=message)


@router.post("/campaigns/{campaign_id}/pause", response_model=CampaignActionOut)
def api_pause_campaign(campaign_id: int, session: Session = Depends(get_db), _user=Depends(require_api_access)):
    campaign = session.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    message = pause_campaign(session, campaign)
    return CampaignActionOut(ok=campaign.status == "paused", status=campaign.status, message=message)


@router.post("/campaigns/{campaign_id}/resume", response_model=CampaignActionOut)
def api_resume_campaign(
    campaign_id: int,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user=Depends(require_api_access),
):
    campaign = session.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    message = resume_campaign(session, campaign, settings)
    return CampaignActionOut(ok=campaign.status == "running", status=campaign.status, message=message)


@router.post("/campaigns/{campaign_id}/stop", response_model=CampaignActionOut)
def api_stop_campaign(campaign_id: int, session: Session = Depends(get_db), _user=Depends(require_api_access)):
    campaign = session.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    message = stop_campaign(session, campaign)
    return CampaignActionOut(ok=campaign.status == "stopped", status=campaign.status, message=message)


@router.post("/sheets/preview", response_model=MessageOut)
def api_sheets_preview(_user=Depends(require_api_access)):
    from scalify_calling.adapters.sheets import get_sheets_adapter

    try:
        get_sheets_adapter().preview("unused", "Sheet1!A:Z")
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    return MessageOut(message="ok")


@router.get("/client-token")
def api_client_token(_user=Depends(require_api_access)):
    return {"client_token": new_client_token()}
