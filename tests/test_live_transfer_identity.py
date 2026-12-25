"""Focused tests for live status, provisional summaries, transfer diagnosis, Amy/Jim naming."""

from __future__ import annotations

from scalify_calling.models import CallAttempt, Expert, Lead, ServiceRoute
from scalify_calling.services.handoff_service import handoff_transfer_guidance, save_handoff
from scalify_calling.services.live_call_status import map_live_status
from scalify_calling.services.operator_settings_service import (
    get_or_create_settings,
    specialist_spoken_name,
    update_settings,
)
from scalify_calling.services.prompt_composer import compose_prompt, default_content
from scalify_calling.services.provisional_summary_service import maybe_update_provisional_summary
from scalify_calling.services.transfer_diagnosis import diagnose_transfer
from scalify_calling.timeutil import utcnow
from tests.conftest import add_lead


def test_map_live_status_ordering():
    a = CallAttempt(
        public_id="ca1",
        client_token="tok1" + "x" * 20,
        lead_id=1,
        mode="live",
        technical_status="dispatching",
        business_outcome="pending",
        to_number="+13472014234",
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    assert map_live_status(a) == "Queued"
    a.technical_status = "registered"
    assert map_live_status(a) == "Dialing"
    a.technical_status = "ongoing"
    assert map_live_status(a) == "Connected"
    a.transfer_status = "started"
    assert map_live_status(a) == "Transferring"
    a.technical_status = "ended"
    a.transfer_status = "not_requested"
    assert map_live_status(a) == "Ended"
    a.technical_status = "closed_unconfirmed"
    a.retell_call_id = None
    assert map_live_status(a) == "Failed"


def test_provisional_replaced_conceptually_by_final(app):
    lead_id = add_lead(app, phone_e164="+13472014234", phone_input="+13472014234")
    with app.state.session_factory() as session:
        attempt = CallAttempt(
            public_id="ca2",
            client_token="tok2" + "x" * 20,
            lead_id=lead_id,
            mode="live",
            technical_status="ongoing",
            business_outcome="pending",
            to_number="+13472014234",
            transcript="Agent: Hi\nUser: I need a website for clothing.\nAgent: Sure.\nUser: Can you help with ecommerce?",
            analysis_state="pending",
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(attempt)
        session.commit()
        assert maybe_update_provisional_summary(session, attempt) is True
        session.commit()
        session.refresh(attempt)
        assert attempt.provisional_summary
        attempt.summary = "Final analysis summary about ecommerce clothing site."
        attempt.analysis_state = "received"
        session.commit()
        attempt.transcript += "\nUser: More detail about sizes."
        assert maybe_update_provisional_summary(session, attempt) is False


def test_transfer_success_not_inferred_from_handoff_alone(app):
    lead_id = add_lead(app)
    with app.state.session_factory() as session:
        expert = Expert(
            title="Sales specialist",
            display_name="Jim",
            destination_e164="+12142179754",
            destination_kind="phone",
            active=True,
            notes="",
            created_at=utcnow(),
        )
        session.add(expert)
        session.flush()
        session.add(ServiceRoute(service_code="website_development", expert_id=expert.id, active=True))
        attempt = CallAttempt(
            public_id="ca3",
            client_token="tok3" + "x" * 20,
            lead_id=lead_id,
            mode="live",
            technical_status="ongoing",
            business_outcome="pending",
            to_number="+12015550123",
            service_requested="website_development",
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
                "customer_name": "Test",
                "service_requested": "website_development",
                "main_need": "ecommerce",
                "transfer_permission": True,
            },
        )
        session.refresh(attempt)
        assert summary.destination == "+12142179754"
        assert attempt.transfer_status == "requested"
        assert attempt.transfer_status != "bridged"
        guidance = handoff_transfer_guidance(summary, specialist_spoken="Jim")
        assert guidance["can_transfer"] is True
        assert guidance["next_action"] == "transfer_call"


def test_transfer_failure_without_destination(app):
    lead_id = add_lead(app)
    with app.state.session_factory() as session:
        attempt = CallAttempt(
            public_id="ca4",
            client_token="tok4" + "x" * 20,
            lead_id=lead_id,
            mode="live",
            technical_status="ongoing",
            business_outcome="pending",
            to_number="+12015550123",
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(attempt)
        session.commit()
        save_handoff(
            session,
            {
                "lead_id": lead_id,
                "call_attempt_id": attempt.id,
                "customer_name": "Test",
                "service_requested": "website_development",
                "transfer_permission": True,
            },
        )
        session.refresh(attempt)
        assert attempt.transfer_status == "failed"
        assert "destination" in attempt.transfer_failure_reason.lower()


def test_amy_jim_shared_queue_handling(app):
    with app.state.session_factory() as session:
        row = get_or_create_settings(session)
        assert row.agent_display_name == "Amy"
        update_settings(
            session,
            {
                "agent_display_name": "Amy",
                "specialist_name": "Jim",
                "specialist_named_person": True,
                "shared_sales_queue": False,
            },
        )
        row = get_or_create_settings(session)
        assert specialist_spoken_name(row) == "Jim"
        update_settings(session, {"shared_sales_queue": True})
        row = get_or_create_settings(session)
        assert specialist_spoken_name(row) == "our specialist"
        prompt = compose_prompt(
            default_content(),
            agent_display_name="Amy",
            specialist_spoken_name=specialist_spoken_name(row),
        )["general_prompt"]
        assert "My name is Amy" in prompt
        assert "our specialist" in prompt
        assert "automated receptionist" in prompt.lower() or "call-screening" in prompt.lower()


def test_receptionist_loop_limit_in_prompt():
    prompt = compose_prompt(default_content())["general_prompt"]
    assert "two connection requests" in prompt.lower()
    assert "opt_out" in prompt


def test_diagnosis_detects_missing_save_handoff(app):
    lead_id = add_lead(app)
    with app.state.session_factory() as session:
        expert = Expert(
            title="Sales",
            display_name="Jim",
            destination_e164="+12142179754",
            destination_kind="phone",
            active=True,
            notes="",
            created_at=utcnow(),
        )
        session.add(expert)
        session.commit()
        attempt = CallAttempt(
            public_id="ca5",
            client_token="tok5" + "x" * 20,
            lead_id=lead_id,
            mode="live",
            technical_status="ended",
            business_outcome="callback_requested",
            to_number="+12015550123",
            transcript=(
                "Agent: Would you like me to connect you with our website development expert?\n"
                "User: Yeah. Sure.\n"
                "Agent: I’m sorry, I can’t connect you directly right now.\n"
            ),
            transfer_status="not_requested",
            retell_agent_version="3",
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(attempt)
        session.commit()
        report = diagnose_transfer(session, app.state.settings, gateway=None)
        assert report["customer_agreed_to_transfer"] is True
        assert report["save_handoff_invoked"] is False
        assert "save_handoff" in report["primary_cause"]


def test_lead_live_endpoint(client, app):
    lead_id = add_lead(app)
    res = client.get(f"/api/v1/leads/{lead_id}/live")
    assert res.status_code == 200
    body = res.json()
    assert body["live_status"] in {"Idle", "Ended", "Failed", "Queued", "Dialing", "Connected", "Transferring"}
    assert body["lead"]["id"] == lead_id
    assert "event_seq" in body


def test_sse_stream_hello_and_snapshot(client, app):
    lead_id = add_lead(app)
    with client.stream("GET", f"/api/v1/leads/{lead_id}/live/stream") as res:
        assert res.status_code == 200
        assert "text/event-stream" in res.headers.get("content-type", "")
        buf = ""
        for chunk in res.iter_text():
            buf += chunk
            if "event: lead_live" in buf or "event: stream_end" in buf:
                break
            if len(buf) > 8000:
                break
    assert "event: hello" in buf
    assert "event: lead_live" in buf or "event: stream_end" in buf


def test_handoff_guidance_callback_fallback_when_no_destination(app):
    lead_id = add_lead(app)
    with app.state.session_factory() as session:
        attempt = CallAttempt(
            public_id="ca6",
            client_token="tok6" + "x" * 20,
            lead_id=lead_id,
            mode="live",
            technical_status="ongoing",
            business_outcome="pending",
            to_number="+12015550123",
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
                "customer_name": "Test",
                "service_requested": "website_development",
                "transfer_permission": True,
            },
        )
        guidance = handoff_transfer_guidance(summary)
        assert guidance["can_transfer"] is False
        assert guidance["next_action"] == "request_callback"
        assert "request_callback" in guidance["fallback"]
