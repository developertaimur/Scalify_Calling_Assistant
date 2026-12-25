"""Inspect why live transfers fail without placing new calls."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from scalify_calling.config import Settings
from scalify_calling.models import CallAttempt, Expert, ToolInvocation
from scalify_calling.retell_gateway import RetellGateway, as_mapping, object_value
from scalify_calling.services.handoff_service import resolve_route
from scalify_calling.services.operator_settings_service import get_or_create_settings, settings_public_dict


def diagnose_transfer(session: Session, settings: Settings, gateway: RetellGateway | None = None) -> dict[str, Any]:
    """Return evidence-based transfer diagnosis from DB + optional Retell agent inspect."""
    expert = session.scalar(select(Expert).where(Expert.active.is_(True)).order_by(Expert.id.asc()))
    attempts = list(
        session.scalars(
            select(CallAttempt)
            .where(CallAttempt.mode == "live")
            .order_by(CallAttempt.id.desc())
            .limit(15)
        )
    )
    interesting = [
        a
        for a in attempts
        if (a.transfer_status and a.transfer_status != "not_requested")
        or "transfer" in (a.transcript or "").lower()
        or "connect you" in (a.transcript or "").lower()
        or "expert" in (a.transcript or "").lower()
    ]
    focus = interesting[0] if interesting else (attempts[0] if attempts else None)

    tools: list[dict[str, Any]] = []
    if focus is not None:
        tools = [
            {
                "tool_name": t.tool_name,
                "status": t.status,
                "created_at": t.created_at.isoformat() if t.created_at else None,
                "response_preview": (t.response_json or "")[:400],
            }
            for t in session.scalars(
                select(ToolInvocation)
                .where(ToolInvocation.call_attempt_id == focus.id)
                .order_by(ToolInvocation.id.asc())
            )
        ]

    transcript = (focus.transcript or "") if focus else ""
    customer_agreed = _customer_agreed_to_transfer(transcript)
    agent_said_cannot_connect = _agent_claimed_cannot_connect(transcript)
    save_handoff_called = any(t["tool_name"] == "save_handoff" for t in tools)
    request_callback_called = any(t["tool_name"] == "request_callback" for t in tools)

    causes: list[str] = []
    evidence: list[str] = []

    if focus is None:
        causes.append("No live call attempts found to inspect.")
    else:
        evidence.append(
            f"Focus attempt #{focus.id} status={focus.technical_status} "
            f"transfer={focus.transfer_status} agent_version={focus.retell_agent_version or 'unknown'}"
        )
        if customer_agreed and not save_handoff_called:
            causes.append(
                "Customer agreed to connect, but save_handoff was never invoked "
                "(no ToolInvocation row). Transfer cannot start without that tool."
            )
        if customer_agreed and agent_said_cannot_connect and not save_handoff_called:
            causes.append(
                "Agent verbally skipped transfer ('cannot connect') without calling save_handoff "
                "or transfer_call. Prompt/tool wiring on the published agent is the primary suspect."
            )
        if save_handoff_called and focus.transfer_status == "failed":
            causes.append(
                "save_handoff ran but transfer_status=failed — usually missing expert destination "
                "in Scalify routing."
            )
        if save_handoff_called and focus.transfer_status == "requested" and focus.transfer_status != "bridged":
            causes.append(
                "save_handoff marked transfer requested, but no transfer_bridged webhook arrived. "
                "Retell Transfer Call tool may be missing, misconfigured, or never invoked after handoff."
            )
        if focus.transfer_failure_reason:
            causes.append(f"Stored failure reason: {focus.transfer_failure_reason}")
        if not request_callback_called and agent_said_cannot_connect:
            evidence.append(
                "Agent offered follow-up verbally but request_callback tool invocations are absent "
                "or failed — matches prior live transcripts."
            )

    if expert is None:
        causes.append("No active Expert destination is configured in Scalify.")
    else:
        evidence.append(f"Scalify expert destination saved: {expert.destination_e164}")

    evidence.append(
        "Scalify does not auto-sync Expert.destination_e164 into Retell's Transfer Call tool. "
        "Dashboard readiness.retell_transfer_sync=manual_setup_required."
    )

    retell_inspect = _inspect_retell_agent(settings, gateway)
    if retell_inspect.get("error"):
        evidence.append(f"Retell agent inspect unavailable: {retell_inspect['error']}")
    else:
        evidence.append(
            f"Published agent tools seen: {retell_inspect.get('tool_names') or '(none listed)'}"
        )
        if retell_inspect.get("missing_transfer_call"):
            causes.append(
                "Retell agent/LLM general_tools do not list transfer_call on the retrieved agent. "
                "Add Call Transfer in Retell and publish."
            )
        if retell_inspect.get("missing_save_handoff"):
            causes.append(
                "save_handoff custom function is not listed on the retrieved Retell LLM tools. "
                "Configure URL to PUBLIC_BASE_URL/api/retell/tools/save_handoff and publish."
            )

    public = (settings.public_base_url or "").rstrip("/")
    if not public:
        causes.append("PUBLIC_BASE_URL is empty — Retell cannot reach custom function URLs.")
    else:
        evidence.append(f"Expected custom function base: {public}/api/retell/tools/")

    ops = settings_public_dict(get_or_create_settings(session))
    route = resolve_route(session, focus.service_requested) if focus else None

    return {
        "diagnosed": bool(causes),
        "primary_cause": causes[0] if causes else "No transfer failure pattern detected in recent attempts.",
        "causes": causes,
        "evidence": evidence,
        "focus_attempt_id": focus.id if focus else None,
        "focus_transfer_status": focus.transfer_status if focus else None,
        "customer_agreed_to_transfer": customer_agreed,
        "save_handoff_invoked": save_handoff_called,
        "request_callback_invoked": request_callback_called,
        "scalify_destination": expert.destination_e164 if expert else None,
        "route_expert_id": route.id if route else None,
        "tool_invocations": tools,
        "retell": retell_inspect,
        "operator": ops,
        "manual_steps_still_required": [
            "In Retell: confirm Call Transfer (transfer_call) is on the published agent, destination +12142179754 (or current Expert E.164), warm transfer + whisper enabled.",
            "In Retell: confirm custom functions opt_out, save_handoff, request_callback point at the live PUBLIC_BASE_URL tunnel and the agent is published.",
            "Publish Knowledge & Pitch after Amy/Jim prompt updates so latest_published includes the new instructions.",
            "Do not mark transfer successful from save_handoff alone — wait for transfer_bridged / bridged status.",
        ],
        "required_flow": (
            "interest → ask permission → clear yes → save_handoff succeeds → transfer_call "
            "(warm + whisper) → transfer_bridged webhook"
        ),
    }


def _customer_agreed_to_transfer(transcript: str) -> bool:
    t = (transcript or "").lower()
    if "would you like me to connect" not in t and "connect you with" not in t:
        return False
    # Rough: user affirmation after connect offer.
    return any(
        phrase in t
        for phrase in (
            "user: yeah. sure",
            "user: sure",
            "user: yes",
            "user: yeah sure",
            "user: okay",
        )
    )


def _agent_claimed_cannot_connect(transcript: str) -> bool:
    t = (transcript or "").lower()
    return "can't connect you" in t or "cannot connect you" in t or "couldn't connect" in t


def _inspect_retell_agent(settings: Settings, gateway: RetellGateway | None) -> dict[str, Any]:
    if gateway is None or not settings.retell_api_key or not settings.retell_agent_id:
        return {"error": "gateway_or_credentials_missing"}
    try:
        agent = as_mapping(gateway.retrieve_agent(settings.retell_agent_id))
    except Exception as exc:
        return {"error": f"{exc.__class__.__name__}: connection or API error"}

    response_engine = agent.get("response_engine")
    llm_id = None
    if isinstance(response_engine, dict):
        llm_id = response_engine.get("llm_id") or response_engine.get("id")
    elif response_engine is not None:
        llm_id = object_value(response_engine, "llm_id") or object_value(response_engine, "id")

    tool_names: list[str] = []
    llm_tools: list[Any] = []
    if llm_id:
        try:
            llm = as_mapping(gateway.retrieve_llm(str(llm_id)))
            llm_tools = llm.get("general_tools") or llm.get("tools") or []
        except Exception as exc:
            return {
                "agent_id": settings.retell_agent_id,
                "version": agent.get("version"),
                "llm_id": str(llm_id),
                "error": f"llm_retrieve_failed:{exc.__class__.__name__}",
            }

    for tool in llm_tools if isinstance(llm_tools, list) else []:
        if isinstance(tool, dict):
            name = tool.get("name") or tool.get("type") or ""
            tool_names.append(str(name))
        else:
            name = object_value(tool, "name") or object_value(tool, "type") or ""
            if name:
                tool_names.append(str(name))

    # Also scan agent-level general_tools if present.
    for tool in agent.get("general_tools") or []:
        if isinstance(tool, dict):
            tool_names.append(str(tool.get("name") or tool.get("type") or ""))

    normalized = [n.lower() for n in tool_names if n]
    return {
        "agent_id": settings.retell_agent_id,
        "version": agent.get("version"),
        "llm_id": str(llm_id) if llm_id else None,
        "tool_names": tool_names,
        "missing_transfer_call": not any("transfer" in n for n in normalized),
        "missing_save_handoff": "save_handoff" not in normalized,
        "missing_request_callback": "request_callback" not in normalized,
        "missing_opt_out": "opt_out" not in normalized,
    }
