"""Focused tests for the optional GLM Custom LLM live test path."""

from __future__ import annotations

from fastapi.testclient import TestClient

from scalify_calling.adapters.glm_live import glm_tool_definitions
from scalify_calling.app import create_app
from scalify_calling.call_service import initiate_live_call, new_client_token
from scalify_calling.config import (
    glm_live_config_problems,
    glm_live_selectable,
    glm_llm_websocket_url,
)
from tests.conftest import FakeGateway, add_lead, live_overrides, make_settings


def _glm_live_settings(tmp_path, **extra):
    base = live_overrides()
    base.update(
        {
            "retell_from_number": "+17869848504",
            "test_allowed_numbers": ("+13026160922",),
            "glm_live_enabled": True,
            "glm_api_key": "secret-glm-key",
            "glm_live_model": "glm-5.3-flashx",
            "retell_glm_test_agent_id": "agent_glm_test_999",
            "public_base_url": "https://example.trycloudflare.com",
        }
    )
    base.update(extra)
    return make_settings(tmp_path, **base)


def test_glm_env_not_analysis_and_defaults(tmp_path):
    settings = make_settings(
        tmp_path,
        glm_live_enabled=True,
        glm_api_key="secret-glm-key",
        glm_live_model="glm-5.3-flashx",
        retell_agent_id="agent_prod",
        retell_glm_test_agent_id="agent_glm_test",
        public_base_url="https://example.trycloudflare.com",
    )
    assert settings.glm_live_model == "glm-5.3-flashx"
    rendered = repr(settings)
    assert "secret-glm-key" not in rendered
    assert "glm_api_key=set" in rendered
    assert glm_live_selectable(settings) is True
    assert glm_llm_websocket_url(settings) == "wss://example.trycloudflare.com/llm-websocket"
    assert not glm_live_config_problems(settings)


def test_glm_rejects_same_agent_as_production(tmp_path):
    settings = make_settings(
        tmp_path,
        glm_live_enabled=True,
        glm_api_key="secret",
        retell_agent_id="agent_same",
        retell_glm_test_agent_id="agent_same",
        public_base_url="https://example.trycloudflare.com",
    )
    problems = glm_live_config_problems(settings)
    assert any("must differ" in p for p in problems)
    assert glm_live_selectable(settings) is False


def test_tool_definitions_cover_amy_actions():
    names = {t["function"]["name"] for t in glm_tool_definitions()}
    assert names == {"save_handoff", "transfer_call", "request_callback", "opt_out", "end_call"}


def test_manual_call_keeps_default_agent_without_flag(tmp_path, gateway):
    settings = _glm_live_settings(tmp_path)
    app = create_app(settings, gateway)
    lead_id = add_lead(app, phone_e164="+13026160922", phone_input="+13026160922")
    result = initiate_live_call(
        session_factory=app.state.session_factory,
        settings=settings,
        gateway=gateway,
        lead_id=lead_id,
        client_token=new_client_token(),
        confirm_paid=True,
        use_glm_test=False,
    )
    assert result.ok, result.error_message
    assert gateway.created[-1]["agent_id"] == settings.retell_agent_id


def test_manual_glm_flag_requires_configured_test_agent(tmp_path, gateway):
    settings = _glm_live_settings(tmp_path, retell_glm_test_agent_id="")
    app = create_app(settings, gateway)
    lead_id = add_lead(app, phone_e164="+13026160922", phone_input="+13026160922")
    result = initiate_live_call(
        session_factory=app.state.session_factory,
        settings=settings,
        gateway=gateway,
        lead_id=lead_id,
        client_token=new_client_token(),
        confirm_paid=True,
        use_glm_test=True,
    )
    assert result.ok is False
    assert result.error_code == "glm_test"
    assert gateway.created == []


def test_manual_glm_flag_uses_separate_agent(tmp_path, gateway):
    settings = _glm_live_settings(tmp_path)
    app = create_app(settings, gateway)
    lead_id = add_lead(app, phone_e164="+13026160922", phone_input="+13026160922")
    result = initiate_live_call(
        session_factory=app.state.session_factory,
        settings=settings,
        gateway=gateway,
        lead_id=lead_id,
        client_token=new_client_token(),
        confirm_paid=True,
        use_glm_test=True,
    )
    assert result.ok, result.error_message
    assert gateway.created[-1]["agent_id"] == "agent_glm_test_999"
    assert gateway.created[-1]["agent_id"] != settings.retell_agent_id


def test_readiness_endpoint_no_key_leak(tmp_path):
    settings = _glm_live_settings(tmp_path)
    app = create_app(settings, FakeGateway())
    with TestClient(app) as client:
        response = client.get("/api/v1/glm-live/readiness")
    assert response.status_code == 200
    body = response.json()
    assert body["model_configured"] == "glm-5.3-flashx"
    assert body["api_key_configured"] is True
    assert body["selectable_for_manual_calls"] is True
    assert body["live_call_ready_claim"] is False
    assert "secret-glm-key" not in response.text
    assert body["llm_websocket_url"].startswith("wss://")


def test_websocket_sends_config_when_enabled(tmp_path):
    settings = _glm_live_settings(tmp_path)
    application = create_app(settings, FakeGateway())
    with TestClient(application) as tc:
        with tc.websocket_connect("/llm-websocket/call_test_ws") as ws:
            first = ws.receive_json()
            assert first["response_type"] == "config"
            assert first["config"]["auto_reconnect"] is True


def test_proxy_allows_llm_websocket_prefix():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "scripts" / "webhook_tunnel_proxy.py"
    spec = importlib.util.spec_from_file_location("webhook_tunnel_proxy", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert "/llm-websocket/" in module.ALLOWED_PREFIXES


def test_api_live_call_body_accepts_use_glm_test(tmp_path, gateway):
    settings = _glm_live_settings(tmp_path, retell_glm_test_agent_id="")
    app = create_app(settings, gateway)
    lead_id = add_lead(app, phone_e164="+13026160922", phone_input="+13026160922")
    with TestClient(app) as client:
        token = client.get("/api/v1/client-token").json()["client_token"]
        response = client.post(
            f"/api/v1/leads/{lead_id}/call",
            json={"client_token": token, "confirm_paid": True, "use_glm_test": True},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["error_code"] == "glm_test"
