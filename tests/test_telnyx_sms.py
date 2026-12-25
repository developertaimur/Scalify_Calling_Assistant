"""Telnyx SMS adapter, delivery webhooks, opt-out, and missed-call outcome coverage."""

from __future__ import annotations

import base64
import json
from datetime import timedelta
from types import SimpleNamespace

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from retell.lib.webhook_auth import symmetric

from scalify_calling.adapters.messaging import TelnyxMessagingAdapter, get_messaging_adapter
from scalify_calling.app import create_app
from scalify_calling.config import messaging_config_problems, sms_live_ready
from scalify_calling.models import CallAttempt, Job, Lead, MessageAttempt, Suppression
from scalify_calling.retell_gateway import RetellGateway
from scalify_calling.services.sms_followup_service import (
    is_unanswered_no_answer,
    process_follow_up_message_job,
)
from scalify_calling.services.sms_policy_service import update_policy
from scalify_calling.services.telnyx_messaging_webhook import verify_telnyx_signature
from scalify_calling.services.voicemail_service import update_policy as update_vm
from scalify_calling.timeutil import utcnow
from tests.conftest import add_lead, make_settings


def _keypair():
    private = Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(private.public_key().public_bytes_raw()).decode("ascii")
    return private, public_b64


def _sign(private: Ed25519PrivateKey, raw: bytes, timestamp: str) -> str:
    signed = f"{timestamp}|".encode("utf-8") + raw
    return base64.b64encode(private.sign(signed)).decode("ascii")


def _telnyx_ready_overrides(public_key: str) -> dict:
    return {
        "dry_run": False,
        "messaging_provider": "telnyx",
        "telnyx_api_key": "KEY_TEST_NOT_REAL",
        "telnyx_messaging_profile_id": "profile-test",
        "telnyx_sms_from_number": "+17869848504",
        "telnyx_public_key": public_key,
        "telnyx_sms_sender_ready": True,
        "sms_callback_number": "+13472014234",
        "public_base_url": "https://example.test",
        "test_allowed_numbers": ("+12015550123",),
        "retell_api_key": "unit-test-key",
    }


def _app(tmp_path, **overrides):
    base = {"retell_api_key": "unit-test-key", "dry_run": True}
    base.update(overrides)
    settings = make_settings(tmp_path, **base)
    return create_app(settings, RetellGateway(settings)), settings


def _seed_attempt(app, lead_id: int, *, reason: str, status: str, call_id: str = "call_missed_1"):
    now = utcnow()
    with app.state.session_factory() as session:
        attempt = CallAttempt(
            public_id="ca" + "8" * 32,
            client_token="8" * 32,
            lead_id=lead_id,
            mode="live",
            technical_status=status,
            provider_status=status,
            disconnection_reason=reason,
            retell_call_id=call_id,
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


def test_permission_denied_is_not_missed_call():
    attempt = CallAttempt(
        public_id="x",
        client_token="y",
        lead_id=1,
        technical_status="not_connected",
        provider_status="not_connected",
        disconnection_reason="telephony_provider_permission_denied",
    )
    assert is_unanswered_no_answer(attempt) is False


def test_voicemail_schedules_sms_after_two_minutes(tmp_path):
    app, settings = _app(tmp_path)
    client = TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_policy(session, settings, {"enabled": True, "delay_minutes_after_no_answer": 2})
        update_vm(session, {"allow_sms_after_voicemail": True, "callback_number_e164": "+13472014234", "enabled": True})
    _seed_attempt(app, lead_id, reason="voicemail_reached", status="ended")
    assert _post_ended(client, reason="voicemail_reached", status="ended").status_code == 204
    with app.state.session_factory() as session:
        msgs = list(session.query(MessageAttempt))
        jobs = list(session.query(Job).filter_by(job_type="follow_up_message"))
        assert len(msgs) == 1
        assert len(jobs) == 1
        assert msgs[0].status == "scheduled"
        assert "+13472014234" in msgs[0].body
        assert "inquiry" not in msgs[0].body.lower()
        delta = (
            jobs[0].run_at.replace(tzinfo=None) - utcnow().replace(tzinfo=None)
        ).total_seconds()
        assert 90 <= delta <= 150


def test_no_answer_schedules_without_voicemail_claim(tmp_path):
    app, settings = _app(tmp_path)
    client = TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_policy(session, settings, {"enabled": True, "delay_minutes_after_no_answer": 2})
    _seed_attempt(app, lead_id, reason="dial_no_answer", status="not_connected")
    assert _post_ended(client, reason="dial_no_answer", status="not_connected").status_code == 204
    with app.state.session_factory() as session:
        attempt = session.query(CallAttempt).one()
        msg = session.query(MessageAttempt).one()
        assert attempt.voicemail_detected is False
        assert attempt.voicemail_left is False
        assert "voicemail" not in msg.body.lower()


def test_answered_live_does_not_schedule_sms(tmp_path):
    app, settings = _app(tmp_path)
    client = TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_policy(session, settings, {"enabled": True})
    _seed_attempt(app, lead_id, reason="user_hangup", status="ended")
    assert _post_ended(client, reason="user_hangup", status="ended").status_code == 204
    with app.state.session_factory() as session:
        assert session.query(MessageAttempt).count() == 0


def test_permission_denied_does_not_schedule_sms(tmp_path):
    app, settings = _app(tmp_path)
    client = TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_policy(session, settings, {"enabled": True})
    _seed_attempt(app, lead_id, reason="telephony_provider_permission_denied", status="not_connected")
    assert _post_ended(client, reason="telephony_provider_permission_denied", status="not_connected").status_code == 204
    with app.state.session_factory() as session:
        assert session.query(MessageAttempt).count() == 0


def test_duplicate_events_do_not_duplicate_schedule(tmp_path):
    app, settings = _app(tmp_path)
    client = TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_policy(session, settings, {"enabled": True})
    _seed_attempt(app, lead_id, reason="dial_no_answer", status="not_connected")
    assert _post_ended(client, reason="dial_no_answer", status="not_connected").status_code == 204
    assert _post_ended(client, reason="dial_no_answer", status="not_connected").status_code == 204
    with app.state.session_factory() as session:
        assert session.query(MessageAttempt).count() == 1
        assert session.query(Job).filter_by(job_type="follow_up_message").count() == 1


def test_unknown_lead_timezone_defers_send(tmp_path):
    app, settings = _app(tmp_path, dry_run=True)
    lead_id = add_lead(app, contact_permission="granted", timezone_name="")
    with app.state.session_factory() as session:
        update_policy(session, settings, {"enabled": True, "sending_hours_start": 0, "sending_hours_end": 23})
        lead = session.get(Lead, lead_id)
        assert lead is not None
        lead.timezone_name = ""
        job = Job(
            job_type="follow_up_message",
            lead_id=lead_id,
            run_at=utcnow(),
            state="claimed",
            idempotency_key="missed-sms-tz",
            payload_json="{}",
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(job)
        session.flush()
        session.add(
            MessageAttempt(
                lead_id=lead_id,
                job_id=job.id,
                status="scheduled",
                purpose="missed_call_follow_up",
                to_number=lead.phone_e164,
                body="hi",
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        session.commit()
        job_id = job.id
    with app.state.session_factory() as session:
        job = session.get(Job, job_id)
        outcome = process_follow_up_message_job(session, settings, job)
        session.commit()
        assert outcome == "defer"
        msg = session.query(MessageAttempt).one()
        assert "timezone unknown" in (msg.error_detail or "").lower()


def test_telnyx_adapter_send_maps_provider_accepted(monkeypatch):
    settings = SimpleNamespace(
        telnyx_api_key="KEY",
        telnyx_sms_from_number="+17869848504",
        telnyx_messaging_profile_id="prof",
        public_base_url="https://example.test",
    )

    def fake_post(url, headers=None, json=None, timeout=None):
        assert url.endswith("/v2/messages")
        assert json["from"] == "+17869848504"
        assert json["to"] == "+12015550123"
        assert json["type"] == "SMS"
        assert "Authorization" in headers
        return httpx.Response(
            200,
            json={"data": {"id": "msg_abc", "to": [{"status": "sent"}]}},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    result = TelnyxMessagingAdapter(settings).send(to_e164="+12015550123", body="hello", channel="sms")
    assert result.status == "provider_accepted"
    assert result.provider_message_id == "msg_abc"


def test_get_adapter_telnyx_vs_stub(tmp_path):
    s = make_settings(tmp_path, messaging_provider="telnyx", telnyx_api_key="x")
    assert isinstance(get_messaging_adapter("telnyx", s), TelnyxMessagingAdapter)
    assert get_messaging_adapter("stub", s).__class__.__name__ == "StubMessagingAdapter"


def test_sms_live_ready_requires_attestation(tmp_path):
    private, public = _keypair()
    settings = make_settings(tmp_path, **_telnyx_ready_overrides(public))
    assert sms_live_ready(settings) is True
    settings2 = make_settings(tmp_path, **{**_telnyx_ready_overrides(public), "telnyx_sms_sender_ready": False})
    assert sms_live_ready(settings2) is False
    assert any("SENDER_READY" in p for p in messaging_config_problems(settings2))


def test_telnyx_delivery_webhook_updates_status(tmp_path):
    private, public = _keypair()
    app, settings = _app(tmp_path, **_telnyx_ready_overrides(public))
    client = TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    with app.state.session_factory() as session:
        update_policy(session, settings, {"enabled": True, "sending_hours_start": 0, "sending_hours_end": 23})
        msg = MessageAttempt(
            lead_id=lead_id,
            status="provider_accepted",
            purpose="missed_call_follow_up",
            provider="telnyx",
            to_number="+12015550123",
            body="hi",
            provider_message_id="msg_delivery_1",
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(msg)
        session.commit()

    payload = {
        "data": {
            "event_type": "message.finalized",
            "payload": {
                "id": "msg_delivery_1",
                "to": [{"phone_number": "+12015550123", "status": "delivered"}],
            },
        }
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ts = str(int(utcnow().timestamp()))
    response = client.post(
        "/api/webhooks/telnyx/messaging",
        content=raw,
        headers={
            "telnyx-timestamp": ts,
            "telnyx-signature-ed25519": _sign(private, raw, ts),
        },
    )
    assert response.status_code == 204
    with app.state.session_factory() as session:
        assert session.query(MessageAttempt).one().status == "delivered"


def test_telnyx_inbound_stop_opts_out_and_cancels(tmp_path):
    private, public = _keypair()
    app, settings = _app(tmp_path, **_telnyx_ready_overrides(public))
    client = TestClient(app)
    lead_id = add_lead(app, contact_permission="granted", phone_e164="+12015550123")
    with app.state.session_factory() as session:
        update_policy(session, settings, {"enabled": True})
        job = Job(
            job_type="follow_up_message",
            lead_id=lead_id,
            run_at=utcnow() + timedelta(minutes=5),
            state="pending",
            idempotency_key="missed-sms-stop",
            payload_json="{}",
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(job)
        session.flush()
        session.add(
            MessageAttempt(
                lead_id=lead_id,
                job_id=job.id,
                status="scheduled",
                purpose="missed_call_follow_up",
                to_number="+12015550123",
                body="hi",
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        session.commit()

    payload = {
        "data": {
            "event_type": "message.received",
            "payload": {
                "from": {"phone_number": "+12015550123"},
                "text": "STOP",
            },
        }
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ts = str(int(utcnow().timestamp()))
    assert (
        client.post(
            "/api/webhooks/telnyx/messaging",
            content=raw,
            headers={
                "telnyx-timestamp": ts,
                "telnyx-signature-ed25519": _sign(private, raw, ts),
            },
        ).status_code
        == 204
    )
    with app.state.session_factory() as session:
        assert session.query(Suppression).count() == 1
        assert session.query(Job).one().state == "cancelled"
        assert session.query(MessageAttempt).one().status == "cancelled"


def test_telnyx_webhook_rejects_bad_signature(tmp_path):
    private, public = _keypair()
    app, _settings = _app(tmp_path, **_telnyx_ready_overrides(public))
    client = TestClient(app)
    raw = b'{"data":{"event_type":"message.sent","payload":{}}}'
    ts = str(int(utcnow().timestamp()))
    response = client.post(
        "/api/webhooks/telnyx/messaging",
        content=raw,
        headers={"telnyx-timestamp": ts, "telnyx-signature-ed25519": "AAAA"},
    )
    assert response.status_code == 401


def test_live_enable_forced_off_until_ready(tmp_path):
    app, settings = _app(tmp_path, dry_run=False, messaging_provider="telnyx", telnyx_api_key="x")
    with app.state.session_factory() as session:
        policy = update_policy(session, settings, {"enabled": True})
        assert policy.enabled is False


def test_verify_signature_helper_accepts_valid():
    private, public = _keypair()
    raw = b'{"ok":true}'
    ts = str(int(utcnow().timestamp()))
    verify_telnyx_signature(
        raw_body=raw,
        signature_b64=_sign(private, raw, ts),
        timestamp=ts,
        public_key_b64=public,
    )
