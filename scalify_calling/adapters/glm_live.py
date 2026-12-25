"""Live GLM-5.3 FlashX client for the optional Retell Custom LLM test path.

Not used by ANALYSIS_* / call-review. Secrets stay server-side and are never logged.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

import httpx

from scalify_calling.config import Settings

logger = logging.getLogger("scalify_calling.glm_live")


@dataclass(frozen=True)
class GlmProbeResult:
    ok: bool
    model: str
    latency_ms: int | None
    error_safe: str = ""


@dataclass
class GlmStreamEvent:
    kind: str  # content | tool_call | done | error
    text: str = ""
    tool_call: dict[str, Any] | None = None
    error_safe: str = ""


def _normalize_base(base: str) -> str:
    return (base or "https://api.z.ai/api/paas/v4/").rstrip("/") + "/"


def chat_completions_url(settings: Settings) -> str:
    return _normalize_base(settings.glm_api_base) + "chat/completions"


def glm_tool_definitions() -> list[dict[str, Any]]:
    """OpenAI-compatible tools mirrored to Amy's Retell custom functions + transfer/end."""
    return [
        {
            "type": "function",
            "function": {
                "name": "save_handoff",
                "description": (
                    "REQUIRED after the customer clearly agrees to transfer. "
                    "Call before transfer_call. Set transfer_permission=true only on clear yes."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "customer_name": {"type": "string"},
                        "service_requested": {"type": "string"},
                        "main_need": {"type": "string"},
                        "requirements": {"type": "string"},
                        "timeline": {"type": "string"},
                        "questions": {"type": "string"},
                        "transfer_permission": {"type": "boolean"},
                    },
                    "required": ["transfer_permission"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "transfer_call",
                "description": (
                    "Cold/warm transfer after save_handoff returns can_transfer=true. "
                    "Speak a brief connecting line; the platform transfers after you finish."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "spoken_line": {
                            "type": "string",
                            "description": "Short line spoken before transfer, e.g. connecting you now.",
                        }
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "request_callback",
                "description": (
                    "Save a callback request after confirming day, time, and timezone. "
                    "Not a calendar booking."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "preferred_window": {"type": "string"},
                        "timezone_name": {"type": "string"},
                        "preferred_at": {"type": "string"},
                        "conversation_summary": {"type": "string"},
                    },
                    "required": ["preferred_window", "timezone_name"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "opt_out",
                "description": "Customer asked not to be contacted again. Suppress then end politely.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "spoken_line": {
                            "type": "string",
                            "description": "Brief polite closing before ending the call.",
                        }
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "end_call",
                "description": "End the call after a polite closing line when the conversation is finished.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "spoken_line": {"type": "string"},
                    },
                },
            },
        },
    ]


async def probe_glm_latency(settings: Settings, *, timeout_s: float = 20.0) -> GlmProbeResult:
    """Tiny non-streaming completion to measure API reachability and latency. Never prints the key."""
    model = settings.glm_live_model or "glm-5.3-flashx"
    if not settings.glm_api_key:
        return GlmProbeResult(ok=False, model=model, latency_ms=None, error_safe="GLM API key missing")
    url = chat_completions_url(settings)
    headers = {
        "Authorization": f"Bearer {settings.glm_api_key}",
        "Content-Type": "application/json",
        "Accept-Language": "en-US,en",
    }
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Reply with exactly: ok"},
            {"role": "user", "content": "ping"},
        ],
        "max_tokens": 8,
        "temperature": 0,
        "stream": False,
        "thinking": {"type": "enabled"},
        "reasoning_effort": settings.glm_reasoning_effort or "low",
    }
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            response = await client.post(url, headers=headers, json=body)
        latency_ms = int((time.perf_counter() - started) * 1000)
        if response.status_code >= 400:
            return GlmProbeResult(
                ok=False,
                model=model,
                latency_ms=latency_ms,
                error_safe=f"GLM HTTP {response.status_code}",
            )
        data = response.json()
        used = str((data.get("model") or model)).strip() or model
        return GlmProbeResult(ok=True, model=used, latency_ms=latency_ms)
    except httpx.TimeoutException:
        return GlmProbeResult(ok=False, model=model, latency_ms=None, error_safe="GLM request timed out")
    except Exception as exc:
        logger.warning("GLM probe failed: %s", exc.__class__.__name__)
        return GlmProbeResult(
            ok=False,
            model=model,
            latency_ms=None,
            error_safe=f"GLM probe failed ({exc.__class__.__name__})",
        )


async def stream_chat(
    settings: Settings,
    *,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    timeout_s: float = 60.0,
) -> AsyncIterator[GlmStreamEvent]:
    """Stream spoken content and assemble tool calls. Skips reasoning_content."""
    if not settings.glm_api_key:
        yield GlmStreamEvent(kind="error", error_safe="GLM API key missing")
        return
    url = chat_completions_url(settings)
    headers = {
        "Authorization": f"Bearer {settings.glm_api_key}",
        "Content-Type": "application/json",
        "Accept-Language": "en-US,en",
    }
    body: dict[str, Any] = {
        "model": settings.glm_live_model or "glm-5.3-flashx",
        "messages": messages,
        "stream": True,
        "tool_stream": True,
        "temperature": 1,
        "top_p": 0.95,
        "thinking": {"type": "enabled"},
        "reasoning_effort": settings.glm_reasoning_effort or "low",
    }
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"

    tool_acc: dict[int, dict[str, Any]] = {}
    try:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            async with client.stream("POST", url, headers=headers, json=body) as response:
                if response.status_code >= 400:
                    await response.aread()
                    yield GlmStreamEvent(kind="error", error_safe=f"GLM HTTP {response.status_code}")
                    return
                async for line in response.aiter_lines():
                    if cancel_check and cancel_check():
                        yield GlmStreamEvent(kind="done")
                        return
                    if not line or not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        chunk = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = (choices[0] or {}).get("delta") or {}
                    content = delta.get("content")
                    if isinstance(content, str) and content:
                        yield GlmStreamEvent(kind="content", text=content)
                    # Never speak reasoning_content to Retell.
                    for tc in delta.get("tool_calls") or []:
                        if not isinstance(tc, dict):
                            continue
                        idx = int(tc.get("index") or 0)
                        slot = tool_acc.setdefault(
                            idx,
                            {
                                "id": "",
                                "type": "function",
                                "function": {"name": "", "arguments": ""},
                            },
                        )
                        if tc.get("id"):
                            slot["id"] = str(tc["id"])
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["function"]["name"] = str(fn["name"])
                        if fn.get("arguments"):
                            slot["function"]["arguments"] += str(fn["arguments"])
    except httpx.TimeoutException:
        yield GlmStreamEvent(kind="error", error_safe="GLM stream timed out")
        return
    except Exception as exc:
        logger.warning("GLM stream failed: %s", exc.__class__.__name__)
        yield GlmStreamEvent(kind="error", error_safe=f"GLM stream failed ({exc.__class__.__name__})")
        return

    for idx in sorted(tool_acc):
        yield GlmStreamEvent(kind="tool_call", tool_call=tool_acc[idx])
    yield GlmStreamEvent(kind="done")
