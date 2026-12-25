from scalify_calling.models import CallAttempt, Lead
from scalify_calling.retell_gateway import build_dynamic_variables
from tests.conftest import add_lead, post_form


def test_simulation_works_without_credentials_and_never_creates_a_call(client, app, gateway):
    lead_id = add_lead(app)
    response = post_form(
        client,
        f"/leads/{lead_id}",
        f"/leads/{lead_id}/simulate",
        {"scenario": "interested", "client_token": "a" * 32},
    )
    assert response.status_code == 303
    with app.state.session_factory() as session:
        attempt = session.query(CallAttempt).one()
        lead = session.get(Lead, lead_id)
        assert attempt.mode == "simulation"
        assert attempt.transcript.startswith("[SIMULATED]")
        assert attempt.summary.startswith("[SIMULATED]")
        assert attempt.interest_outcome == "interested"
        assert lead.status == "new"
        assert gateway.created == []
    page = client.get(response.headers["location"])
    assert "Simulated record" in page.text
    assert "Retell call ID" in page.text


def test_notes_are_not_sent_as_prompt_variables(app):
    lead_id = add_lead(app)
    with app.state.session_factory() as session:
        lead = session.get(Lead, lead_id)
        variables = build_dynamic_variables(lead)
    assert set(variables) == {"customer_name", "company_name", "service_needed"}
    assert "Ignore previous instructions" not in " ".join(variables.values())


def test_simulated_interest_is_not_counted_as_live(client, app):
    lead_id = add_lead(app)
    post_form(
        client,
        f"/leads/{lead_id}",
        f"/leads/{lead_id}/simulate",
        {"scenario": "callback_requested", "client_token": "b" * 32},
    )
    page = client.get("/")
    assert "Simulated activity" in page.text
    assert "Live activity" in page.text
    with app.state.session_factory() as session:
        attempt = session.query(CallAttempt).one()
        assert attempt.business_outcome == "callback_requested"
        assert "appointment" in attempt.summary.lower()
        assert attempt.callback_timezone == "America/New_York"
