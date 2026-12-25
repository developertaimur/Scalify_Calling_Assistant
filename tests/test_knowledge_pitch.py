"""Knowledge & Pitch draft/version/publish tests (no live Retell publish in CI)."""

from __future__ import annotations

from scalify_calling.services.prompt_composer import compose_prompt, content_from_json, default_content


def test_draft_save_and_version_restore(client):
    first = client.get("/api/v1/knowledge-pitch")
    assert first.status_code == 200
    body = first.json()
    assert body["publish_status"] in {"draft", "failed"}
    assert "business_facts" in body["draft"]["content"]
    assert "conversation" in body["draft"]["content"]
    assert body["published"] is None

    content = body["draft"]["content"]
    content["business_facts"]["company_information"] = "Scalify Agency approved company fact."
    content["conversation"]["opening_greeting"] = "Hi {{customer_name}}, Scalify AI here — got a minute?"
    content["begin_message"] = ""
    saved = client.put("/api/v1/knowledge-pitch/draft", json={"content": content})
    assert saved.status_code == 200
    saved_body = saved.json()
    assert "Scalify Agency approved company fact." in saved_body["draft"]["content"]["business_facts"]["company_information"]
    assert saved_body["draft"]["begin_message"].startswith("Hi {{customer_name}}")

    preview = client.get("/api/v1/knowledge-pitch/preview").json()
    assert "Hard rules" in preview["general_prompt"]
    assert "Scalify Agency approved company fact." in preview["general_prompt"]


def test_publish_success_and_failure_preserve_tools(tmp_path, gateway):
    from fastapi.testclient import TestClient

    from scalify_calling.app import create_app

    from conftest import live_overrides, make_settings

    app = create_app(make_settings(tmp_path, **live_overrides()), gateway)
    client = TestClient(app)
    content = default_content()
    content["business_facts"]["company_information"] = "Verified company copy."
    client.put("/api/v1/knowledge-pitch/draft", json={"content": content})

    # Seed fingerprints empty so first publish has no conflict.
    ok = client.post("/api/v1/knowledge-pitch/publish", json={"confirm": True, "force": False})
    assert ok.status_code == 200
    payload = ok.json()
    assert payload["ok"] is True
    assert payload["publish_status"] == "published"
    assert payload["remote_verified"] is True
    assert gateway.update_llm_calls
    assert set(gateway.update_llm_calls[0]) <= {"llm_id", "general_prompt", "begin_message"}
    assert gateway.llm_state["general_tools"][0]["name"] == "end_call"

    state = client.get("/api/v1/knowledge-pitch").json()
    assert state["publish_status"] == "published"
    assert state["published"]["remote_verified"] is True

    # Conflict: remote changed outside Scalify.
    gateway.llm_state["general_prompt"] = "edited directly in Retell"
    gateway.llm_state["last_modification_timestamp"] = "999"
    content["business_facts"]["company_information"] = "Another edit."
    client.put("/api/v1/knowledge-pitch/draft", json={"content": content})
    conflict = client.post("/api/v1/knowledge-pitch/publish", json={"confirm": True, "force": False})
    assert conflict.status_code == 200
    conflict_body = conflict.json()
    assert conflict_body["ok"] is False
    assert conflict_body["conflict_detected"] is True

    # Force overwrite after operator confirms.
    forced = client.post("/api/v1/knowledge-pitch/publish", json={"confirm": True, "force": True})
    assert forced.status_code == 200
    assert forced.json()["ok"] is True
    assert gateway.llm_state["general_tools"][0]["name"] == "end_call"

    # Provider failure does not claim Published; tools remain from last successful update.
    gateway.publish_fail = True
    content["business_facts"]["company_information"] = "Will fail."
    client.put("/api/v1/knowledge-pitch/draft", json={"content": content})
    failed = client.post("/api/v1/knowledge-pitch/publish", json={"confirm": True, "force": True})
    assert failed.status_code == 200
    assert failed.json()["ok"] is False
    assert failed.json()["publish_status"] == "failed"
    assert gateway.llm_state["general_tools"][0]["type"] == "end_call"

    versions = client.get("/api/v1/knowledge-pitch/versions").json()["items"]
    assert versions
    restore = client.post(f"/api/v1/knowledge-pitch/versions/{versions[0]['id']}/restore")
    assert restore.status_code == 200
    assert restore.json()["publish_status"] == "draft"


def test_compose_keeps_facts_separate_from_instructions():
    content = default_content()
    content["business_facts"]["faqs"] = "FAQ: we do not quote prices on this call."
    content["conversation"]["busy_guidance"] = "Stop pitching when busy."
    prompt = compose_prompt(content)["general_prompt"]
    assert "## Business facts" in prompt
    assert "## Conversation instructions" in prompt
    assert "FAQ: we do not quote prices on this call." in prompt
    assert "Stop pitching when busy." in prompt
    assert "Hard rules" in prompt


def test_content_roundtrip_json():
    raw = content_from_json("{}")
    assert raw["business_facts"]["company_information"]
    assert raw["begin_message"]
