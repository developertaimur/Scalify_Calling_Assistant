"""Manual lead creation and edits."""

from __future__ import annotations

from datetime import date, datetime

import phonenumbers
from sqlalchemy import select
from sqlalchemy.orm import Session

from scalify_calling.constants import (
    LEAD_STATUSES,
    PERMISSIONS,
    SERVICE_ALIASES,
    SERVICE_LABELS,
)
from scalify_calling.models import Lead
from scalify_calling.phones import PhoneError, normalize_phone
from scalify_calling.timeutil import utcnow, validate_timezone


class LeadValidationError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("; ".join(errors))


def parse_service(value: str | None, *, required: bool = False) -> str:
    text = (value or "").strip()
    if not text:
        if required:
            raise ValueError("Service is required.")
        return ""
    key = SERVICE_ALIASES.get(text.lower())
    if key is None or key not in SERVICE_LABELS:
        raise ValueError("Service must be Google Ads, Meta Ads, website development, graphic design, or other.")
    return key


def parse_permission(value: str | None) -> str:
    text = (value or "").strip().lower()
    if not text:
        return "unknown"
    if text not in PERMISSIONS:
        raise ValueError("Contact permission must be unknown, granted, or denied.")
    return text


def parse_country(value: str | None) -> str | None:
    text = (value or "").strip().upper()
    if not text:
        return None
    if text not in phonenumbers.SUPPORTED_REGIONS:
        raise ValueError("Country must be a valid ISO code, or left blank.")
    return text


def parse_permission_date(value: str | None) -> date | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("Permission date must use YYYY-MM-DD.") from exc


def parse_lead_form(form) -> dict[str, object]:  # type: ignore[no-untyped-def]
    errors: list[str] = []
    name = str(form.get("name") or "").strip()
    if not name:
        errors.append("Customer name is required.")
    elif len(name) > 200:
        errors.append("Customer name must be 200 characters or fewer.")
    company = str(form.get("company") or "").strip()
    if len(company) > 200:
        errors.append("Company must be 200 characters or fewer.")
    notes = str(form.get("notes") or "").strip()
    if len(notes) > 5000:
        errors.append("Notes must be 5000 characters or fewer.")
    permission_source = str(form.get("permission_source") or "").strip()
    if len(permission_source) > 200:
        errors.append("Permission source must be 200 characters or fewer.")
    try:
        service = parse_service(str(form.get("service_needed") or ""))
    except ValueError as exc:
        service = ""
        errors.append(str(exc))
    try:
        permission = parse_permission(str(form.get("contact_permission") or ""))
    except ValueError as exc:
        permission = "unknown"
        errors.append(str(exc))
    try:
        country = parse_country(str(form.get("country") or ""))
    except ValueError as exc:
        country = None
        errors.append(str(exc))
    try:
        timezone_name = validate_timezone(str(form.get("timezone_name") or ""))
    except ValueError as exc:
        timezone_name = None
        errors.append(str(exc))
    try:
        permission_date = parse_permission_date(str(form.get("permission_date") or ""))
    except ValueError as exc:
        permission_date = None
        errors.append(str(exc))
    status = str(form.get("status") or "new").strip()
    if status not in LEAD_STATUSES:
        errors.append("Choose a valid lead status.")
        status = "new"
    do_not_contact = str(form.get("do_not_contact") or "") == "yes"
    example_record = str(form.get("example_record") or "") == "yes"
    phone_raw = str(form.get("phone") or "")
    parse_region = str(form.get("parse_country") or "")
    parsed = None
    try:
        parsed = normalize_phone(phone_raw, parse_region or None)
    except PhoneError as exc:
        errors.append(exc.message)
    if errors or parsed is None:
        raise LeadValidationError(errors or ["The lead could not be saved."])
    if do_not_contact:
        status = "do_not_contact"
    elif status == "do_not_contact":
        status = "reviewed"
    return {
        "name": name,
        "phone_e164": parsed.e164,
        "phone_input": parsed.input_value,
        "phone_region": parsed.region,
        "company": company,
        "service_needed": service,
        "notes": notes,
        "country": country,
        "timezone_name": timezone_name,
        "contact_permission": permission,
        "permission_source": permission_source,
        "permission_date": permission_date,
        "inquiry_confirmed": bool(form.get("inquiry_confirmed") in (True, "true", "1", "on", "yes")),
        "do_not_contact": do_not_contact,
        "status": status,
        "example_record": example_record,
        "source": str(form.get("source") or "manual").strip() or "manual",
        "stable_external_id": str(form.get("stable_external_id") or "").strip() or None,
        "email": str(form.get("email") or "").strip(),
        "website": str(form.get("website") or "").strip(),
    }


def create_lead(session: Session, data: dict[str, object]) -> Lead:
    from scalify_calling.domain.eligibility import add_suppression, is_suppressed

    existing = session.scalar(select(Lead).where(Lead.phone_e164 == data["phone_e164"]))
    if existing is not None:
        raise LeadValidationError(
            [f"A lead already uses {data['phone_e164']}. Edit that lead or import with the update choice."]
        )
    if is_suppressed(session, str(data["phone_e164"])) is not None:
        data = {**data, "do_not_contact": True, "status": "do_not_contact"}
    now = utcnow()
    lead = Lead(created_at=now, updated_at=now, **data)  # type: ignore[arg-type]
    session.add(lead)
    session.flush()
    if lead.do_not_contact:
        add_suppression(
            session,
            phone_e164=lead.phone_e164,
            reason="do_not_contact",
            source="lead_create",
            lead_id=lead.id,
        )
    session.commit()
    return lead


def update_lead(session: Session, lead: Lead, data: dict[str, object]) -> Lead:
    from scalify_calling.domain.eligibility import add_suppression, is_suppressed

    phone = str(data.get("phone_e164") or lead.phone_e164)
    if "phone_e164" in data:
        existing = session.scalar(
            select(Lead).where(Lead.phone_e164 == phone, Lead.id != lead.id)
        )
        if existing is not None:
            raise LeadValidationError([f"Another lead already uses {phone}."])
    if lead.example_record:
        data["example_record"] = True
    if is_suppressed(session, phone):
        data["do_not_contact"] = True
        data["status"] = "do_not_contact"
    for key, value in data.items():
        setattr(lead, key, value)
    lead.updated_at = utcnow()
    if lead.do_not_contact:
        add_suppression(
            session,
            phone_e164=lead.phone_e164,
            reason="do_not_contact",
            source="lead_update",
            lead_id=lead.id,
        )
    session.commit()
    return lead


def form_defaults(lead: Lead | None = None) -> dict[str, object]:
    if lead is None:
        return {
            "name": "",
            "phone": "",
            "parse_country": "",
            "company": "",
            "service_needed": "",
            "notes": "",
            "country": "",
            "timezone_name": "",
            "contact_permission": "unknown",
            "permission_source": "",
            "permission_date": "",
            "inquiry_confirmed": False,
            "do_not_contact": False,
            "status": "new",
            "example_record": False,
        }
    permission_date = lead.permission_date.isoformat() if isinstance(lead.permission_date, date) else ""
    return {
        "name": lead.name,
        "phone": lead.phone_e164,
        "parse_country": "",
        "company": lead.company,
        "service_needed": lead.service_needed,
        "notes": lead.notes,
        "country": lead.country or "",
        "timezone_name": lead.timezone_name or "",
        "contact_permission": lead.contact_permission,
        "permission_source": lead.permission_source,
        "permission_date": permission_date,
        "inquiry_confirmed": bool(getattr(lead, "inquiry_confirmed", False)),
        "do_not_contact": lead.do_not_contact,
        "status": lead.status,
        "example_record": lead.example_record,
    }


def values_from_form(form) -> dict[str, object]:  # type: ignore[no-untyped-def]
    permission_date = str(form.get("permission_date") or "")
    return {
        "name": str(form.get("name") or ""),
        "phone": str(form.get("phone") or ""),
        "parse_country": str(form.get("parse_country") or ""),
        "company": str(form.get("company") or ""),
        "service_needed": str(form.get("service_needed") or ""),
        "notes": str(form.get("notes") or ""),
        "country": str(form.get("country") or ""),
        "timezone_name": str(form.get("timezone_name") or ""),
        "contact_permission": str(form.get("contact_permission") or "unknown"),
        "permission_source": str(form.get("permission_source") or ""),
        "permission_date": permission_date,
        "inquiry_confirmed": str(form.get("inquiry_confirmed") or "") in ("yes", "true", "1", "on"),
        "do_not_contact": str(form.get("do_not_contact") or "") == "yes",
        "status": str(form.get("status") or "new"),
        "example_record": str(form.get("example_record") or "") == "yes",
    }


def touch(lead: Lead, now: datetime | None = None) -> None:
    lead.updated_at = now or utcnow()
