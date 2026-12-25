"""Missed-call SMS: schedule on dial_no_answer, worker send/cancel, no webhook sends."""

from __future__ import annotations

import json
from datetime import timedelta

from retell.lib.webhook_auth import symmetric

from scalify_calling.app import create_app
from scalify_calling.models import CallAttempt, Job, Lead, MessageAttempt, Suppression
from scalify_calling.retell_gateway import RetellGateway
from scalify_calling.services.campaign_service import create_campaign, stop_campaign
from scalify_calling.services.sms_followup_service import (
    is_unanswered_no_answer,
    process_follow_up_message_job,
)
from scalify_calling.services.sms_policy_service import get_or_create_policy, update_policy
from scalify_calling.timeutil import utcnow
from scalify_calling.worker import run_once
from tests.conftest import add_lead, make_settings


def _app(tmp_path, **overrides):
    base = {"retell_api_key": "unit-test-key", "dry_run": True}
    base.update(overrides)
    settings = make_settings(tmp_path, **base)
    return create_app(settings, RetellGateway(settings)), settings


def _seed_attempt(app, lead_id: int, *, reason: str, status: str, campaign_id: int | None = None):
    now = utcnow()
    with app.state.session_factory() as session:
        attempt = CallAttempt(
            public_id="ca" + "9" * 32,
            client_token="9" * 32,
            lead_id=lead_id,
            campaign_id=campaign_id,
            mode="live",
            technical_status=status,
            provider_status=status,
            disconnection_reason=reason,
            retell_call_id="call_missed_1",
            to_number="+12015550123",
            created_at=now,
            updated_at=now,
        )
        session.add(attempt)
        session.commit()
        return attempt.id


def _post_ended(client, *, reason: str, status: str, call_id: str = "call_missed_1"):
    payload = {
        "event": "call_ended",
        "call": {
            "call_id": call_id,
            "call_status": status,
            "disconnection_reason": reason,
        },
    }
    raw = json.dumps(payload, separators=(",", ":"))
    return client.post(
        "/api/webhooks/retell",
        content=raw,
        headers={"x-retell-signature": symmetric["sign"](raw, "unit-test-key")},
    )


def test_classifier_only_dial_no_answer():
    attempt = CallAttempt(
        public_id="x",
        client_token="y",
        lead_id=1,
        technical_status="not_connected",
        provider_status="not_connected",
        disconnection_reason="dial_no_answer",
    )
    assert is_unanswered_no_answer(attempt) is True
    attempt.disconnection_reason = "voicemail_reached"
    attempt.provider_status = "ended"
    assert is_unanswered_no_answer(attempt) is False
    attempt.disconnection_reason = "dial_busy"
    attempt.provider_status = "not_connected"
    assert is_unanswered_no_answer(attempt) is False
    attempt.disconnection_reason = "user_hangup"
    attempt.provider_status = "ended"
    assert is_unanswered_no_answer(attempt) is False


def test_webhook_schedules_sms_job_without_sending(tmp_path):
    app, settings = _app(tmp_path)
    client = __import__("fastapi").testclient.TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_policy(session, settings, {"enabled": True, "delay_minutes_after_no_answer": 2})
    _seed_attempt(app, lead_id, reason="dial_no_answer", status="not_connected")
    response = _post_ended(client, reason="dial_no_answer", status="not_connected")
    assert response.status_code == 204
    with app.state.session_factory() as session:
        jobs = list(session.query(Job).filter_by(job_type="follow_up_message"))
        msgs = list(session.query(MessageAttempt))
        assert len(jobs) == 1
        assert jobs[0].state == "pending"
        assert jobs[0].run_at.replace(tzinfo=None) >= (utcnow().replace(tzinfo=None) - timedelta(seconds=5))
        assert (jobs[0].run_at.replace(tzinfo=None) - utcnow().replace(tzinfo=None)).total_seconds() > 60
        assert len(msgs) == 1
        assert msgs[0].status == "scheduled"
        assert "STOP" in msgs[0].body


def test_duplicate_webhook_does_not_duplicate_sms(tmp_path):
    app, settings = _app(tmp_path)
    client = __import__("fastapi").testclient.TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_policy(session, settings, {"enabled": True})
    _seed_attempt(app, lead_id, reason="dial_no_answer", status="not_connected")
    assert _post_ended(client, reason="dial_no_answer", status="not_connected").status_code == 204
    assert _post_ended(client, reason="dial_no_answer", status="not_connected").status_code == 204
    with app.state.session_factory() as session:
        assert session.query(Job).filter_by(job_type="follow_up_message").count() == 1
        assert session.query(MessageAttempt).count() == 1


def test_excludes_busy_and_voicemail_when_sms_after_vm_disabled(tmp_path):
    app, settings = _app(tmp_path)
    client = __import__("fastapi").testclient.TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_policy(session, settings, {"enabled": True})
        from scalify_calling.services.voicemail_service import update_policy as update_vm

        update_vm(session, {"allow_sms_after_voicemail": False})
    _seed_attempt(app, lead_id, reason="voicemail_reached", status="ended")
    assert _post_ended(client, reason="voicemail_reached", status="ended").status_code == 204
    with app.state.session_factory() as session:
        assert session.query(MessageAttempt).count() == 0


def test_excludes_busy(tmp_path):
    app, settings = _app(tmp_path)
    client = __import__("fastapi").testclient.TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_policy(session, settings, {"enabled": True})
    _seed_attempt(app, lead_id, reason="dial_busy", status="not_connected")
    assert _post_ended(client, reason="dial_busy", status="not_connected").status_code == 204
    with app.state.session_factory() as session:
        assert session.query(MessageAttempt).count() == 0


def test_worker_simulates_under_dry_run(tmp_path):
    app, settings = _app(tmp_path)
    client = __import__("fastapi").testclient.TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_policy(
            session,
            settings,
            {
                "enabled": True,
                "delay_minutes_after_no_answer": 1,
                "sending_hours_start": 0,
                "sending_hours_end": 23,
            },
        )
    _seed_attempt(app, lead_id, reason="dial_no_answer", status="not_connected")
    assert _post_ended(client, reason="dial_no_answer", status="not_connected").status_code == 204
    with app.state.session_factory() as session:
        job = session.query(Job).filter_by(job_type="follow_up_message").one()
        job.run_at = utcnow() - timedelta(seconds=1)
        session.commit()
    run_once(app.state.session_factory, settings, app.state.gateway, "test-worker")
    with app.state.session_factory() as session:
        msg = session.query(MessageAttempt).one()
        job = session.query(Job).one()
        assert job.state == "done"
        assert msg.status == "simulated"
        assert msg.body.startswith("[SIMULATED]")


def test_opt_out_cancels_pending_sms(tmp_path):
    app, settings = _app(tmp_path)
    client = __import__("fastapi").testclient.TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_policy(session, settings, {"enabled": True})
    _seed_attempt(app, lead_id, reason="dial_no_answer", status="not_connected")
    assert _post_ended(client, reason="dial_no_answer", status="not_connected").status_code == 204
    payload = {"name": "opt_out", "args": {}, "call": {"call_id": "call_missed_1"}}
    raw = json.dumps(payload, separators=(",", ":"))
    # Need ongoing attempt for tool — reuse same call id already on attempt.
    assert (
        client.post(
            "/api/retell/tools/opt_out",
            content=raw,
            headers={"x-retell-signature": symmetric["sign"](raw, "unit-test-key")},
        ).status_code
        == 200
    )
    with app.state.session_factory() as session:
        assert session.query(Suppression).count() == 1
        assert session.query(Job).filter_by(job_type="follow_up_message").one().state == "cancelled"
        assert session.query(MessageAttempt).one().status == "cancelled"


def test_campaign_stop_cancels_sms(tmp_path):
    app, settings = _app(tmp_path)
    client = __import__("fastapi").testclient.TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_policy(session, settings, {"enabled": True})
        campaign = create_campaign(
            session,
            {
                "name": "SMS stop",
                "lead_ids": [lead_id],
                "timezone_name": "America/New_York",
                "calling_hours_start": 0,
                "calling_hours_end": 23,
            },
        )
        campaign.status = "running"
        session.commit()
        cid = campaign.id
    _seed_attempt(app, lead_id, reason="dial_no_answer", status="not_connected", campaign_id=cid)
    assert _post_ended(client, reason="dial_no_answer", status="not_connected").status_code == 204
    with app.state.session_factory() as session:
        from scalify_calling.models import Campaign

        campaign = session.get(Campaign, cid)
        assert campaign is not None
        stop_campaign(session, campaign)
    with app.state.session_factory() as session:
        assert session.query(Job).filter_by(job_type="follow_up_message").one().state == "cancelled"
        assert session.query(MessageAttempt).one().status == "cancelled"


def test_missed_call_alone_is_not_consent(tmp_path):
    app, settings = _app(tmp_path)
    client = __import__("fastapi").testclient.TestClient(app)
    lead_id = add_lead(app, contact_permission="unknown")
    with app.state.session_factory() as session:
        update_policy(session, settings, {"enabled": True})
    _seed_attempt(app, lead_id, reason="dial_no_answer", status="not_connected")
    assert _post_ended(client, reason="dial_no_answer", status="not_connected").status_code == 204
    with app.state.session_factory() as session:
        assert session.query(MessageAttempt).count() == 0


def test_stub_provider_fails_closed_when_not_dry_run(tmp_path):
    app, settings = _app(tmp_path, dry_run=False, messaging_provider="stub")
    with app.state.session_factory() as session:
        policy = update_policy(session, settings, {"enabled": True})
        assert policy.enabled is False


def test_uncertain_provider_does_not_retry(tmp_path, monkeypatch):
    app, settings = _app(
        tmp_path,
        dry_run=False,
        messaging_provider="telnyx",
        telnyx_api_key="KEY",
        telnyx_messaging_profile_id="prof",
        telnyx_sms_from_number="+17869848504",
        telnyx_public_key="dGVzdA==",
        telnyx_sms_sender_ready=True,
        public_base_url="https://example.test",
        test_allowed_numbers=("+12015550123",),
        sms_callback_number="+13472014234",
    )
    lead_id = add_lead(app, contact_permission="granted")

    class FakeAdapter:
        def send(self, **kwargs):
            from scalify_calling.adapters.messaging import MessageResult

            return MessageResult(status="mystery", provider_message_id="x")

    monkeypatch.setattr(
        "scalify_calling.services.sms_followup_service.get_messaging_adapter",
        lambda *args, **kwargs: FakeAdapter(),
    )
    with app.state.session_factory() as session:
        policy = update_policy(
            session, settings, {"enabled": True, "sending_hours_start": 0, "sending_hours_end": 23}
        )
        # update_policy may refuse enable if public key is not a real Ed25519 key length —
        # force enabled for this unit path once readiness fields are present.
        from scalify_calling.config import sms_live_ready

        if sms_live_ready(settings):
            policy.enabled = True
            session.commit()
        else:
            policy.enabled = True
            session.commit()
        lead = session.get(Lead, lead_id)
        assert lead is not None
        job = Job(
            job_type="follow_up_message",
            lead_id=lead_id,
            run_at=utcnow(),
            state="claimed",
            idempotency_key="missed-sms-test-uncertain",
            payload_json="{}",
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(job)
        session.flush()
        msg = MessageAttempt(
            lead_id=lead_id,
            job_id=job.id,
            status="scheduled",
            purpose="missed_call_follow_up",
            to_number=lead.phone_e164,
            body="hi",
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(msg)
        session.commit()
        job_id = job.id
    with app.state.session_factory() as session:
        job = session.get(Job, job_id)
        outcome = process_follow_up_message_job(session, settings, job)
        session.commit()
        assert outcome == "failed"
        msg = session.query(MessageAttempt).one()
        assert msg.status == "failed"
        assert "Uncertain" in msg.error_detail
