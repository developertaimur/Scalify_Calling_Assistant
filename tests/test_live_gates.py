import httpx
import retell

from scalify_calling.models import CallAttempt
from tests.conftest import add_lead, post_form


def _call(client, lead_id, token="c" * 32, **extra):
    return post_form(
        client,
        f"/leads/{lead_id}",
        f"/leads/{lead_id}/call",
        {"client_token": token, "confirm_paid": "yes", "to_number": "+19999999999", **extra},
    )


def test_live_mode_requires_complete_configuration(tmp_path, gateway):
    from scalify_calling.app import create_app
    from tests.conftest import make_settings

    application = create_app(
        make_settings(tmp_path, dry_run=False, retell_api_key="test-key-not-real"),
        gateway,
    )
    client = __import__("fastapi").testclient.TestClient(application)
    lead_id = add_lead(application)
    response = _call(client, lead_id)
    assert response.status_code == 400
    assert gateway.created == []
    assert "RETELL_AGENT_ID" in response.text or "missing" in response.text.lower() or "Live" in response.text


def test_dry_run_blocks_live_calls(client, app, gateway):
    lead_id = add_lead(app)
    response = _call(client, lead_id)
    assert response.status_code == 400
    assert "DRY_RUN" in response.text
    assert gateway.created == []


def test_allowlist_country_permission_and_dnc(live_client, live_app, gateway):
    allowed = add_lead(live_app)
    outside_allowlist = add_lead(
        live_app,
        name="Other",
        phone_e164="+12125550100",
        phone_input="+12125550100",
        phone_region="US",
    )
    wrong_country = add_lead(
        live_app,
        name="London",
        phone_e164="+442079460000",
        phone_input="+442079460000",
        phone_region="GB",
    )
    unknown = add_lead(
        live_app,
        name="Unknown",
        contact_permission="unknown",
        phone_e164="+18005550100",
        phone_input="+18005550100",
    )
    denied = add_lead(
        live_app,
        name="Denied",
        contact_permission="denied",
        phone_e164="+18005550101",
        phone_input="+18005550101",
    )
    dnc = add_lead(
        live_app,
        name="Dnc",
        do_not_contact=True,
        status="do_not_contact",
        phone_e164="+13125550100",
        phone_input="+13125550100",
    )
    fictional = add_lead(
        live_app,
        name="Fiction",
        example_record=True,
        phone_e164="+14155550100",
        phone_input="+14155550100",
    )

    assert _call(live_client, outside_allowlist, "d" * 32).status_code == 400
    assert _call(live_client, wrong_country, "e" * 32).status_code == 400
    assert _call(live_client, unknown, "f" * 32).status_code == 400
    assert _call(live_client, denied, "g" * 32).status_code == 400
    assert _call(live_client, dnc, "h" * 32).status_code == 400
    assert _call(live_client, fictional, "i" * 32).status_code == 400
    assert gateway.created == []

    missing_confirm = post_form(
        live_client,
        f"/leads/{allowed}",
        f"/leads/{allowed}/call",
        {"client_token": "j" * 32},
    )
    assert missing_confirm.status_code == 400
    assert gateway.created == []

    placed = _call(live_client, allowed, "k" * 32)
    assert placed.status_code == 303
    assert len(gateway.created) == 1
    sent = gateway.created[0]
    assert sent["to_number"] == "+12015550123"
    assert sent["from_number"] == "+12015550123"
    assert sent["agent_id"] == "agent_test_123"
    assert set(sent["variables"]) == {"customer_name", "company_name", "service_needed"}
    assert "Ignore previous instructions" not in str(sent["variables"])
    assert sent["variables"]["service_needed"] == "Website development"
    with live_app.state.session_factory() as session:
        attempt = session.query(CallAttempt).one()
        assert attempt.retell_call_id == "call_test_1"
        assert attempt.public_id == sent["idempotency_key"]
        assert attempt.mode == "live"


def test_provider_errors_are_sanitized(live_client, live_app, gateway):
    lead_id = add_lead(live_app)
    request = httpx.Request("POST", "https://api.retellai.com/v2/create-phone-call")
    response = httpx.Response(
        402,
        request=request,
        json={"message": "Trial has ended test-key-not-real"},
    )
    gateway.create_error = retell.APIStatusError(
        "Trial has ended test-key-not-real",
        response=response,
        body={"message": "Trial has ended test-key-not-real"},
    )
    result = _call(live_client, lead_id, "p" * 32)
    assert result.status_code == 303
    page = live_client.get(result.headers["location"])
    assert "test-key-not-real" not in page.text
    assert "credit" in page.text.lower() or "payment" in page.text.lower()
    with live_app.state.session_factory() as session:
        attempt = session.query(CallAttempt).one()
        assert attempt.technical_status == "failed"
        assert attempt.error_category == "insufficient_credits"
        assert "test-key-not-real" not in (attempt.error_detail or "")
