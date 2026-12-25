from __future__ import annotations

import json
import uuid
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from scalify_calling.domain.eligibility import is_suppressed, lead_call_blockers
from scalify_calling.models import Campaign, CampaignLead, Job, Lead
from scalify_calling.timeutil import utcnow, validate_timezone, within_local_hours


def create_campaign(session: Session, data: dict) -> Campaign:
    tz = validate_timezone(data.get("timezone_name") or "America/New_York")
    campaign = Campaign(
        name=data["name"],
        status="draft",
        service_filter=data.get("service_filter") or "",
        timezone_name=tz or "America/New_York",
        calling_hours_start=int(data.get("calling_hours_start") or 9),
        calling_hours_end=int(data.get("calling_hours_end") or 17),
        daily_limit=int(data.get("daily_limit") or 50),
        concurrency_limit=int(data.get("concurrency_limit") or 1),
        attempt_limit=int(data.get("attempt_limit") or 1),
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(campaign)
    session.flush()
    for lead_id in data.get("lead_ids") or []:
        session.add(
            CampaignLead(
                campaign_id=campaign.id,
                lead_id=int(lead_id),
                state="queued",
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
    session.commit()
    return campaign


def update_campaign(session: Session, campaign: Campaign, data: dict) -> Campaign:
    for key in (
        "name",
        "service_filter",
        "timezone_name",
        "calling_hours_start",
        "calling_hours_end",
        "daily_limit",
        "concurrency_limit",
        "attempt_limit",
    ):
        if key in data and data[key] is not None:
            if key == "timezone_name":
                setattr(campaign, key, validate_timezone(str(data[key])) or campaign.timezone_name)
            else:
                setattr(campaign, key, data[key])
    for lead_id in data.get("add_lead_ids") or []:
        existing = session.scalar(
            select(CampaignLead).where(
                CampaignLead.campaign_id == campaign.id,
                CampaignLead.lead_id == int(lead_id),
            )
        )
        if existing is None:
            session.add(
                CampaignLead(
                    campaign_id=campaign.id,
                    lead_id=int(lead_id),
                    state="queued",
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
    campaign.updated_at = utcnow()
    session.commit()
    return campaign


def campaign_detail(session: Session, campaign: Campaign) -> dict:
    leads = list(session.scalars(select(CampaignLead).where(CampaignLead.campaign_id == campaign.id)))
    return {
        "campaign": campaign,
        "leads": [
            {
                "id": row.id,
                "lead_id": row.lead_id,
                "state": row.state,
                "updated_at": row.updated_at.isoformat(),
            }
            for row in leads
        ],
        "counts": {
            "queued": sum(1 for row in leads if row.state == "queued"),
            "skipped": sum(1 for row in leads if row.state == "skipped"),
            "cancelled": sum(1 for row in leads if row.state == "cancelled"),
            "total": len(leads),
        },
    }


def start_campaign(session: Session, campaign: Campaign, settings) -> str:  # type: ignore[no-untyped-def]
    if campaign.status not in {"draft", "paused", "stopped"}:
        return f"Cannot start from status {campaign.status}."
    problems = []
    if settings.dry_run:
        problems.append("DRY_RUN is true.")
    if not settings.allowed_destination_countries:
        problems.append("ALLOWED_DESTINATION_COUNTRIES is empty.")
    if problems:
        return " ".join(problems)
    campaign.status = "running"
    campaign.updated_at = utcnow()
    queued = session.scalars(
        select(CampaignLead).where(
            CampaignLead.campaign_id == campaign.id,
            CampaignLead.state.in_(("queued", "paused")),
        )
    )
    for item in queued:
        lead = session.get(Lead, item.lead_id)
        if lead is None or is_suppressed(session, lead.phone_e164):
            item.state = "skipped"
            item.updated_at = utcnow()
            continue
        item.state = "queued"
        item.updated_at = utcnow()
        key = f"campaign-{campaign.id}-lead-{lead.id}-dispatch"
        existing = session.scalar(select(Job).where(Job.idempotency_key == key))
        if existing is None:
            session.add(
                Job(
                    job_type="campaign_dispatch",
                    lead_id=lead.id,
                    campaign_id=campaign.id,
                    run_at=utcnow(),
                    state="pending",
                    attempt_count=0,
                    idempotency_key=key,
                    payload_json=json.dumps({"campaign_lead_id": item.id}),
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
    session.commit()
    return "Campaign started."


def pause_campaign(session: Session, campaign: Campaign) -> str:
    if campaign.status != "running":
        return f"Cannot pause from status {campaign.status}."
    campaign.status = "paused"
    campaign.updated_at = utcnow()
    session.execute(
        update(Job)
        .where(
            Job.campaign_id == campaign.id,
            Job.state == "pending",
            Job.job_type == "campaign_dispatch",
        )
        .values(state="cancelled", updated_at=utcnow(), last_error="Campaign paused.")
    )
    session.commit()
    return "Campaign paused. Active calls may finish."


def resume_campaign(session: Session, campaign: Campaign, settings) -> str:  # type: ignore[no-untyped-def]
    if campaign.status != "paused":
        return f"Cannot resume from status {campaign.status}."
    return start_campaign(session, campaign, settings)


def stop_campaign(session: Session, campaign: Campaign) -> str:
    from scalify_calling.services.sms_followup_service import cancel_pending_missed_sms

    campaign.status = "stopped"
    campaign.updated_at = utcnow()
    session.execute(
        update(Job)
        .where(Job.campaign_id == campaign.id, Job.state.in_(("pending", "claimed")))
        .values(state="cancelled", updated_at=utcnow(), last_error="Campaign stopped.")
    )
    session.execute(
        update(CampaignLead)
        .where(CampaignLead.campaign_id == campaign.id, CampaignLead.state == "queued")
        .values(state="cancelled", updated_at=utcnow())
    )
    cancel_pending_missed_sms(session, campaign_id=campaign.id, reason="Cancelled: campaign stopped.")
    session.commit()
    return "Campaign stopped. Undispatched work was cancelled."


def reclaim_expired_leases(session: Session) -> int:
    """Return claimed jobs with expired leases to pending without dumping them all at once."""
    now = utcnow()
    expired = list(
        session.scalars(
            select(Job)
            .where(Job.state == "claimed", Job.lease_until.is_not(None), Job.lease_until < now)
            .order_by(Job.run_at.asc())
            .limit(20)
        )
    )
    for index, job in enumerate(expired):
        # Stagger reclaimed work so a restart does not fire every overdue job immediately.
        job.state = "pending"
        job.lease_owner = ""
        job.lease_until = None
        job.run_at = now + timedelta(seconds=15 * index)
        job.last_error = "Lease expired; requeued for revalidation."
        job.updated_at = now
    if expired:
        session.commit()
    return len(expired)


def claim_jobs(session: Session, worker_id: str, limit: int = 5) -> list[Job]:
    now = utcnow()
    reclaim_expired_leases(session)
    candidates = list(
        session.scalars(
            select(Job)
            .where(Job.state == "pending", Job.run_at <= now)
            .order_by(Job.run_at.asc())
            .limit(limit)
        )
    )
    claimed: list[Job] = []
    for job in candidates:
        result = session.execute(
            update(Job)
            .where(Job.id == job.id, Job.state == "pending")
            .values(
                state="claimed",
                lease_owner=worker_id,
                lease_until=now + timedelta(minutes=5),
                attempt_count=job.attempt_count + 1,
                updated_at=now,
            )
        )
        if result.rowcount == 1:
            session.refresh(job)
            claimed.append(job)
    session.commit()
    return claimed


def revalidate_dispatch(session: Session, settings, job: Job) -> tuple[str, str]:  # type: ignore[no-untyped-def]
    """Return (action, detail) where action is dispatch|defer|cancel|fail."""
    if job.campaign_id is None or job.lead_id is None:
        return "cancel", "Missing campaign or lead."
    campaign = session.get(Campaign, job.campaign_id)
    lead = session.get(Lead, job.lead_id)
    if campaign is None or campaign.status != "running":
        return "cancel", "Campaign is not running."
    if lead is None:
        return "fail", "Lead missing."
    blockers = lead_call_blockers(session, settings, lead)
    if is_suppressed(session, lead.phone_e164) or blockers:
        return "cancel", blockers[0] if blockers else "Lead suppressed."
    tz = lead.timezone_name or campaign.timezone_name
    if not within_local_hours(utcnow(), tz, campaign.calling_hours_start, campaign.calling_hours_end):
        return "defer", "Outside calling hours."
    today_start = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    dispatched_today = session.scalar(
        select(func.count())
        .select_from(Job)
        .where(
            Job.campaign_id == campaign.id,
            Job.job_type == "campaign_dispatch",
            Job.state == "done",
            Job.updated_at >= today_start,
        )
    ) or 0
    if int(dispatched_today) >= campaign.daily_limit:
        return "defer", "Daily limit reached."
    return "dispatch", "ok"
