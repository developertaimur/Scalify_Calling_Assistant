"""Throttled provisional (live) conversation summaries. Never blocks the voice path."""

from __future__ import annotations

import re
from datetime import timedelta

from sqlalchemy.orm import Session

from scalify_calling.models import CallAttempt
from scalify_calling.timeutil import as_utc, utcnow

# At most one provisional rewrite every N seconds per attempt.
THROTTLE_SECONDS = 20
MIN_NEW_CHARS = 80


def maybe_update_provisional_summary(session: Session, attempt: CallAttempt) -> bool:
    """Derive a short provisional summary from transcript text.

    Returns True when the provisional summary was updated.
    Final analysis overwrites/ignores this; UI prefers final when analysis_state is received.
    """
    if attempt.mode != "live":
        return False
    if attempt.analysis_state in {"received", "simulated"} and (attempt.summary or "").strip():
        return False

    transcript = (attempt.transcript or "").strip()
    if len(transcript) < MIN_NEW_CHARS:
        return False

    last = as_utc(attempt.provisional_summary_at)
    if last is not None and utcnow() - last < timedelta(seconds=THROTTLE_SECONDS):
        # Still allow if transcript grew a lot since last summary.
        prev = attempt.provisional_summary or ""
        if len(transcript) - len(prev) < MIN_NEW_CHARS:
            return False

    summary = _heuristic_summary(transcript)
    if not summary or summary == (attempt.provisional_summary or "").strip():
        return False

    attempt.provisional_summary = summary[:2000]
    attempt.provisional_summary_at = utcnow()
    attempt.updated_at = utcnow()
    return True


def _heuristic_summary(transcript: str) -> str:
    """Lightweight extractive summary — no external LLM required mid-call."""
    lines = [ln.strip() for ln in transcript.splitlines() if ln.strip()]
    user_bits: list[str] = []
    for ln in lines:
        lower = ln.lower()
        if lower.startswith("user:") or lower.startswith("customer:"):
            text = re.sub(r"^(user|customer):\s*", "", ln, flags=re.I).strip()
            if text:
                user_bits.append(text)
    if not user_bits:
        return "Conversation in progress. Customer turns are limited so far."
    recent = user_bits[-4:]
    joined = " ".join(recent)
    joined = re.sub(r"\s+", " ", joined).strip()
    if len(joined) > 420:
        joined = joined[:417] + "…"
    return f"Customer said: {joined}"
