"""Focused tests for suppression cancellation, leases, auth guard, and local latency."""

from datetime import timedelta

from scalify_calling.app import create_app
from scalify_calling.domain.eligibility import add_suppression
from scalify_calling.domain.knowledge import approved_text_contains_price_claims, knowledge_is_placeholder
from scalify_calling.models import Job
from scalify_calling.services.campaign_service import create_campaign, reclaim_expired_leases
from scalify_calling.services.handoff_service import handoff_transfer_guidance, save_handoff
from scalify_calling.timeutil import utcnow
from tests.conftest import FakeGateway, add_lead, make_settings


def test_suppression_cancels_pending_campaign_jobs(app):
    lead_id = add_lead(app)
    with app.state.session_factory() as session:
        campaign = create_campaign(
            session,
            {"name": "Cancel me", "lead_ids": [lead_id], "timezone_name": "America/New_York"},
        )
        session.add(
            Job(
                job_type="campaign_dispatch",
                lead_id=lead_id,
                campaign_id=campaign.id,
                run_at=utcnow(),
                state="pending",
                attempt_count=0,
                idempotency_key=f"campaign-{campaign.id}-lead-{lead_id}-dispatch",
                payload_json="{}",
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        session.commit()
        add_suppression(
            session,
            phone_e164="+12015550123",
            reason="opt_out",
            source="test",
            lead_id=lead_id,
        )
        session.commit()
        job = session.query(Job).filter(Job.lead_id == lead_id).one()
        assert job.state == "cancelled"


def test_expired_lease_is_reclaimed_with_stagger(app):
    lead_id = add_lead(app)
    with app.state.session_factory() as session:
        session.add(
            Job(
                job_type="campaign_dispatch",
                lead_id=lead_id,
                campaign_id=None,
                run_at=utcnow() - timedelta(minutes=10),
                state="claimed",
                attempt_count=1,
                lease_owner="dead-worker",
                lease_until=utcnow() - timedelta(minutes=1),
                idempotency_key="lease-reclaim-1",
                payload_json="{}",
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        session.commit()
        count = reclaim_expired_leases(session)
        assert count == 1
        job = session.query(Job).filter(Job.idempotency_key == "lease-reclaim-1").one()
        assert job.state == "pending"
        assert job.lease_owner == ""


def test_handoff_without_destination_marks_transfer_failed(app):
    lead_id = add_lead(app, service_needed="website_development")
    with app.state.session_factory() as session:
        from scalify_calling.models import CallAttempt

        attempt = CallAttempt(
            public_id="ca" + "a" * 32,
            client_token="b" * 32,
            lead_id=lead_id,
            mode="simulation",
            technical_status="simulated",
            to_number="+12015550123",
            business_outcome="pending",
            interest_outcome="pending",
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(attempt)
        session.commit()
        summary = save_handoff(
            session,
            {
                "lead_id": lead_id,
                "call_attempt_id": attempt.id,
                "customer_name": "Casey",
                "service_requested": "website_development",
                "main_need": "Need a site",
                "transfer_permission": True,
            },
        )
        session.refresh(attempt)
        assert summary.destination == ""
        assert attempt.transfer_status == "failed"
        guidance = handoff_transfer_guidance(summary)
        assert guidance["can_transfer"] is False


def test_production_refuses_unauthenticated_api(tmp_path):
    settings = make_settings(tmp_path, app_env="production", require_auth_for_api=False)
    try:
        create_app(settings, FakeGateway())
        raised = False
    except RuntimeError as exc:
        raised = True
        assert "REQUIRE_AUTH_FOR_API" in str(exc)
    assert raised


def test_approved_knowledge_has_no_invented_prices():
    assert knowledge_is_placeholder() is True
    assert approved_text_contains_price_claims() is False


def test_local_read_and_handoff_latency_budget(client, app):
    """Local-only timings; excludes Retell/calendar providers. Small sample — label as such."""
    import time

    samples = []
    for _ in range(15):
        start = time.perf_counter()
        response = client.get("/api/v1/health")
        samples.append((time.perf_counter() - start) * 1000)
        assert response.status_code == 200
    samples.sort()
    p50 = samples[len(samples) // 2]
    p95 = samples[int(len(samples) * 0.95)]
    assert p50 < 200, f"health p50={p50:.1f}ms"
    # Small local sample; allow machine load variance without treating as a hard SLA.
    assert p95 < 1000, f"health p95={p95:.1f}ms (small sample n={len(samples)})"

    lead_id = add_lead(app)
    handoff_samples = []
    for i in range(10):
        start = time.perf_counter()
        created = client.post(
            "/api/v1/handoffs",
            json={
                "lead_id": lead_id,
                "customer_name": f"Casey {i}",
                "service_requested": "website_development",
                "main_need": "Brochure site",
                "transfer_permission": False,
            },
        )
        handoff_samples.append((time.perf_counter() - start) * 1000)
        assert created.status_code == 201
    handoff_samples.sort()
    assert handoff_samples[len(handoff_samples) // 2] < 300


def test_busy_callback_is_not_a_booking(client, app):
    lead_id = add_lead(app)
    callback = client.post(
        "/api/v1/callbacks",
        json={"lead_id": lead_id, "preferred_window": "Tomorrow afternoon", "timezone_name": "America/New_York"},
    )
    assert callback.status_code == 201
    assert callback.json()["status"] == "requested"
    knowledge = client.get("/api/v1/knowledge/status")
    assert knowledge.status_code == 200
    assert knowledge.json()["placeholder"] is True
