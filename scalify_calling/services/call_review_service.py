"""Call Review & Improvements — list, detail, analysis jobs, suggestion workflow."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from scalify_calling.adapters.analysis import analysis_configured, build_analysis_adapter
from scalify_calling.config import Settings
from scalify_calling.models import (
    CallAttempt,
    CallbackRequest,
    CallImprovementJob,
    CallImprovementSuggestion,
    CallReviewRecord,
    HandoffSummary,
    Job,
    Lead,
    UserAccount,
)
from scalify_calling.services.knowledge_pitch_service import apply_text_to_draft_section
from scalify_calling.services.transcript_redaction import parse_speaker_turns, redact_text
from scalify_calling.timeutil import utcnow


def _actor(user: UserAccount | None) -> str:
    if user is None:
        return "system"
    return user.username or f"user:{user.id}"


def _get_or_create_review(session: Session, attempt_id: int) -> CallReviewRecord:
    row = session.scalar(select(CallReviewRecord).where(CallReviewRecord.call_attempt_id == attempt_id))
    if row is not None:
        return row
    row = CallReviewRecord(
        call_attempt_id=attempt_id,
        review_status="unreviewed",
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(row)
    session.flush()
    return row


def update_review_status(
    session: Session,
    attempt_id: int,
    status: str,
    user: UserAccount | None,
    notes: str | None = None,
) -> CallReviewRecord:
    if status not in {"unreviewed", "in_review", "reviewed"}:
        raise ValueError("Invalid review status.")
    row = _get_or_create_review(session, attempt_id)
    row.review_status = status
    if notes is not None:
        row.notes = notes
    row.updated_by = _actor(user)
    row.updated_at = utcnow()
    session.flush()
    return row


def list_review_calls(
    session: Session,
    *,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    outcome: str = "",
    service: str = "",
    review_status: str = "",
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    page = max(1, page)
    page_size = min(100, max(1, page_size))
    stmt = (
        select(CallAttempt, Lead, CallReviewRecord)
        .join(Lead, Lead.id == CallAttempt.lead_id)
        .outerjoin(CallReviewRecord, CallReviewRecord.call_attempt_id == CallAttempt.id)
        .where(CallAttempt.technical_status.in_(["ended", "error", "not_connected"]))
        .order_by(CallAttempt.created_at.desc())
    )
    # Include simulated completed calls too.
    stmt = (
        select(CallAttempt, Lead, CallReviewRecord)
        .join(Lead, Lead.id == CallAttempt.lead_id)
        .outerjoin(CallReviewRecord, CallReviewRecord.call_attempt_id == CallAttempt.id)
        .where(
            (CallAttempt.mode == "simulated")
            | (CallAttempt.technical_status.in_(["ended", "error", "not_connected"]))
            | (CallAttempt.ended_at.is_not(None))
            | (CallAttempt.transcript.is_not(None))
        )
        .order_by(CallAttempt.created_at.desc())
    )
    rows = session.execute(stmt).all()
    items: list[dict[str, Any]] = []
    for attempt, lead, review in rows:
        status = review.review_status if review else "unreviewed"
        if date_from and attempt.created_at and attempt.created_at < date_from:
            continue
        if date_to and attempt.created_at and attempt.created_at > date_to:
            continue
        if outcome and attempt.interest_outcome != outcome and attempt.business_outcome != outcome:
            continue
        if service and (attempt.service_requested or lead.service_needed or "") != service:
            continue
        if review_status and status != review_status:
            continue
        items.append(
            {
                "id": attempt.id,
                "lead_id": lead.id,
                "customer_name": lead.name,
                "service": attempt.service_requested or lead.service_needed or "",
                "outcome": attempt.interest_outcome or attempt.business_outcome,
                "business_outcome": attempt.business_outcome,
                "summary": attempt.summary,
                "review_status": status,
                "prompt_version_label": attempt.prompt_version_label or "unknown",
                "created_at": attempt.created_at.isoformat() if attempt.created_at else None,
                "mode": attempt.mode,
                "is_demo": attempt.mode == "simulated",
            }
        )
    total = len(items)
    start = (page - 1) * page_size
    page_items = items[start : start + page_size]
    return {"items": page_items, "total": total, "page": page, "page_size": page_size}


def call_review_detail(session: Session, attempt_id: int, settings: Settings) -> dict[str, Any] | None:
    attempt = session.get(CallAttempt, attempt_id)
    if attempt is None:
        return None
    lead = session.get(Lead, attempt.lead_id)
    review = _get_or_create_review(session, attempt_id)
    turns = parse_speaker_turns(attempt.transcript, attempt.transcript_object_json)
    callback = session.scalar(
        select(CallbackRequest)
        .where(CallbackRequest.call_attempt_id == attempt_id)
        .order_by(CallbackRequest.id.desc())
    )
    handoff = session.scalar(
        select(HandoffSummary)
        .where(HandoffSummary.call_attempt_id == attempt_id)
        .order_by(HandoffSummary.id.desc())
    )
    jobs = session.scalars(
        select(CallImprovementJob)
        .where(CallImprovementJob.call_attempt_id == attempt_id)
        .order_by(CallImprovementJob.id.desc())
    ).all()
    suggestions = session.scalars(
        select(CallImprovementSuggestion)
        .where(CallImprovementSuggestion.call_attempt_id == attempt_id)
        .order_by(CallImprovementSuggestion.id.desc())
    ).all()
    recording_authorized = bool(attempt.recording_url) and attempt.mode == "live"
    return {
        "id": attempt.id,
        "customer_name": lead.name if lead else "",
        "customer_phone_masked": _mask_phone(lead.phone_e164 if lead else ""),
        "service": attempt.service_requested or (lead.service_needed if lead else ""),
        "outcome": attempt.interest_outcome,
        "business_outcome": attempt.business_outcome,
        "summary": attempt.summary,
        "transcript": attempt.transcript,
        "transcript_turns": turns,
        "recording_url": attempt.recording_url if recording_authorized else "",
        "recording_available": recording_authorized,
        "callback": None
        if callback is None
        else {
            "id": callback.id,
            "preferred_window": callback.preferred_window,
            "preferred_at": callback.preferred_at.isoformat() if callback.preferred_at else None,
            "timezone_name": callback.timezone_name,
            "status": callback.status,
            "service_requested": callback.service_requested,
        },
        "handoff": None
        if handoff is None
        else {
            "id": handoff.id,
            "service_requested": getattr(handoff, "service_requested", ""),
            "main_need": getattr(handoff, "main_need", getattr(handoff, "main_requirement", "")),
            "transfer_permission": getattr(handoff, "transfer_permission", None),
        },
        "prompt_version_label": attempt.prompt_version_label or "unknown",
        "knowledge_pitch_version_id": attempt.knowledge_pitch_version_id,
        "retell_agent_version": attempt.retell_agent_version or "",
        "review_status": review.review_status,
        "review_notes": review.notes,
        "analysis_configured": analysis_configured(settings),
        "analysis_provider": settings.analysis_provider,
        "jobs": [_job_dict(j) for j in jobs],
        "suggestions": [_suggestion_dict(s) for s in suggestions],
        "is_demo": attempt.mode == "simulated",
        "mode": attempt.mode,
        "created_at": attempt.created_at.isoformat() if attempt.created_at else None,
        "feature_label": "Call Review & Improvements (prompt/knowledge coaching — not model fine-tuning)",
    }


def _mask_phone(phone: str) -> str:
    if not phone or len(phone) < 4:
        return ""
    return phone[:2] + "••••••" + phone[-4:]


def _job_dict(job: CallImprovementJob) -> dict[str, Any]:
    return {
        "id": job.id,
        "status": job.status,
        "provider": job.provider,
        "error_safe": job.error_safe,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


def _suggestion_dict(row: CallImprovementSuggestion) -> dict[str, Any]:
    return {
        "id": row.id,
        "job_id": row.job_id,
        "category": row.category,
        "evidence_quote": row.evidence_quote,
        "evidence_timestamp": row.evidence_timestamp,
        "timing_available": row.timing_available,
        "improvement": row.improvement,
        "suggested_replacement": row.suggested_replacement,
        "edited_replacement": row.edited_replacement or row.suggested_replacement,
        "explanation": row.explanation,
        "knowledge_section": row.knowledge_section,
        "status": row.status,
        "conflict_flag": row.conflict_flag,
        "conflict_detail": row.conflict_detail,
        "reviewed_by": row.reviewed_by,
        "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
        "applied_by": row.applied_by,
        "applied_at": row.applied_at.isoformat() if row.applied_at else None,
    }


def enqueue_analysis(
    session: Session,
    settings: Settings,
    attempt_id: int,
    user: UserAccount | None,
) -> dict[str, Any]:
    attempt = session.get(CallAttempt, attempt_id)
    if attempt is None:
        raise ValueError("Call not found.")
    if not (attempt.transcript or "").strip():
        raise ValueError("No transcript available to analyze.")

    active = session.scalar(
        select(CallImprovementJob).where(
            CallImprovementJob.call_attempt_id == attempt_id,
            CallImprovementJob.status.in_(("queued", "running")),
        )
    )
    if active is not None:
        return {"ok": False, "duplicate": True, "job": _job_dict(active), "error": "Analysis already in progress."}

    if not analysis_configured(settings):
        job = CallImprovementJob(
            call_attempt_id=attempt_id,
            status="not_configured",
            idempotency_key=f"analyze:{attempt_id}:{int(utcnow().timestamp())}",
            provider=settings.analysis_provider or "none",
            error_safe="Analysis provider not configured",
            created_by=_actor(user),
            created_at=utcnow(),
            finished_at=utcnow(),
        )
        session.add(job)
        session.flush()
        return {"ok": False, "job": _job_dict(job), "error": "Analysis provider not configured"}

    key = f"analyze:{attempt_id}:pending"
    # Reuse stable key while queued/running; new key after completion via timestamp on create.
    existing_key = session.scalar(select(CallImprovementJob).where(CallImprovementJob.idempotency_key == key))
    if existing_key and existing_key.status in {"queued", "running"}:
        return {"ok": False, "duplicate": True, "job": _job_dict(existing_key), "error": "Analysis already in progress."}

    job = CallImprovementJob(
        call_attempt_id=attempt_id,
        status="queued",
        idempotency_key=key,
        provider=settings.analysis_provider,
        created_by=_actor(user),
        created_at=utcnow(),
    )
    session.add(job)
    session.flush()
    worker_job = Job(
        job_type="call_improvement_analysis",
        call_attempt_id=attempt_id,
        run_at=utcnow(),
        state="pending",
        idempotency_key=f"job:analyze:{job.id}",
        payload_json=json.dumps({"improvement_job_id": job.id}),
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(worker_job)
    session.flush()
    return {"ok": True, "job": _job_dict(job), "duplicate": False}


def process_analysis_job(session: Session, settings: Settings, improvement_job_id: int) -> None:
    job = session.get(CallImprovementJob, improvement_job_id)
    if job is None:
        return
    if job.status not in {"queued", "running"}:
        return
    job.status = "running"
    job.started_at = utcnow()
    session.flush()

    attempt = session.get(CallAttempt, job.call_attempt_id)
    if attempt is None or not (attempt.transcript or "").strip():
        job.status = "failed"
        job.error_safe = "Transcript missing"
        job.finished_at = utcnow()
        session.flush()
        return

    turns = parse_speaker_turns(attempt.transcript, attempt.transcript_object_json)
    timing_available = any(t.get("timing_available") for t in turns)
    redacted = redact_text(attempt.transcript or "")
    adapter = build_analysis_adapter(settings)
    outcome = adapter.analyze(
        redacted_transcript=redacted,
        call_context={
            "outcome": attempt.interest_outcome,
            "service": attempt.service_requested,
            "summary": attempt.summary or "",
            "timing_available": timing_available,
        },
    )
    job.provider = outcome.provider
    if not outcome.ok:
        job.status = "failed" if outcome.error_safe != "Analysis provider not configured" else "not_configured"
        job.error_safe = outcome.error_safe[:500]
        job.finished_at = utcnow()
        # Release idempotency key so retry is possible.
        job.idempotency_key = f"analyze:{job.call_attempt_id}:done:{job.id}"
        session.flush()
        return

    # Flag conflicting suggestions that target the same section with different replacements.
    by_section: dict[str, list[dict[str, Any]]] = {}
    for item in outcome.suggestions:
        by_section.setdefault(item["knowledge_section"], []).append(item)
    conflict_sections = {section for section, items in by_section.items() if len(items) > 1}

    for item in outcome.suggestions:
        conflict = item["knowledge_section"] in conflict_sections
        session.add(
            CallImprovementSuggestion(
                job_id=job.id,
                call_attempt_id=job.call_attempt_id,
                category=item["category"],
                evidence_quote=item["evidence_quote"],
                evidence_timestamp=item.get("evidence_timestamp") or "",
                timing_available=bool(item.get("timing_available")) and timing_available,
                improvement=item["improvement"],
                suggested_replacement=item["suggested_replacement"],
                edited_replacement=item["suggested_replacement"],
                explanation=item["explanation"],
                knowledge_section=item["knowledge_section"],
                status="pending",
                conflict_flag=conflict,
                conflict_detail="Multiple suggestions target this knowledge section." if conflict else "",
                created_at=utcnow(),
            )
        )
    job.status = "succeeded"
    job.error_safe = ""
    job.finished_at = utcnow()
    job.idempotency_key = f"analyze:{job.call_attempt_id}:done:{job.id}"
    session.flush()


def set_suggestion_status(
    session: Session,
    suggestion_id: int,
    status: str,
    user: UserAccount | None,
    *,
    edited_replacement: str | None = None,
) -> CallImprovementSuggestion:
    row = session.get(CallImprovementSuggestion, suggestion_id)
    if row is None:
        raise ValueError("Suggestion not found.")
    if status not in {"approved", "rejected", "pending"}:
        raise ValueError("Invalid suggestion status.")
    if row.status == "applied":
        raise ValueError("Suggestion already applied to draft.")
    if edited_replacement is not None:
        row.edited_replacement = edited_replacement
    row.status = status
    row.reviewed_by = _actor(user)
    row.reviewed_at = utcnow()
    session.flush()
    return row


def apply_suggestion_to_draft(
    session: Session,
    suggestion_id: int,
    user: UserAccount | None,
) -> dict[str, Any]:
    row = session.get(CallImprovementSuggestion, suggestion_id)
    if row is None:
        raise ValueError("Suggestion not found.")
    if row.status != "approved":
        raise ValueError("Only approved suggestions can be applied to a draft.")
    if row.conflict_flag:
        raise ValueError("Resolve conflicting suggestions before applying.")
    replacement = (row.edited_replacement or row.suggested_replacement).strip()
    if not replacement:
        raise ValueError("Replacement text is empty.")
    apply_text_to_draft_section(
        session,
        section=row.knowledge_section,
        replacement=replacement,
        user=user,
    )
    row.status = "applied"
    row.applied_by = _actor(user)
    row.applied_at = utcnow()
    session.flush()
    return {
        "ok": True,
        "suggestion": _suggestion_dict(row),
        "note": "Applied to Knowledge & Pitch draft only. Publishing to Retell remains a separate action.",
    }
