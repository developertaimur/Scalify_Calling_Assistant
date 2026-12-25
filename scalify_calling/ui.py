"""Template helpers. Customer data is escaped by Jinja2."""

from __future__ import annotations

from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates

from scalify_calling.config import Settings, configuration_checklist
from scalify_calling.constants import SERVICE_LABELS
from scalify_calling.security import apply_csrf_cookie, csrf_token_for
from scalify_calling.timeutil import format_utc

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))

NOTICES = {
    "saved": "Lead saved.",
    "imported": "Import finished. No calls were placed.",
    "simulated": "Simulated call recorded. Retell was not contacted.",
    "placed": "Live test call requested. The Retell call id is stored on this attempt.",
    "refreshed": "Call details were refreshed from Retell.",
    "reconciled": "Reconciliation stored the Retell call id.",
    "released": "The attempt was closed after your review. No new call was placed.",
}

TECHNICAL_LABELS = {
    "dispatching": "Dispatching",
    "uncertain": "Uncertain",
    "needs_review": "Needs review",
    "registered": "Registered",
    "ongoing": "Ongoing",
    "ended": "Ended",
    "error": "Error",
    "not_connected": "Not connected",
    "failed": "Failed",
    "simulated": "Simulated",
    "closed_unconfirmed": "Closed after review",
}

BUSINESS_LABELS = {
    "pending": "Pending",
    "unknown": "Unknown",
    "unavailable": "Unavailable",
    "interested": "Interested",
    "not_interested": "Not interested",
    "callback_requested": "Callback requested",
    "busy": "Busy",
    "no_answer": "No answer",
    "failed": "Failed",
}

STATUS_LABELS = {
    "new": "New",
    "reviewed": "Reviewed",
    "contacted": "Contacted",
    "interested": "Interested",
    "callback_requested": "Callback requested",
    "not_interested": "Not interested",
    "do_not_contact": "Do not contact",
    "invalid": "Invalid",
}


def render(request: Request, name: str, context: dict | None = None, status_code: int = 200):
    settings: Settings = request.app.state.settings
    payload = {
        "csrf_token": csrf_token_for(request),
        "settings": settings,
        "checklist": configuration_checklist(settings),
        "service_labels": SERVICE_LABELS,
        "technical_labels": TECHNICAL_LABELS,
        "business_labels": BUSINESS_LABELS,
        "status_labels": STATUS_LABELS,
        "notice": NOTICES.get(request.query_params.get("notice", ""), ""),
        "format_utc": format_utc,
    }
    if context:
        payload.update(context)
    response = TEMPLATES.TemplateResponse(request, name, payload, status_code=status_code)
    return apply_csrf_cookie(request, response, settings)


def service_label(code: str | None) -> str:
    if not code:
        return "—"
    return SERVICE_LABELS.get(code, code)


def duration_label(duration_ms: int | None) -> str:
    if duration_ms is None:
        return "—"
    seconds = duration_ms / 1000
    return f"{seconds:.0f} seconds"
