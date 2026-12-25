"""Database-backed job worker. Run as a separate process."""

from __future__ import annotations

import logging
import time
import uuid
from datetime import timedelta

from sqlalchemy.orm import Session, sessionmaker

from scalify_calling.call_service import initiate_live_call, new_client_token
from scalify_calling.config import load_settings
from scalify_calling.db import create_db_engine, create_session_factory, init_db
from scalify_calling.models import Job
from scalify_calling.retell_gateway import RetellGateway
from scalify_calling.services.campaign_service import claim_jobs, revalidate_dispatch
from scalify_calling.services.dashboard_service import touch_worker_heartbeat
from scalify_calling.timeutil import utcnow

logger = logging.getLogger("scalify_calling.worker")


def process_job(
    session_factory: sessionmaker[Session],
    settings,
    gateway,
    job_id: int,
) -> None:
    with session_factory() as session:
        job = session.get(Job, job_id)
        if job is None or job.state != "claimed":
            return
        if job.job_type == "follow_up_message":
            from scalify_calling.services.sms_followup_service import process_follow_up_message_job

            outcome = process_follow_up_message_job(session, settings, job)
            if outcome == "defer":
                session.commit()
                return
            if outcome == "cancelled":
                job.state = "cancelled"
            elif outcome == "failed":
                job.state = "failed"
            else:
                job.state = "done"
                job.last_error = ""
            job.updated_at = utcnow()
            session.commit()
            return
        if job.job_type == "call_improvement_analysis":
            import json

            from scalify_calling.services.call_review_service import process_analysis_job

            try:
                payload = json.loads(job.payload_json or "{}")
                improvement_job_id = int(payload.get("improvement_job_id") or 0)
            except (TypeError, ValueError, json.JSONDecodeError):
                improvement_job_id = 0
            if not improvement_job_id:
                job.state = "failed"
                job.last_error = "Missing improvement_job_id"
                job.updated_at = utcnow()
                session.commit()
                return
            process_analysis_job(session, settings, improvement_job_id)
            job.state = "done"
            job.last_error = ""
            job.updated_at = utcnow()
            session.commit()
            return
        if job.job_type == "campaign_dispatch":
            action, detail = revalidate_dispatch(session, settings, job)
            if action == "cancel":
                job.state = "cancelled"
                job.last_error = detail
                job.updated_at = utcnow()
                session.commit()
                return
            if action == "fail":
                job.state = "failed"
                job.last_error = detail
                job.updated_at = utcnow()
                session.commit()
                return
            if action == "defer":
                job.state = "pending"
                job.run_at = utcnow() + timedelta(minutes=30)
                job.lease_owner = ""
                job.lease_until = None
                job.last_error = detail
                job.updated_at = utcnow()
                session.commit()
                return
            lead_id = job.lead_id
            session.commit()
        else:
            job.state = "cancelled"
            job.last_error = f"Unknown job type {job.job_type}."
            job.updated_at = utcnow()
            session.commit()
            return

    if settings.dry_run:
        with session_factory() as session:
            job = session.get(Job, job_id)
            if job is None:
                return
            job.state = "cancelled"
            job.last_error = "DRY_RUN is true; campaign dispatch will not place live calls."
            job.updated_at = utcnow()
            session.commit()
        return

    result = initiate_live_call(
        session_factory=session_factory,
        settings=settings,
        gateway=gateway,
        lead_id=int(lead_id),
        client_token=new_client_token(),
        confirm_paid=True,
    )
    with session_factory() as session:
        job = session.get(Job, job_id)
        if job is None:
            return
        if result.ok:
            job.state = "done"
            job.call_attempt_id = result.attempt_id
            job.last_error = ""
        else:
            job.state = "failed"
            job.call_attempt_id = result.attempt_id
            job.last_error = result.error_message or result.error_code or "dispatch failed"
        job.updated_at = utcnow()
        session.commit()


def run_once(session_factory, settings, gateway, worker_id: str) -> int:
    with session_factory() as session:
        jobs = claim_jobs(session, worker_id, limit=5)
        ids = [job.id for job in jobs]
    for job_id in ids:
        try:
            process_job(session_factory, settings, gateway, job_id)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Job %s failed", job_id)
            with session_factory() as session:
                job = session.get(Job, job_id)
                if job is not None:
                    job.state = "failed"
                    job.last_error = type(exc).__name__
                    job.updated_at = utcnow()
                    session.commit()
    return len(ids)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = load_settings()
    engine = create_db_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    init_db(engine, session_factory)
    gateway = RetellGateway(settings)
    worker_id = "worker-" + uuid.uuid4().hex[:8]
    logger.info("Worker %s started dry_run=%s", worker_id, settings.dry_run)
    while True:
        with session_factory() as session:
            touch_worker_heartbeat(session, worker_id, detail=f"dry_run={settings.dry_run}")
        count = run_once(session_factory, settings, gateway, worker_id)
        time.sleep(2 if count else 5)


if __name__ == "__main__":
    main()
