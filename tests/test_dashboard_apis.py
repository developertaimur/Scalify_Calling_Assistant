from tests.conftest import add_lead


def test_metrics_readiness_and_worker_unknown(client, app):
    metrics = client.get("/api/v1/metrics")
    assert metrics.status_code == 200
    body = metrics.json()
    assert "simulated_attempts" in body
    assert body["cost"]["status"] == "unavailable"
    assert body["worker"]["status"] == "unknown"
    readiness = client.get("/api/v1/readiness")
    assert readiness.status_code == 200
    assert readiness.json()["dry_run"] is True
    assert "api_key" not in readiness.text.lower() or "api_key_configured" in readiness.text
    assert client.get("/api/v1/ops/worker").json()["status"] == "unknown"


def test_lead_search_pagination_and_callback_patch(client, app):
    lead_id = add_lead(app)
    listed = client.get("/api/v1/search/leads", params={"page": 1, "page_size": 10})
    assert listed.status_code == 200
    assert listed.json()["total"] >= 1
    assert "call_blockers" in listed.json()["items"][0]
    created = client.post(
        "/api/v1/callbacks",
        json={"lead_id": lead_id, "preferred_window": "Tomorrow 3pm", "timezone_name": "America/New_York"},
    )
    assert created.status_code == 201
    patched = client.patch(
        f"/api/v1/callbacks/{created.json()['id']}",
        json={"status": "reviewed", "notes": "Will call back"},
    )
    assert patched.status_code == 200
    assert patched.json()["status"] == "reviewed"
    assert patched.json()["notes"] == "Will call back"


def test_campaign_preflight_dry_run_and_handoff_review(client, app):
    lead_id = add_lead(app)
    campaign = client.post(
        "/api/v1/campaigns",
        json={"name": "UI campaign", "lead_ids": [lead_id], "timezone_name": "America/New_York", "attempt_limit": 2},
    )
    assert campaign.status_code == 201
    assert campaign.json()["attempt_limit"] == 2
    cid = campaign.json()["id"]
    preflight = client.get(f"/api/v1/campaigns/{cid}/preflight")
    assert preflight.status_code == 200
    assert preflight.json()["dry_run"] is True
    assert preflight.json()["can_start"] is False
    assert "DRY_RUN" in preflight.json()["start_blocked_reason"]
    detail = client.get(f"/api/v1/campaigns/{cid}")
    assert detail.status_code == 200
    assert detail.json()["counts"]["total"] == 1
    handoff = client.post(
        "/api/v1/handoffs",
        json={
            "lead_id": lead_id,
            "customer_name": "Casey",
            "service_requested": "website_development",
            "main_need": "Site",
            "transfer_permission": True,
        },
    )
    assert handoff.status_code == 201
    hid = handoff.json()["id"]
    listed = client.get("/api/v1/handoffs", params={"needs_attention": True})
    assert any(item["id"] == hid for item in listed.json())
    reviewed = client.patch(f"/api/v1/handoffs/{hid}/reviewed")
    assert reviewed.status_code == 200
    assert reviewed.json()["reviewed_at"] is not None


def test_sms_policy_stays_disabled_on_stub(client):
    got = client.get("/api/v1/sms/policy")
    assert got.status_code == 200
    assert got.json()["enabled"] is False
    assert got.json()["provider_configured"] is False
    put = client.put("/api/v1/sms/policy", json={"enabled": True, "template_body": "Hello"})
    assert put.status_code == 200
    assert put.json()["enabled"] is False
    assert put.json()["template_body"] == "Hello"
