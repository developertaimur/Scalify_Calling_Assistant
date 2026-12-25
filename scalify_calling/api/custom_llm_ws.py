"""Retell Custom LLM WebSocket bridge powered by GLM-5.3 FlashX (test path only)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.orm import Session

from scalify_calling.adapters.glm_live import glm_tool_definitions, stream_chat
from scalify_calling.config import Settings, glm_live_config_problems
from scalify_calling.models import CallAttempt, KnowledgePitchVersion
from scalify_calling.services.glm_tool_runtime import execute_glm_tool
from scalify_calling.services.knowledge_pitch_service import get_or_create_workspace
from scalify_calling.services.prompt_composer import compose_prompt_for_session, content_from_json

logger = logging.getLogger("scalify_calling.custom_llm_ws")
router = APIRouter()

_VAR = re.compile(r"\{\{(\w+)\}\}")


def _settings(websocket: WebSocket) -> Settings:
    return websocket.app.state.settings


def _authorized(websocket: WebSocket, settings: Settings) -> bool:
    secret = (settings.glm_ws_shared_secret or "").strip()
    if not secret:
        return True
    token = websocket.query_params.get("token") or ""
    return token == secret


def _substitute(text: str, variables: dict[str, str]) -> str:
    def repl(match: re.Match[str]) -> str:
        key = match.group(1)
        return variables.get(key, match.group(0))

    return _VAR.sub(repl, text or "")


def _load_prompt_bundle(session: Session, variables: dict[str, str]) -> dict[str, str]:
    ws = get_or_create_workspace(session)
    content = content_from_json(ws.draft_content_json)
    if ws.published_version_id:
        published = session.get(KnowledgePitchVersion, ws.published_version_id)
        if published and published.remote_verified:
            content = content_from_json(published.content_json)
    composed = compose_prompt_for_session(session, content)
    return {
        "general_prompt": _substitute(composed.get("general_prompt") or "", variables),
        "begin_message": _substitute(composed.get("begin_message") or "", variables),
    }


def _variables_from_call(call: dict[str, Any], session: Session, call_id: str) -> dict[str, str]:
    dyn = call.get("retell_llm_dynamic_variables") or call.get("collected_dynamic_variables") or {}
    if not isinstance(dyn, dict):
        dyn = {}
    out = {
        "customer_name": str(dyn.get("customer_name") or "there"),
        "company_name": str(dyn.get("company_name") or "not provided"),
        "service_needed": str(dyn.get("service_needed") or "not provided"),
    }
    attempt = session.scalar(select(CallAttempt).where(CallAttempt.retell_call_id == call_id))
    if attempt is not None:
        try:
            stored = json.loads(attempt.variables_json or "{}")
        except json.JSONDecodeError:
            stored = {}
        if isinstance(stored, dict):
            for key in ("customer_name", "company_name", "service_needed"):
                if stored.get(key):
                    out[key] = str(stored[key])
    return out


def _transcript_to_messages(
    system_prompt: str,
    transcript: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    for utt in transcript or []:
        if not isinstance(utt, dict):
            continue
        role = str(utt.get("role") or "").lower()
        content = str(utt.get("content") or "").strip()
        if not content:
            continue
        if role == "agent":
            messages.append({"role": "assistant", "content": content})
        elif role == "user":
            messages.append({"role": "user", "content": content})
    return messages


def _parse_tool_args(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


@router.websocket("/llm-websocket/{call_id}")
async def llm_websocket(websocket: WebSocket, call_id: str) -> None:
    settings = _settings(websocket)
    await websocket.accept()

    if not settings.glm_live_enabled:
        await websocket.close(code=1008, reason="GLM live test disabled")
        return
    if not _authorized(websocket, settings):
        await websocket.close(code=1008, reason="Unauthorized")
        return
    if not settings.glm_api_key:
        await websocket.close(code=1011, reason="GLM API key missing")
        return

    session_factory = websocket.app.state.session_factory
    system_prompt = ""
    begin_message = "Hi, this is Amy from Scalify Agency. Is now a good time for a quick chat?"
    begin_sent = False
    latest_response_id = -1
    cancel_event = asyncio.Event()
    active_task: asyncio.Task[None] | None = None

    await websocket.send_json(
        {
            "response_type": "config",
            "config": {
                "auto_reconnect": True,
                "call_details": True,
                "transcript_with_tool_calls": True,
            },
        }
    )

    async def send_begin() -> None:
        nonlocal begin_sent
        if begin_sent:
            return
        begin_sent = True
        await websocket.send_json(
            {
                "response_type": "response",
                "response_id": 0,
                "content": begin_message,
                "content_complete": True,
            }
        )

    async def handle_response(response_id: int, transcript: list[dict[str, Any]]) -> None:
        nonlocal latest_response_id
        if response_id < latest_response_id:
            return
        latest_response_id = response_id
        cancel_event.clear()

        def cancelled() -> bool:
            return cancel_event.is_set() or response_id < latest_response_id

        messages = _transcript_to_messages(system_prompt, transcript)
        if len(messages) == 1:
            messages.append(
                {
                    "role": "user",
                    "content": "(The call just connected. Deliver your opening naturally if needed, then listen.)",
                }
            )

        spoken_parts: list[str] = []
        pending_tools: list[dict[str, Any]] = []
        async for event in stream_chat(
            settings,
            messages=messages,
            tools=glm_tool_definitions(),
            cancel_check=cancelled,
        ):
            if cancelled():
                return
            if event.kind == "content" and event.text:
                spoken_parts.append(event.text)
                await websocket.send_json(
                    {
                        "response_type": "response",
                        "response_id": response_id,
                        "content": event.text,
                        "content_complete": False,
                    }
                )
            elif event.kind == "tool_call" and event.tool_call:
                pending_tools.append(event.tool_call)
            elif event.kind == "error":
                await websocket.send_json(
                    {
                        "response_type": "response",
                        "response_id": response_id,
                        "content": "I'm having a brief technical issue. One moment.",
                        "content_complete": True,
                    }
                )
                return

        if cancelled():
            return

        # Tool loop (one round of tools after first generation is enough for voice).
        end_call = False
        transfer_number = ""
        no_interrupt = False
        final_extra = ""
        tool_messages = list(messages)
        if spoken_parts:
            tool_messages.append({"role": "assistant", "content": "".join(spoken_parts)})

        for tc in pending_tools:
            fn = (tc.get("function") or {}) if isinstance(tc, dict) else {}
            name = str(fn.get("name") or "")
            args = _parse_tool_args(str(fn.get("arguments") or ""))
            result = await asyncio.to_thread(
                execute_glm_tool,
                session_factory,
                call_id=call_id,
                name=name,
                arguments=args,
            )
            await websocket.send_json(
                {
                    "response_type": "tool_call_invocation",
                    "tool_call_id": str(tc.get("id") or name),
                    "name": name,
                    "arguments": json.dumps(args),
                }
            )
            await websocket.send_json(
                {
                    "response_type": "tool_call_result",
                    "tool_call_id": str(tc.get("id") or name),
                    "content": json.dumps(result),
                }
            )
            tool_messages.append(
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": str(tc.get("id") or name),
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)},
                        }
                    ],
                }
            )
            tool_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": str(tc.get("id") or name),
                    "content": json.dumps(result),
                }
            )
            if result.get("transfer_number"):
                transfer_number = str(result["transfer_number"])
                final_extra = str(result.get("spoken_line") or final_extra)
                no_interrupt = bool(result.get("no_interruption_allowed"))
            if result.get("end_call"):
                end_call = True
                final_extra = str(result.get("spoken_line") or final_extra)

        if cancelled():
            return

        # If tools produced an action line and we haven't spoken yet (or need a closer), stream a short follow-up.
        if (transfer_number or end_call) and final_extra and not spoken_parts:
            await websocket.send_json(
                {
                    "response_type": "response",
                    "response_id": response_id,
                    "content": final_extra,
                    "content_complete": False,
                    "no_interruption_allowed": no_interrupt or None,
                }
            )
        elif pending_tools and not transfer_number and not end_call:
            # Ask model for a brief spoken follow-up after tool results.
            follow_parts: list[str] = []
            async for event in stream_chat(
                settings,
                messages=tool_messages
                + [
                    {
                        "role": "user",
                        "content": "Based on the tool results, speak one short natural sentence to the caller only.",
                    }
                ],
                tools=None,
                cancel_check=cancelled,
            ):
                if cancelled():
                    return
                if event.kind == "content" and event.text:
                    follow_parts.append(event.text)
                    await websocket.send_json(
                        {
                            "response_type": "response",
                            "response_id": response_id,
                            "content": event.text,
                            "content_complete": False,
                        }
                    )
            if not follow_parts and final_extra:
                await websocket.send_json(
                    {
                        "response_type": "response",
                        "response_id": response_id,
                        "content": final_extra,
                        "content_complete": False,
                    }
                )

        complete: dict[str, Any] = {
            "response_type": "response",
            "response_id": response_id,
            "content": "",
            "content_complete": True,
        }
        if no_interrupt:
            complete["no_interruption_allowed"] = True
        if transfer_number:
            complete["transfer_number"] = transfer_number
        if end_call and not transfer_number:
            complete["end_call"] = True
        await websocket.send_json(complete)

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                request = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(request, dict):
                continue
            interaction = request.get("interaction_type")

            if interaction == "ping_pong":
                await websocket.send_json(
                    {
                        "response_type": "ping_pong",
                        "timestamp": request.get("timestamp"),
                    }
                )
                continue

            if interaction == "call_details":
                call = request.get("call") if isinstance(request.get("call"), dict) else {}
                with session_factory() as session:
                    variables = _variables_from_call(call, session, call_id)
                    bundle = _load_prompt_bundle(session, variables)
                system_prompt = bundle["general_prompt"]
                if bundle.get("begin_message"):
                    begin_message = bundle["begin_message"]
                await send_begin()
                continue

            if interaction in {"response_required", "reminder_required"}:
                response_id = int(request.get("response_id") or 0)
                transcript = request.get("transcript") if isinstance(request.get("transcript"), list) else []
                # Newer response cancels in-flight generation (barge-in / discarded response).
                cancel_event.set()
                latest_response_id = response_id
                if active_task and not active_task.done():
                    active_task.cancel()
                if not system_prompt:
                    with session_factory() as session:
                        variables = _variables_from_call({}, session, call_id)
                        bundle = _load_prompt_bundle(session, variables)
                    system_prompt = bundle["general_prompt"]
                    if bundle.get("begin_message"):
                        begin_message = bundle["begin_message"]
                    await send_begin()
                cancel_event.clear()
                active_task = asyncio.create_task(handle_response(response_id, transcript))
                continue

            # update_only: ignore
    except WebSocketDisconnect:
        logger.info("Custom LLM websocket closed call_id=%s", call_id)
    except Exception:
        logger.exception("Custom LLM websocket error call_id=%s", call_id)
        try:
            await websocket.close(code=1011)
        except Exception:
            pass
    finally:
        cancel_event.set()
        if active_task and not active_task.done():
            active_task.cancel()


def glm_readiness_payload(settings: Settings, *, probe: dict[str, Any] | None = None) -> dict[str, Any]:
    problems = glm_live_config_problems(settings)
    ws_url = ""
    from scalify_calling.config import glm_llm_websocket_url, glm_live_selectable

    ws_url = glm_llm_websocket_url(settings)
    return {
        "enabled": settings.glm_live_enabled,
        "selectable_for_manual_calls": glm_live_selectable(settings),
        "model_configured": settings.glm_live_model,
        "model_actual": (probe or {}).get("model") or settings.glm_live_model,
        "api_key_configured": bool(settings.glm_api_key),
        "api_base": (settings.glm_api_base or "").rstrip("/"),
        "reasoning_effort": settings.glm_reasoning_effort,
        "thinking": "enabled (cannot disable on glm-5.3-flashx; use reasoning_effort=low)",
        "retell_default_agent_id_masked": (
            (settings.retell_agent_id[:6] + "…") if settings.retell_agent_id else ""
        ),
        "retell_glm_test_agent_id_masked": (
            (settings.retell_glm_test_agent_id[:6] + "…") if settings.retell_glm_test_agent_id else ""
        ),
        "llm_websocket_url": ws_url,
        "voice_note": "Set Marissa on the separate Retell Custom LLM test agent (not in Scalify env).",
        "blockers": problems,
        "config_ready": not problems,
        "probe": probe,
        "live_call_ready_claim": False,
        "note": (
            "Mock/unit tests and API probes do not prove live Retell readiness. "
            "Create the separate Custom LLM agent, point it at llm_websocket_url, "
            "then place one manual allowlisted call with use_glm_test=true."
        ),
    }
