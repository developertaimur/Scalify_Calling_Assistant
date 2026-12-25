"""Dashboard aggregates and redacted readiness for the Next.js UI."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from scalify_calling.config import Settings, live_config_problems
from scalify_calling.domain.eligibility import is_suppressed, lead_call_blockers
from scalify_calling.models import (
    CallAttempt,
    CallbackRequest,
    Campaign,
    CampaignLead,
    Expert,
    HandoffSummary,
    Lead,
    MessageAttempt,
    Suppression,
    WorkerHeartbeat,
)
from scalify_calling.timeutil import as_utc, utcnow


ACTIVE_TECHNICAL = frozenset({"dispatching", "registered", "ongoing", "uncertain"})


def mask_e164(value: str) -> str:
    digits = "".join(ch for ch in (value or "") if ch.isdigit())
    if len(digits) < 4:
        return "••••" if value else ""
    return f"+{'•' * max(0, len(digits) - 4)}{digits[-4:]}"


def build_readiness(settings: Settings, session: Session) -> dict:
    problems = live_config_problems(settings)
    expert = session.scalar(select(Expert).where(Expert.active.is_(True)).order_by(Expert.id.asc()))
    issues: list[str] = list(problems)
    if expert is None:
        issues.append("No active Zoom Phone / expert transfer destination is configured.")
    if settings.calendar_provider == "stub":
        issues.append("Calendar provider is stubbed; meetings are not booked.")
    from scalify_calling.config import messaging_config_problems, sms_live_ready

    sms_problems = messaging_config_problems(settings)
    if settings.messaging_provider == "stub":
        issues.append("SMS provider is not configured; follow-ups stay disabled.")
    elif sms_problems:
        issues.append("SMS provider is not ready for live sends: " + sms_problems[0])
    return {
        "dry_run": settings.dry_run,
        "mode": "simulation" if settings.dry_run else "live_test",
        "app_env": settings.app_env,
        "retell_agent_configured": bool(settings.retell_agent_id),
        "retell_agent_id_masked": (settings.retell_agent_id[:6] + "…") if settings.retell_agent_id else "",
        "from_number_configured": bool(settings.retell_from_number),
        "from_number_masked": mask_e164(settings.retell_from_number),
        "api_key_configured": bool(settings.retell_api_key),
        "allowlist_count": len(settings.test_allowed_numbers),
        "allowed_destination_countries": list(settings.allowed_destination_countries),
        "calendar_provider": settings.calendar_provider,
        "messaging_provider": settings.messaging_provider,
        "sms_live_ready": sms_live_ready(settings),
        "sms_blockers": sms_problems,
        "sms_from_masked": mask_e164(settings.telnyx_sms_from_number),
        "sms_callback_number": settings.sms_callback_number,
        "sheets_status": "not_connected",
        "calendly_status": "deferred",
        "whatsapp_status": "deferred",
        "zoom_phone_path": "Path A — E.164/SIP transfer destination in experts table",
        "default_transfer_masked": mask_e164(expert.destination_e164) if expert else "",
        "default_transfer_saved": expert is not None,
        "retell_transfer_sync": "manual_setup_required",
        "transfer_activation": "saved_untested" if expert else "missing",
        "issues": issues,
        "live_ready": not problems and expert is not None,
    }


def worker_status(session: Session, *, stale_after_seconds: int = 30) -> dict:
    row = session.scalar(select(WorkerHeartbeat).order_by(WorkerHeartbeat.last_seen_at.desc()))
    if row is None:
        return {"status": "unknown", "worker_id": None, "last_seen_at": None, "detail": "No worker heartbeat recorded."}
    seen = as_utc(row.last_seen_at) or utcnow()
    age = (utcnow() - seen).total_seconds()
    if age <= stale_after_seconds:
        status = "ok"
    elif age <= 300:
        status = "stale"
    else:
        status = "unknown"
    return {
        "status": status,
        "worker_id": row.worker_id,
        "last_seen_at": seen.isoformat(),
        "detail": row.detail or "",
        "age_seconds": int(age),
    }


def touch_worker_heartbeat(session: Session, worker_id: str, detail: str = "") -> None:
    row = session.scalar(select(WorkerHeartbeat).where(WorkerHeartbeat.worker_id == worker_id))
    now = utcnow()
    if row is None:
        session.add(WorkerHeartbeat(worker_id=worker_id, last_seen_at=now, detail=detail[:200]))
    else:
        row.last_seen_at = now
        row.detail = detail[:200]
    session.commit()


def dashboard_bundle(session: Session, settings: Settings) -> dict:
    def count_attempts(mode: str | None = None, **filters) -> int:
        stmt = select(func.count()).select_from(CallAttempt)
        if mode:
            stmt = stmt.where(CallAttempt.mode == mode)
        for key, value in filters.items():
            stmt = stmt.where(getattr(CallAttempt, key) == value)
        return int(session.scalar(stmt) or 0)

    active = int(
        session.scalar(
            select(func.count())
            .select_from(CallAttempt)
            .where(CallAttempt.technical_status.in_(tuple(ACTIVE_TECHNICAL)))
        )
        or 0
    )
    dnc = int(session.scalar(select(func.count()).select_from(Lead).where(Lead.do_not_contact.is_(True))) or 0)
    suppressions = int(session.scalar(select(func.count()).select_from(Suppression)) or 0)
    transfers_ok = int(
        session.scalar(
            select(func.count())
            .select_from(CallAttempt)
            .where(CallAttempt.transfer_status.in_(("bridged", "ended")))
        )
        or 0
    )
    transfers_requested = int(
        session.scalar(
            select(func.count()).select_from(CallAttempt).where(CallAttempt.transfer_status == "requested")
        )
        or 0
    )
    callback_rows = int(session.scalar(select(func.count()).select_from(CallbackRequest)) or 0)
    recent = (
        session.scalars(
            select(CallAttempt)
            .options(joinedload(CallAttempt.lead))
            .order_by(CallAttempt.created_at.desc())
            .limit(8)
        )
        .unique()
        .all()
    )
    campaigns = list(
        session.scalars(select(Campaign).where(Campaign.status.in_(("running", "paused"))).order_by(Campaign.id.desc()))
    )
    handoffs_attention = list(
        session.scalars(
            select(HandoffSummary)
            .where(HandoffSummary.reviewed_at.is_(None))
            .order_by(HandoffSummary.created_at.desc())
            .limit(10)
        )
    )
    upcoming_callbacks = list(
        session.scalars(
            select(CallbackRequest)
            .where(CallbackRequest.status.in_(("requested", "reviewed", "assigned")))
            .order_by(CallbackRequest.created_at.desc())
            .limit(10)
        )
    )
    readiness = build_readiness(settings, session)
    sms_scheduled = int(
        session.scalar(
            select(func.count())
            .select_from(MessageAttempt)
            .where(MessageAttempt.status.in_(("scheduled", "pending", "queued", "sending")))
        )
        or 0
    )
    sms_failed = int(
        session.scalar(
            select(func.count()).select_from(MessageAttempt).where(MessageAttempt.status == "failed")
        )
        or 0
    )
    sms_sent_like = int(
        session.scalar(
            select(func.count())
            .select_from(MessageAttempt)
            .where(MessageAttempt.status.in_(("provider_accepted", "delivered", "simulated")))
        )
        or 0
    )
    return {
        "lead_count": int(session.scalar(select(func.count()).select_from(Lead)) or 0),
        "dnc_count": dnc,
        "suppression_count": suppressions,
        "active_calls": active,
        "simulated_attempts": count_attempts("simulation"),
        "live_attempts": count_attempts("live"),
        "simulated_interested": count_attempts("simulation", interest_outcome="interested"),
        "live_interested": count_attempts("live", interest_outcome="interested"),
        "transfers_requested": transfers_requested,
        "transfers_connected": transfers_ok,
        "callback_requests": callback_rows,
        "sms_scheduled": sms_scheduled,
        "sms_failed": sms_failed,
        "sms_sent_like": sms_sent_like,
        "cost": {"status": "unavailable", "note": "Provider-reported cost is not stored yet."},
        "active_campaigns": [
            {"id": c.id, "name": c.name, "status": c.status, "updated_at": c.updated_at.isoformat()}
            for c in campaigns
        ],
        "recent_calls": [
            {
                "id": a.id,
                "lead_name": a.lead.name if a.lead else "",
                "mode": a.mode,
                "technical_status": a.technical_status,
                "interest_outcome": a.interest_outcome,
                "transfer_status": a.transfer_status,
                "created_at": a.created_at.isoformat(),
            }
            for a in recent
        ],
        "handoffs_needing_attention": [
            {
                "id": h.id,
                "customer_name": h.customer_name,
                "service_requested": h.service_requested,
                "destination": h.destination,
                "transfer_permission": h.transfer_permission,
                "created_at": h.created_at.isoformat(),
            }
            for h in handoffs_attention
        ],
        "upcoming_callbacks": [
            {
                "id": c.id,
                "lead_id": c.lead_id,
                "preferred_window": c.preferred_window,
                "timezone_name": c.timezone_name,
                "status": c.status,
                "created_at": c.created_at.isoformat(),
            }
            for c in upcoming_callbacks
        ],
        "configuration_issues": readiness["issues"],
        "readiness": readiness,
        "worker": worker_status(session),
    }


def campaign_preflight(session: Session, settings: Settings, campaign: Campaign) -> dict:
    items = list(session.scalars(select(CampaignLead).where(CampaignLead.campaign_id == campaign.id)))
    eligible: list[dict] = []
    blocked: list[dict] = []
    for item in items:
        lead = session.get(Lead, item.lead_id)
        if lead is None:
            blocked.append({"lead_id": item.lead_id, "reasons": ["Lead missing."]})
            continue
        reasons = lead_call_blockers(session, settings, lead)
        if is_suppressed(session, lead.phone_e164):
            reasons = reasons or ["Suppressed."]
        row = {"lead_id": lead.id, "name": lead.name, "phone_e164": lead.phone_e164, "reasons": reasons}
        if reasons:
            blocked.append(row)
        else:
            eligible.append(row)
    expert = session.scalar(select(Expert).where(Expert.active.is_(True)).order_by(Expert.id.asc()))
    return {
        "campaign_id": campaign.id,
        "name": campaign.name,
        "status": campaign.status,
        "dry_run": settings.dry_run,
        "mode": "simulation" if settings.dry_run else "live_test",
        "can_start": (not settings.dry_run) and bool(settings.allowed_destination_countries) and bool(eligible),
        "start_blocked_reason": (
            "DRY_RUN is true; campaign dispatch will not place live calls. Use Simulate on a lead instead."
            if settings.dry_run
            else ("" if eligible else "No eligible leads.")
        ),
        "from_number_masked": mask_e164(settings.retell_from_number),
        "transfer_destination_masked": mask_e164(expert.destination_e164) if expert else "",
        "timezone_name": campaign.timezone_name,
        "calling_hours_start": campaign.calling_hours_start,
        "calling_hours_end": campaign.calling_hours_end,
        "daily_limit": campaign.daily_limit,
        "attempt_limit": campaign.attempt_limit,
        "eligible_count": len(eligible),
        "blocked_count": len(blocked),
        "eligible": eligible[:100],
        "blocked": blocked[:100],
    }


def paginate(items: list, page: int, page_size: int) -> dict:
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    total = len(items)
    start = (page - 1) * page_size
    slice_ = items[start : start + page_size]
    return {"items": slice_, "page": page, "page_size": page_size, "total": total}
