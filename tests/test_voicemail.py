"""Personalized voicemail policy and Retell override (mocked; no live calls)."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient
from retell.lib.webhook_auth import symmetric

from scalify_calling.app import create_app
from scalify_calling.call_service import initiate_live_call
from scalify_calling.models import CallAttempt, Job, Lead, MessageAttempt
from scalify_calling.retell_gateway import RetellGateway
from scalify_calling.services.sms_policy_service import update_policy as update_sms_policy
from scalify_calling.services.voicemail_service import (
    build_retell_voicemail_override,
    get_or_create_policy,
    render_voicemail_text,
    update_policy,
    voicemail_ready,
)
from scalify_calling.timeutil import utcnow
from tests.conftest import FakeGateway, add_lead, live_overrides, make_settings


def _app(tmp_path, **overrides):
    base = {"retell_api_key": "unit-test-key", "dry_run": True}
    base.update(overrides)
    settings = make_settings(tmp_path, **base)
    return create_app(settings, RetellGateway(settings)), settings


def test_render_omits_name_and_defaults_service(tmp_path):
    app, _ = _app(tmp_path)
    with app.state.session_factory() as session:
        update_policy(session, {"callback_number_e164": "+12015550999", "enabled": True})
        policy = get_or_create_policy(session)
        lead = Lead(
            name="",
            phone_e164="+12015550100",
            phone_input="+12015550100",
            company="",
            service_needed="",
            inquiry_confirmed=False,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        text = render_voicemail_text(policy, lead)
        assert text.startswith("Hi,")
        assert "our business services" in text
        assert "+12015550999" in text
        assert "inquiry" not in text.lower()


def test_inquiry_template_only_when_confirmed(tmp_path):
    app, _ = _app(tmp_path)
    with app.state.session_factory() as session:
        update_policy(session, {"callback_number_e164": "+12015550999", "enabled": True})
        policy = get_or_create_policy(session)
        lead = Lead(
            name="Casey",
            phone_e164="+12015550101",
            phone_input="+12015550101",
            company="Co",
            service_needed="website_development",
            inquiry_confirmed=False,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        cold = render_voicemail_text(policy, lead)
        assert "reaching out" in cold.lower() or "I'm reaching out" in cold
        assert "received your inquiry" not in cold.lower()
        lead.inquiry_confirmed = True
        inquiry = render_voicemail_text(policy, lead)
        assert "received your inquiry" in inquiry.lower()


def test_disabled_without_callback(tmp_path):
    app, _ = _app(tmp_path)
    with app.state.session_factory() as session:
        policy = update_policy(session, {"enabled": True, "callback_number_e164": ""})
        assert policy.enabled is False
        assert voicemail_ready(policy) is False
        override = build_retell_voicemail_override(policy, Lead(name="A", phone_e164="+1", phone_input="+1"))
        assert override["agent"]["voicemail_option"]["action"]["type"] == "hangup"


def test_ready_override_is_static_text(tmp_path):
    app, _ = _app(tmp_path)
    with app.state.session_factory() as session:
        policy = update_policy(session, {"enabled": True, "callback_number_e164": "+12015550999"})
        lead = Lead(
            name="Casey",
            phone_e164="+12015550102",
            phone_input="+12015550102",
            service_needed="google_ads",
            inquiry_confirmed=False,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        override = build_retell_voicemail_override(policy, lead)
        action = override["agent"]["voicemail_option"]["action"]
        assert action["type"] == "static_text"
        assert "+12015550999" in action["text"]
        assert "Casey" in action["text"]


def test_live_create_passes_agent_override_static_text(tmp_path):
    gateway = FakeGateway()
    settings = make_settings(tmp_path, **live_overrides())
    app = create_app(settings, gateway)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_policy(session, {"enabled": True, "callback_number_e164": "+12015550999"})
    result = initiate_live_call(
        session_factory=app.state.session_factory,
        settings=settings,
        gateway=gateway,
        lead_id=lead_id,
        client_token="a" * 32,
        confirm_paid=True,
    )
    assert result.ok is True
    assert len(gateway.created) == 1
    override = gateway.created[0]["agent_override"]
    action = override["agent"]["voicemail_option"]["action"]
    assert action["type"] == "static_text"
    assert "+12015550999" in action["text"]
    assert "Casey" in action["text"]


def test_live_create_hangup_when_voicemail_not_ready(tmp_path):
    gateway = FakeGateway()
    settings = make_settings(tmp_path, **live_overrides())
    app = create_app(settings, gateway)
    lead_id = add_lead(app, contact_permission="granted")
    result = initiate_live_call(
        session_factory=app.state.session_factory,
        settings=settings,
        gateway=gateway,
        lead_id=lead_id,
        client_token="b" * 32,
        confirm_paid=True,
    )
    assert result.ok is True
    action = gateway.created[0]["agent_override"]["agent"]["voicemail_option"]["action"]
    assert action["type"] == "hangup"


def test_voicemail_blocks_missed_sms_when_disallowed(tmp_path):
    app, settings = _app(tmp_path)
    client = TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_sms_policy(session, settings, {"enabled": True, "delay_minutes_after_no_answer": 10})
        update_policy(
            session,
            {"enabled": True, "callback_number_e164": "+12015550999", "allow_sms_after_voicemail": False},
        )
        attempt = CallAttempt(
            public_id="ca" + "8" * 32,
            client_token="8" * 32,
            lead_id=lead_id,
            mode="live",
            technical_status="ended",
            provider_status="ended",
            disconnection_reason="pending",
            retell_call_id="call_vm_1",
            to_number="+12015550123",
            voicemail_text="Hi Casey, callback +12015550999",
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(attempt)
        session.commit()
    payload = {
        "event": "call_ended",
        "call": {
            "call_id": "call_vm_1",
            "call_status": "ended",
            "disconnection_reason": "voicemail_reached",
        },
    }
    raw = json.dumps(payload, separators=(",", ":"))
    assert (
        client.post(
            "/api/webhooks/retell",
            content=raw,
            headers={"x-retell-signature": symmetric["sign"](raw, "unit-test-key")},
        ).status_code
        == 204
    )
    with app.state.session_factory() as session:
        attempt = session.query(CallAttempt).filter_by(retell_call_id="call_vm_1").one()
        assert attempt.voicemail_left is True
        assert session.query(MessageAttempt).count() == 0
        assert session.query(Job).filter_by(job_type="follow_up_message").count() == 0


def test_allow_sms_after_voicemail_schedules_delayed(tmp_path):
    from datetime import timedelta

    app, settings = _app(tmp_path)
    client = TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_sms_policy(session, settings, {"enabled": True, "delay_minutes_after_no_answer": 10})
        # Default allow_sms_after_voicemail is True for new policies.
        update_policy(session, {"enabled": True, "callback_number_e164": "+12015550999"})
        session.add(
            CallAttempt(
                public_id="ca" + "7" * 32,
                client_token="7" * 32,
                lead_id=lead_id,
                mode="live",
                technical_status="ended",
                provider_status="ended",
                disconnection_reason="pending",
                retell_call_id="call_vm_sms",
                to_number="+12015550123",
                voicemail_text="Hi Casey",
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        session.commit()
    payload = {
        "event": "call_ended",
        "call": {
            "call_id": "call_vm_sms",
            "call_status": "ended",
            "disconnection_reason": "voicemail_reached",
        },
    }
    raw = json.dumps(payload, separators=(",", ":"))
    assert (
        client.post(
            "/api/webhooks/retell",
            content=raw,
            headers={"x-retell-signature": symmetric["sign"](raw, "unit-test-key")},
        ).status_code
        == 204
    )
    with app.state.session_factory() as session:
        attempt = session.query(CallAttempt).filter_by(retell_call_id="call_vm_sms").one()
        assert attempt.voicemail_detected is True
        assert attempt.voicemail_left is True
        assert session.query(MessageAttempt).filter_by(purpose="missed_call_follow_up").count() == 1
        job = session.query(Job).filter_by(job_type="follow_up_message").one()
        assert job.state == "pending"
        msg = session.query(MessageAttempt).one()
        assert msg.status == "scheduled"
        assert msg.scheduled_for is not None
        delta = (msg.scheduled_for.replace(tzinfo=None) - utcnow().replace(tzinfo=None)).total_seconds()
        assert delta > 9 * 60


def test_hangup_without_prepared_text_detects_but_does_not_mark_left(tmp_path):
    app, settings = _app(tmp_path)
    client = TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_sms_policy(session, settings, {"enabled": True, "delay_minutes_after_no_answer": 10})
        update_policy(session, {"allow_sms_after_voicemail": True})
        session.add(
            CallAttempt(
                public_id="ca" + "6" * 32,
                client_token="6" * 32,
                lead_id=lead_id,
                mode="live",
                technical_status="ended",
                provider_status="ended",
                disconnection_reason="pending",
                retell_call_id="call_vm_hangup",
                to_number="+12015550123",
                voicemail_text="",
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        session.commit()
    payload = {
        "event": "call_ended",
        "call": {
            "call_id": "call_vm_hangup",
            "call_status": "ended",
            "disconnection_reason": "voicemail_reached",
        },
    }
    raw = json.dumps(payload, separators=(",", ":"))
    assert (
        client.post(
            "/api/webhooks/retell",
            content=raw,
            headers={"x-retell-signature": symmetric["sign"](raw, "unit-test-key")},
        ).status_code
        == 204
    )
    with app.state.session_factory() as session:
        attempt = session.query(CallAttempt).filter_by(retell_call_id="call_vm_hangup").one()
        assert attempt.voicemail_detected is True
        assert attempt.voicemail_left is False
        assert session.query(MessageAttempt).count() == 1


def test_dial_no_answer_does_not_mark_voicemail(tmp_path):
    app, settings = _app(tmp_path)
    client = TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_sms_policy(session, settings, {"enabled": True, "delay_minutes_after_no_answer": 10})
        session.add(
            CallAttempt(
                public_id="ca" + "5" * 32,
                client_token="5" * 32,
                lead_id=lead_id,
                mode="live",
                technical_status="not_connected",
                provider_status="not_connected",
                disconnection_reason="pending",
                retell_call_id="call_no_ans",
                to_number="+12015550123",
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        session.commit()
    payload = {
        "event": "call_ended",
        "call": {
            "call_id": "call_no_ans",
            "call_status": "not_connected",
            "disconnection_reason": "dial_no_answer",
        },
    }
    raw = json.dumps(payload, separators=(",", ":"))
    assert (
        client.post(
            "/api/webhooks/retell",
            content=raw,
            headers={"x-retell-signature": symmetric["sign"](raw, "unit-test-key")},
        ).status_code
        == 204
    )
    with app.state.session_factory() as session:
        attempt = session.query(CallAttempt).filter_by(retell_call_id="call_no_ans").one()
        attempt_id = attempt.id
        assert attempt.voicemail_detected is False
        assert attempt.voicemail_left is False
        assert session.query(MessageAttempt).count() == 1
    detail = client.get(f"/api/v1/calls/{attempt_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["voicemail_detected"] is False
    assert body["follow_up_sms_status"] == "scheduled"


def test_voicemail_api_roundtrip(tmp_path):
    app, _ = _app(tmp_path)
    client = TestClient(app)
    get = client.get("/api/v1/voicemail/policy")
    assert get.status_code == 200
    body = get.json()
    assert body["enabled"] is False
    assert body["allow_sms_after_voicemail"] is True
    assert body["retell_apply"]["applied_to_retell_agent_config"] is False
    assert body["setup_requirements"]
    put = client.put(
        "/api/v1/voicemail/policy",
        json={"enabled": True, "callback_number_e164": "+12015550998", "allow_sms_after_voicemail": True},
    )
    assert put.status_code == 200
    assert put.json()["ready"] is True
    assert put.json()["callback_number_e164"] == "+12015550998"
    assert put.json()["retell_apply"]["applied_on_outbound_create"] is True
    sms = client.get("/api/v1/sms/policy")
    assert sms.status_code == 200
    assert sms.json()["delay_minutes_after_no_answer"] == 10


def test_inquiry_confirmed_api_default_false(tmp_path):
    app, _ = _app(tmp_path)
    client = TestClient(app)
    created = client.post(
        "/api/v1/leads",
        json={
            "name": "Pat",
            "phone": "+12015550888",
            "service_needed": "website_development",
            "contact_permission": "granted",
        },
    )
    assert created.status_code == 201
    assert created.json()["inquiry_confirmed"] is False
    patched = client.patch(f"/api/v1/leads/{created.json()['id']}", json={"inquiry_confirmed": True})
    assert patched.status_code == 200
    assert patched.json()["inquiry_confirmed"] is True
