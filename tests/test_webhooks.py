import json

from retell.lib.webhook_auth import symmetric

from scalify_calling.app import create_app
from scalify_calling.models import CallAttempt, Lead, LiveCallLock, WebhookDelivery
from scalify_calling.retell_gateway import RetellGateway
from scalify_calling.timeutil import utcnow
from tests.conftest import make_settings


def _app(tmp_path, api_key="unit-test-key"):
    settings = make_settings(tmp_path, retell_api_key=api_key, dry_run=True)
    return create_app(settings, RetellGateway(settings))


def _seed(app):
    now = utcnow()
    with app.state.session_factory() as session:
        lead = Lead(
            name="Casey Example",
            phone_e164="+12015550123",
            phone_input="+12015550123",
            phone_region="US",
            company="Example Co",
            service_needed="website_development",
            notes="private",
            contact_permission="granted",
            permission_source="",
            do_not_contact=False,
            status="new",
            example_record=False,
            created_at=now,
            updated_at=now,
        )
        session.add(lead)
        session.flush()
        attempt = CallAttempt(
            public_id="ca" + "1" * 32,
            client_token="1" * 32,
            lead_id=lead.id,
            mode="live",
            technical_status="ongoing",
            provider_status="ongoing",
            business_outcome="pending",
            interest_outcome="pending",
            retell_call_id="call_webhook_1",
            from_number="+12015550123",
            to_number="+12015550123",
            service_requested="website_development",
            transcript="kept",
            analysis_state="pending",
            created_at=now,
            updated_at=now,
        )
        session.add(attempt)
        session.flush()
        lock = session.get(LiveCallLock, 1)
        lock.call_attempt_id = attempt.id
        session.commit()
        return attempt.id, lead.id


def _post(client, body: dict, signature: str | None):
    raw = json.dumps(body, separators=(",", ":"))
    headers = {}
    if signature is not None:
        headers["x-retell-signature"] = signature
    return client.post("/api/webhooks/retell", content=raw, headers=headers)


def test_invalid_signature_is_rejected(tmp_path):
    app = _app(tmp_path)
    client = __import__("fastapi").testclient.TestClient(app)
    attempt_id, _lead_id = _seed(app)
    response = _post(
        client,
        {"event": "call_ended", "call": {"call_id": "call_webhook_1", "call_status": "ended"}},
        "v=1,d=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    )
    assert response.status_code == 401
    with app.state.session_factory() as session:
        assert session.query(WebhookDelivery).count() == 0
        assert session.get(CallAttempt, attempt_id).transcript == "kept"


def test_missing_api_key_fails_closed(tmp_path):
    app = _app(tmp_path, api_key="")
    client = __import__("fastapi").testclient.TestClient(app)
    raw = '{"event":"call_ended","call":{"call_id":"x","call_status":"ended"}}'
    signature = symmetric["sign"](raw, "unit-test-key")
    response = client.post(
        "/api/webhooks/retell",
        content=raw,
        headers={"x-retell-signature": signature},
    )
    assert response.status_code == 401


def test_duplicate_and_out_of_order_events(tmp_path):
    app = _app(tmp_path)
    client = __import__("fastapi").testclient.TestClient(app)
    attempt_id, lead_id = _seed(app)
    key = "unit-test-key"

    def send(payload: dict):
        raw = json.dumps(payload, separators=(",", ":"))
        signature = symmetric["sign"](raw, key)
        response = client.post(
            "/api/webhooks/retell",
            content=raw,
            headers={"x-retell-signature": signature},
        )
        assert response.status_code == 204
        return response

    send(
        {
            "event": "call_started",
            "call": {
                "call_id": "call_webhook_1",
                "call_status": "registered",
                "metadata": {"lead_id": str(lead_id), "call_attempt_id": "ca" + "1" * 32},
            },
        }
    )
    with app.state.session_factory() as session:
        attempt = session.get(CallAttempt, attempt_id)
        assert attempt.technical_status == "ongoing"
        assert attempt.transcript == "kept"

    send(
        {
            "event": "call_ended",
            "call": {
                "call_id": "call_webhook_1",
                "call_status": "ended",
                "transcript": "full transcript",
                "disconnection_reason": "user_hangup",
                "duration_ms": 12000,
            },
        }
    )
    send(
        {
            "event": "call_ended",
            "call": {
                "call_id": "call_webhook_1",
                "call_status": "ended",
                "transcript": "duplicate should not replace",
            },
        }
    )
    send(
        {
            "event": "call_analyzed",
            "call": {
                "call_id": "call_webhook_1",
                "call_status": "ended",
                "call_analysis": {
                    "call_summary": "The customer asked for website help.",
                    "user_sentiment": "Positive",
                    "call_successful": True,
                    "custom_analysis_data": {
                        "customer_interest": "interested",
                        "callback_preference": "Thursday afternoon",
                        "callback_timezone": "America/Los_Angeles",
                    },
                },
            },
        }
    )
    with app.state.session_factory() as session:
        attempt = session.get(CallAttempt, attempt_id)
        lead = session.get(Lead, lead_id)
        lock = session.get(LiveCallLock, 1)
        assert attempt.technical_status == "ended"
        assert attempt.transcript == "full transcript"
        assert attempt.summary == "The customer asked for website help."
        # Analysis included a callback preference without request_callback tool —
        # board safety net promotes to callback_requested (preference is retained).
        assert attempt.interest_outcome == "callback_requested"
        assert attempt.callback_preference == "Thursday afternoon"
        assert attempt.callback_timezone == "America/Los_Angeles"
        assert lead.status == "callback_requested"
        assert lock.call_attempt_id is None
        assert session.query(WebhookDelivery).count() == 3


def test_sentiment_alone_does_not_mark_interest(tmp_path):
    app = _app(tmp_path)
    client = __import__("fastapi").testclient.TestClient(app)
    attempt_id, lead_id = _seed(app)
    payload = {
        "event": "call_analyzed",
        "call": {
            "call_id": "call_webhook_1",
            "call_status": "ended",
            "call_analysis": {
                "call_summary": "The call finished.",
                "user_sentiment": "Positive",
                "call_successful": True,
                "custom_analysis_data": {},
            },
        },
    }
    raw = json.dumps(payload, separators=(",", ":"))
    response = client.post(
        "/api/webhooks/retell",
        content=raw,
        headers={"x-retell-signature": symmetric["sign"](raw, "unit-test-key")},
    )
    assert response.status_code == 204
    with app.state.session_factory() as session:
        attempt = session.get(CallAttempt, attempt_id)
        lead = session.get(Lead, lead_id)
        assert attempt.interest_outcome == "unknown"
        assert attempt.summary == "The call finished."
        assert lead.status == "new"


def test_missing_signature_is_rejected(tmp_path):
    app = _app(tmp_path)
    client = __import__("fastapi").testclient.TestClient(app)
    _seed(app)
    response = _post(
        client,
        {"event": "call_ended", "call": {"call_id": "call_webhook_1", "call_status": "ended"}},
        None,
    )
    assert response.status_code == 401
    assert app.state.gateway.classify_webhook_signature("{}", None) == "missing_signature"


def test_webhook_bypasses_dashboard_auth_when_required(tmp_path):
    settings = make_settings(
        tmp_path,
        retell_api_key="unit-test-key",
        dry_run=True,
        require_auth_for_api=True,
        auth_required=True,
        default_admin_password="test-password-123",
    )
    app = create_app(settings, RetellGateway(settings))
    client = __import__("fastapi").testclient.TestClient(app)
    protected = client.get("/api/v1/leads")
    assert protected.status_code == 401
    assert "Authentication required" in protected.json()["message"]
    raw = json.dumps(
        {"event": "call_ended", "call": {"call_id": "auth_bypass_probe", "call_status": "ended"}},
        separators=(",", ":"),
    )
    webhook = client.post(
        "/api/webhooks/retell",
        content=raw,
        headers={"x-retell-signature": symmetric["sign"](raw, "unit-test-key")},
    )
    assert webhook.status_code == 204


def test_proxy_reads_chunked_body_unchanged():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "scripts" / "webhook_tunnel_proxy.py"
    spec = importlib.util.spec_from_file_location("webhook_tunnel_proxy", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    Handler = module.Handler

    class _Fake:
        def __init__(self, payload: bytes):
            self.rfile = __import__("io").BytesIO(
                f"{len(payload):x}\r\n".encode() + payload + b"\r\n0\r\n\r\n"
            )
            self.headers = {"Transfer-Encoding": "chunked"}

        _read_chunked = Handler._read_chunked
        _read_body = Handler._read_body

    payload = b'{"event":"call_ended","call":{"call_id":"chunk"}}'
    assert _Fake(payload)._read_body() == payload
