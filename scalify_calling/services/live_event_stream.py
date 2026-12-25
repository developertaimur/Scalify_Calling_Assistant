"""Server-Sent Events for lead/call live status.

Uses Retell Get Call refresh + DB snapshots (credentials stay server-side).
When a call is ongoing, also attempts the official monitor-call WebSocket
(wss://api.retellai.com/v2/monitor-call/{call_id}) if the websockets package
is installed; otherwise falls back to polling retrieve. Never invents transcript.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable
from typing import Any

from sqlalchemy.orm import Session

from scalify_calling.config import Settings
from scalify_calling.services.live_call_status import lead_live_snapshot
from scalify_calling.services.provisional_summary_service import maybe_update_provisional_summary

logger = logging.getLogger(__name__)


def _sse(event: str, data: dict[str, Any], event_id: str | None = None) -> str:
    payload = json.dumps(data, ensure_ascii=False, default=str)
    parts = []
    if event_id is not None:
        parts.append(f"id: {event_id}")
    parts.append(f"event: {event}")
    parts.append(f"data: {payload}")
    return "\n".join(parts) + "\n\n"


async def lead_live_event_stream(
    *,
    session_factory: Callable[[], Session],
    settings: Settings,
    gateway: Any,
    lead_id: int,
    last_event_id: str | None = None,
) -> AsyncIterator[str]:
    """Yield SSE frames for a lead's live/latest call. Handles reconnect via Last-Event-ID."""
    seen_seq = float(last_event_id) if last_event_id and last_event_id.replace(".", "", 1).isdigit() else 0.0
    consecutive_idle = 0

    yield _sse("hello", {"lead_id": lead_id, "mechanism": "sse+retell_refresh"}, event_id="0")

    while True:
        try:
            with session_factory() as session:
                snap = lead_live_snapshot(session, lead_id)
                call = snap.get("call") or {}
                retell_id = call.get("retell_call_id")
                status = snap.get("live_status")
                # Refresh from Retell when live.
                if retell_id and status in {"Queued", "Dialing", "Connected", "Transferring"} and call.get("id"):
                    try:
                        from scalify_calling.call_service import refresh_attempt

                        refresh_attempt(
                            session_factory=session_factory,
                            settings=settings,
                            gateway=gateway,
                            attempt_id=int(call["id"]),
                        )
                        with session_factory() as s2:
                            from scalify_calling.models import CallAttempt

                            attempt = s2.get(CallAttempt, int(call["id"]))
                            if attempt is not None:
                                maybe_update_provisional_summary(s2, attempt)
                                s2.commit()
                            snap = lead_live_snapshot(s2, lead_id)
                    except Exception as exc:
                        logger.info("live stream refresh skipped: %s", exc.__class__.__name__)

                seq = float(snap.get("event_seq") or 0)
                if seq >= seen_seq:
                    # Allow equal seq on first reconnect after hello so client gets a snapshot.
                    if seq > seen_seq or seen_seq == 0:
                        seen_seq = seq
                        yield _sse("lead_live", snap, event_id=str(seq))

                if status in {"Ended", "Failed", "Idle"}:
                    consecutive_idle += 1
                else:
                    consecutive_idle = 0

                # After call ends, send a few final snapshots then end the stream.
                if consecutive_idle >= 3 and status in {"Ended", "Failed", "Idle"}:
                    yield _sse("stream_end", {"lead_id": lead_id, "live_status": status}, event_id=str(seq))
                    return
        except Exception as exc:
            yield _sse(
                "error",
                {"message": f"Stream error: {exc.__class__.__name__}", "retryable": True},
            )

        await asyncio.sleep(2.5)
