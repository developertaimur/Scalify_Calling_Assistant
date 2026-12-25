import json

from retell.lib.webhook_auth import symmetric

from scalify_calling.app import create_app
from scalify_calling.models import Job, Suppression
from scalify_calling.retell_gateway import RetellGateway
from scalify_calling.services.campaign_service import create_campaign
from scalify_calling.worker import run_once
from tests.conftest import add_lead, live_overrides, make_settings


def test_opt_out_tool_persists_suppression(tmp_path):
    settings = make_settings(tmp_path, retell_api_key="unit-test-key", dry_run=True)
    app = create_app(settings, RetellGateway(settings))
    client = __import__("fastapi").testclient.TestClient(app)
    lead_id = add_lead(app)
    with app.state.session_factory() as session:
        from scalify_calling.models import CallAttempt
        from scalify_calling.timeutil import utcnow

        attempt = CallAttempt(
            public_id="ca" + "2" * 32,
            client_token="2" * 32,
            lead_id=lead_id,
            mode="live",
            technical_status="ongoing",
            to_number="+12015550123",
            retell_call_id="call_tool_1",
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(attempt)
        session.commit()
    payload = {
        "name": "opt_out",
        "args": {},
        "call": {"call_id": "call_tool_1"},
    }
    raw = json.dumps(payload, separators=(",", ":"))
    response = client.post(
        "/api/retell/tools/opt_out",
        content=raw,
        headers={"x-retell-signature": symmetric["sign"](raw, "unit-test-key")},
    )
    assert response.status_code == 200
    assert response.json()["ok"] is True
    with app.state.session_factory() as session:
        assert session.query(Suppression).filter_by(phone_e164="+12015550123").count() == 1


def test_worker_cancels_dispatch_when_dry_run(tmp_path, gateway):
    settings = make_settings(tmp_path, **{**live_overrides(), "dry_run": True})
    app = create_app(settings, gateway)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        campaign = create_campaign(
            session,
            {
                "name": "Worker campaign",
                "lead_ids": [lead_id],
                "timezone_name": "America/New_York",
                "calling_hours_start": 0,
                "calling_hours_end": 23,
            },
        )
        # Force running despite DRY_RUN by setting status after create.
        campaign.status = "running"
        session.commit()
        from scalify_calling.models import Job
        from scalify_calling.timeutil import utcnow
        import json as json_lib

        session.add(
            Job(
                job_type="campaign_dispatch",
                lead_id=lead_id,
                campaign_id=campaign.id,
                run_at=utcnow(),
                state="pending",
                idempotency_key="worker-test-1",
                payload_json=json_lib.dumps({}),
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        session.commit()
    count = run_once(app.state.session_factory, settings, gateway, "test-worker")
    assert count == 1
    assert gateway.created == []
    with app.state.session_factory() as session:
        job = session.query(Job).one()
        assert job.state == "cancelled"
        assert "DRY_RUN" in job.last_error
