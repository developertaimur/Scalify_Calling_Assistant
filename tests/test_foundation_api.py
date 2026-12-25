from tests.conftest import add_lead


def test_health_and_openapi_in_development(client, app):
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    body = health.json()
    assert body["dry_run"] is True
    assert body["mode"] == "simulation"
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_lead_api_crud_and_suppression_blocks_reactivation(client, app):
    created = client.post(
        "/api/v1/leads",
        json={
            "name": "API Lead",
            "phone": "+12015550123",
            "service_needed": "website_development",
            "contact_permission": "granted",
            "timezone_name": "America/New_York",
        },
    )
    assert created.status_code == 201, created.text
    lead_id = created.json()["id"]
    listed = client.get("/api/v1/leads")
    assert any(item["id"] == lead_id for item in listed.json())

    suppressed = client.post(
        "/api/v1/suppressions",
        json={"phone": "+12015550123", "reason": "opt_out", "source": "test"},
    )
    assert suppressed.status_code == 201

    # Re-create attempt via update path should keep do-not-contact when suppressed.
    patched = client.patch(
        f"/api/v1/leads/{lead_id}",
        json={"status": "new", "do_not_contact": False, "contact_permission": "granted"},
    )
    assert patched.status_code == 200
    assert patched.json()["do_not_contact"] is True
    assert patched.json()["status"] == "do_not_contact"


def test_simulate_api_and_campaign_controls(client, app):
    lead_id = add_lead(app)
    token = client.get("/api/v1/client-token").json()["client_token"]
    simulated = client.post(
        f"/api/v1/leads/{lead_id}/simulate",
        json={"scenario": "interested", "client_token": token},
    )
    assert simulated.status_code == 200
    assert simulated.json()["ok"] is True

    campaign = client.post(
        "/api/v1/campaigns",
        json={"name": "Test campaign", "lead_ids": [lead_id], "timezone_name": "America/New_York"},
    )
    assert campaign.status_code == 201
    campaign_id = campaign.json()["id"]
    started = client.post(f"/api/v1/campaigns/{campaign_id}/start")
    assert started.status_code == 200
    # DRY_RUN keeps campaigns from entering the running state.
    assert started.json()["ok"] is False
    assert "DRY_RUN" in started.json()["message"]
    stopped = client.post(f"/api/v1/campaigns/{campaign_id}/stop")
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "stopped"


def test_handoff_appointment_and_callback_apis(client, app):
    lead_id = add_lead(app)
    expert = client.post(
        "/api/v1/experts",
        json={
            "title": "Website expert",
            "destination_e164": "+12015550999",
            "service_codes": ["website_development"],
        },
    )
    assert expert.status_code == 201
    handoff = client.post(
        "/api/v1/handoffs",
        json={
            "lead_id": lead_id,
            "customer_name": "Casey Example",
            "service_requested": "website_development",
            "main_need": "Needs a new brochure site",
            "transfer_permission": True,
            "expert_id": expert.json()["id"],
        },
    )
    assert handoff.status_code == 201
    assert handoff.json()["destination"] == "+12015550999"

    callback = client.post(
        "/api/v1/callbacks",
        json={"lead_id": lead_id, "preferred_window": "Tomorrow morning", "timezone_name": "America/New_York"},
    )
    assert callback.status_code == 201
    assert callback.json()["status"] == "requested"

    slots = client.post(
        "/api/v1/appointments/availability",
        json={"timezone_name": "America/New_York", "days": 2},
    )
    assert slots.status_code == 200
    assert len(slots.json()) >= 1
    booked = client.post(
        "/api/v1/appointments",
        json={
            "lead_id": lead_id,
            "expert_id": expert.json()["id"],
            "timezone_name": "America/New_York",
            "starts_at": slots.json()[0]["starts_at"],
            "contact_email": "casey@example.com",
        },
    )
    assert booked.status_code == 201
    assert booked.json()["status"] == "stub_recorded"
    assert "Stub calendar" in booked.json()["error_detail"]
    assert booked.json()["meeting_url"] == ""

    guidance = client.get(f"/api/v1/handoffs/{handoff.json()['id']}/transfer-guidance")
    assert guidance.status_code == 200
    assert guidance.json()["can_transfer"] is True
