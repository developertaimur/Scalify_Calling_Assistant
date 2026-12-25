"""Interested-but-busy callback tool, timezone storage, duplicates, opt-out cancel."""

from __future__ import annotations

import json
from datetime import timedelta
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from retell.lib.webhook_auth import symmetric

from scalify_calling.app import create_app
from scalify_calling.call_service import merge_provider_snapshot
from scalify_calling.models import CallAttempt, CallbackRequest, Lead
from scalify_calling.retell_gateway import RetellGateway
from scalify_calling.services.appointment_service import (
    parse_preferred_local_datetime,
    serialize_callback,
)
from scalify_calling.timeutil import utcnow
from tests.conftest import add_lead, make_settings


def _app(tmp_path, **overrides):
    base = {"retell_api_key": "unit-test-key", "dry_run": True}
    base.update(overrides)
    settings = make_settings(tmp_path, **base)
    return create_app(settings, RetellGateway(settings)), settings


def _seed_live_attempt(app, lead_id: int, call_id: str = "call_cb_1"):
    now = utcnow()
    with app.state.session_factory() as session:
        attempt = CallAttempt(
            public_id="ca" + "7" * 32,
            client_token="7" * 32,
            lead_id=lead_id,
            mode="live",
            technical_status="ended",
            provider_status="ended",
            retell_call_id=call_id,
            to_number="+12015550123",
            service_requested="website_development",
            interest_outcome="pending",
            business_outcome="pending",
            analysis_state="pending",
            created_at=now,
            updated_at=now,
        )
        session.add(attempt)
        session.commit()
        return attempt.id


def _tool_post(client, path: str, payload: dict):
    raw = json.dumps(payload, separators=(",", ":"))
    return client.post(
        path,
        content=raw,
        headers={"x-retell-signature": symmetric["sign"](raw, "unit-test-key")},
    )


def test_parse_preferred_local_to_utc():
    utc_dt = parse_preferred_local_datetime("2026-11-04 15:00", "America/New_York")
    local = utc_dt.astimezone(ZoneInfo("America/New_York"))
    assert local.hour == 15
    assert local.day == 4


def test_request_callback_saves_and_is_idempotent(tmp_path):
    app, _settings = _app(tmp_path)
    client = TestClient(app)
    lead_id = add_lead(app, contact_permission="granted", timezone_name="America/New_York")
    attempt_id = _seed_live_attempt(app, lead_id)
    payload = {
        "name": "request_callback",
        "args": {
            "preferred_datetime_local": "2026-11-04 15:00",
            "timezone_name": "America/New_York",
            "preferred_window": "tomorrow at 3pm Eastern",
            "service_requested": "website_development",
            "main_requirement": "Need a new marketing site",
            "conversation_summary": "Interested but in a meeting; asked for afternoon callback.",
            "idempotency_key": "cb-test-1",
        },
        "call": {"call_id": "call_cb_1"},
    }
    first = _tool_post(client, "/api/retell/tools/request_callback", payload)
    assert first.status_code == 200
    body = first.json()
    assert body["ok"] is True
    assert body["duplicate"] is False
    assert body["callback_id"]

    second = _tool_post(client, "/api/retell/tools/request_callback", payload)
    assert second.status_code == 200
    assert second.json()["ok"] is True
    assert second.json()["duplicate"] is True
    assert second.json()["callback_id"] == body["callback_id"]

    with app.state.session_factory() as session:
        assert session.query(CallbackRequest).count() == 1
        row = session.query(CallbackRequest).one()
        assert row.preferred_at is not None
        assert row.timezone_name == "America/New_York"
        assert row.service_requested == "website_development"
        assert row.main_requirement.startswith("Need a new")
        attempt = session.get(CallAttempt, attempt_id)
        assert attempt is not None
        assert attempt.interest_outcome == "callback_requested"
        lead = session.get(Lead, lead_id)
        assert lead is not None
        assert lead.status == "callback_requested"
        serialized = serialize_callback(session, row)
        assert serialized["outcome_label"] == "Interested — callback requested"
        assert serialized["lead_phone"]


def test_request_callback_fails_without_timezone(tmp_path):
    app, _settings = _app(tmp_path)
    client = TestClient(app)
    lead_id = add_lead(app, contact_permission="granted", timezone_name=None)
    with app.state.session_factory() as session:
        lead = session.get(Lead, lead_id)
        assert lead is not None
        lead.timezone_name = None
        session.commit()
    _seed_live_attempt(app, lead_id)
    response = _tool_post(
        client,
        "/api/retell/tools/request_callback",
        {
            "name": "request_callback",
            "args": {
                "preferred_datetime_local": "2026-11-04 15:00",
                "preferred_window": "tomorrow afternoon",
            },
            "call": {"call_id": "call_cb_1"},
        },
    )
    assert response.status_code == 200
    assert response.json()["ok"] is False
    with app.state.session_factory() as session:
        assert session.query(CallbackRequest).count() == 0


def test_opt_out_cancels_pending_callback(tmp_path):
    app, _settings = _app(tmp_path)
    client = TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    _seed_live_attempt(app, lead_id)
    assert (
        _tool_post(
            client,
            "/api/retell/tools/request_callback",
            {
                "name": "request_callback",
                "args": {
                    "preferred_datetime_local": "2026-11-05 10:00",
                    "timezone_name": "America/New_York",
                    "preferred_window": "Thursday morning",
                    "idempotency_key": "cb-cancel-1",
                },
                "call": {"call_id": "call_cb_1"},
            },
        ).json()["ok"]
        is True
    )
    opt = _tool_post(
        client,
        "/api/retell/tools/opt_out",
        {"name": "opt_out", "args": {}, "call": {"call_id": "call_cb_1"}},
    )
    assert opt.status_code == 200
    assert opt.json()["ok"] is True
    with app.state.session_factory() as session:
        assert session.query(CallbackRequest).one().status == "cancelled"


def test_analysis_does_not_overwrite_tool_callback(tmp_path):
    app, _settings = _app(tmp_path)
    client = TestClient(app)
    lead_id = add_lead(app, contact_permission="granted")
    attempt_id = _seed_live_attempt(app, lead_id)
    assert (
        _tool_post(
            client,
            "/api/retell/tools/request_callback",
            {
                "name": "request_callback",
                "args": {
                    "preferred_datetime_local": "2026-11-06 11:00",
                    "timezone_name": "America/Chicago",
                    "preferred_window": "Friday 11am Central",
                    "idempotency_key": "cb-protect-1",
                },
                "call": {"call_id": "call_cb_1"},
            },
        ).json()["ok"]
        is True
    )
    with app.state.session_factory() as session:
        attempt = session.get(CallAttempt, attempt_id)
        assert attempt is not None
        merge_provider_snapshot(
            session,
            attempt,
            {
                "call_id": "call_cb_1",
                "call_status": "ended",
                "call_analysis": {
                    "call_summary": "Final provider summary after the call.",
                    "custom_analysis_data": {
                        "customer_interest": "not_interested",
                        "callback_preference": "overwrite me",
                        "callback_timezone": "America/Los_Angeles",
                    },
                },
            },
            event="call_analyzed",
        )
        session.commit()
        attempt = session.get(CallAttempt, attempt_id)
        assert attempt is not None
        assert attempt.summary == "Final provider summary after the call."
        assert attempt.interest_outcome == "callback_requested"
        assert attempt.callback_preference == "Friday 11am Central"
        assert attempt.callback_timezone == "America/Chicago"
        row = session.query(CallbackRequest).one()
        assert row.timezone_name == "America/Chicago"
        assert "Final provider summary" in row.conversation_summary


def test_callbacks_api_lists_enriched_rows(tmp_path):
    app, _settings = _app(tmp_path)
    client = TestClient(app)
    lead_id = add_lead(app, contact_permission="granted", name="Busy Buyer")
    _seed_live_attempt(app, lead_id)
    assert (
        _tool_post(
            client,
            "/api/retell/tools/request_callback",
            {
                "name": "request_callback",
                "args": {
                    "preferred_datetime_local": (utcnow() + timedelta(days=1)).astimezone(
                        ZoneInfo("America/New_York")
                    ).strftime("%Y-%m-%d %H:%M"),
                    "timezone_name": "America/New_York",
                    "preferred_window": "tomorrow",
                    "idempotency_key": "cb-list-1",
                },
                "call": {"call_id": "call_cb_1"},
            },
        ).json()["ok"]
        is True
    )
    listed = client.get("/api/v1/callbacks")
    assert listed.status_code == 200
    rows = listed.json()
    assert len(rows) == 1
    assert rows[0]["lead_name"] == "Busy Buyer"
    assert rows[0]["outcome_label"] == "Interested — callback requested"
    assert rows[0]["upcoming"] is True

    call = client.get("/api/v1/calls/1")
    # attempt id may not be 1 if other fixtures — fetch from DB
    with app.state.session_factory() as session:
        attempt_id = session.query(CallAttempt).one().id
    call = client.get(f"/api/v1/calls/{attempt_id}")
    assert call.status_code == 200
    payload = call.json()
    assert payload["outcome_label"] == "Interested — callback requested"
    assert payload["callback"]["preferred_window"] == "tomorrow"
