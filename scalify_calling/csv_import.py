"""CSV preview and import. Import never places a call."""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from scalify_calling.constants import CSV_FIELDS, MAX_CSV_ROWS
from scalify_calling.lead_service import (
    parse_country,
    parse_permission,
    parse_permission_date,
    parse_service,
)
from scalify_calling.models import ImportBatch, Lead
from scalify_calling.phones import PhoneError, normalize_phone
from scalify_calling.timeutil import utcnow, validate_timezone

_NAME = re.compile(r"[^A-Za-z0-9._ -]")


@dataclass
class ImportRow:
    line_number: int
    errors: list[str] = field(default_factory=list)
    duplicate: bool = False
    existing_lead_id: int | None = None
    phone_e164: str | None = None
    phone_region: str | None = None
    data: dict[str, object] | None = None
    raw: dict[str, str] = field(default_factory=dict)


@dataclass
class ImportPreview:
    rows: list[ImportRow]
    file_errors: list[str] = field(default_factory=list)

    @property
    def valid_count(self) -> int:
        return sum(1 for row in self.rows if not row.errors and row.data is not None)

    @property
    def error_count(self) -> int:
        return sum(1 for row in self.rows if row.errors)


def sanitize_filename(name: str) -> str:
    base = Path(name or "upload.csv").name
    cleaned = _NAME.sub("", base).strip() or "upload.csv"
    return cleaned[:80]


def read_csv_text(payload: bytes) -> str:
    if b"\x00" in payload:
        raise ValueError("The file does not look like a CSV.")
    try:
        return payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("The CSV must be UTF-8 text.") from exc


def csv_headers(text: str) -> list[str]:
    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration as exc:
        raise ValueError("The CSV is empty.") from exc
    headers = [item.strip() for item in header]
    if not any(headers):
        raise ValueError("The CSV header row is empty.")
    if len(headers) != len(set(headers)):
        raise ValueError("The CSV has duplicate column names.")
    return headers


def suggest_mapping(headers: list[str]) -> dict[str, str]:
    lookup = {header.strip().lower().replace(" ", "_"): header for header in headers}
    mapping: dict[str, str] = {}
    for field_name in CSV_FIELDS:
        mapping[field_name] = lookup.get(field_name, "")
    return mapping


def parse_mapping(form, headers: list[str]) -> dict[str, str]:  # type: ignore[no-untyped-def]
    allowed = set(headers)
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for field_name in CSV_FIELDS:
        choice = str(form.get(f"map_{field_name}") or "").strip()
        if not choice:
            mapping[field_name] = ""
            continue
        if choice not in allowed:
            raise ValueError("Column mapping contains a column that is not in the file.")
        if choice in used:
            raise ValueError("Each CSV column can only be mapped once.")
        used.add(choice)
        mapping[field_name] = choice
    if not mapping["name"] or not mapping["phone"]:
        raise ValueError("Map both the name and phone columns before previewing.")
    return mapping


def preview_import(
    session: Session,
    text: str,
    mapping: dict[str, str],
    default_region: str,
    *,
    force_example: bool,
    max_rows: int = MAX_CSV_ROWS,
) -> ImportPreview:
    preview = ImportPreview(rows=[])
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        preview.file_errors.append("The CSV header row is missing.")
        return preview
    seen: set[str] = set()
    existing = {lead.phone_e164: lead.id for lead in session.scalars(select(Lead))}
    for index, raw_row in enumerate(reader, start=2):
        if index - 1 > max_rows:
            preview.file_errors.append(f"Only the first {max_rows} data rows can be imported at once.")
            break
        raw = {key: (value or "").strip() if isinstance(value, str) else "" for key, value in raw_row.items()}
        row = ImportRow(line_number=index, raw={key: raw.get(mapping[key], "") if mapping.get(key) else "" for key in CSV_FIELDS})
        data, errors = _row_data(row.raw, default_region, force_example=force_example)
        row.errors.extend(errors)
        if data is not None:
            phone = str(data["phone_e164"])
            row.phone_e164 = phone
            row.phone_region = str(data["phone_region"] or "")
            if phone in seen or phone in existing:
                row.duplicate = True
                found_id = existing.get(phone)
                row.existing_lead_id = found_id if found_id and found_id > 0 else None
            else:
                seen.add(phone)
            row.data = data
        preview.rows.append(row)
    if not preview.rows and not preview.file_errors:
        preview.file_errors.append("The CSV has no data rows.")
    return preview


_UPDATE_FIELDS = {
    "name": "name",
    "company": "company",
    "service_needed": "service_needed",
    "notes": "notes",
    "country": "country",
    "timezone": "timezone_name",
    "contact_permission": "contact_permission",
    "permission_source": "permission_source",
    "permission_date": "permission_date",
    "example_record": "example_record",
}


def commit_import(
    session: Session,
    preview: ImportPreview,
    duplicate_policy: str,
    mapping: dict[str, str],
    *,
    force_example: bool,
) -> dict[str, int]:
    from scalify_calling.domain.eligibility import add_suppression, is_suppressed

    if duplicate_policy not in {"skip", "update"}:
        raise ValueError("Choose whether to skip or update existing leads.")
    created = 0
    updated = 0
    skipped = 0
    invalid = 0
    for row in preview.rows:
        if row.errors or row.data is None:
            invalid += 1
            continue
        phone = str(row.data["phone_e164"])
        suppressed = is_suppressed(session, phone) is not None
        payload = dict(row.data)
        if suppressed:
            payload["do_not_contact"] = True
            payload["status"] = "do_not_contact"
        lead = session.scalar(select(Lead).where(Lead.phone_e164 == phone))
        if lead is None:
            now = utcnow()
            lead = Lead(created_at=now, updated_at=now, **payload)  # type: ignore[arg-type]
            session.add(lead)
            session.flush()
            if lead.do_not_contact:
                add_suppression(
                    session,
                    phone_e164=lead.phone_e164,
                    reason="do_not_contact",
                    source="csv_import",
                    lead_id=lead.id,
                )
            created += 1
            continue
        if duplicate_policy == "skip":
            skipped += 1
            continue
        for csv_field, model_field in _UPDATE_FIELDS.items():
            if not mapping.get(csv_field) and not (csv_field == "example_record" and force_example):
                continue
            if model_field == "example_record" and lead.example_record:
                continue
            if model_field in {"do_not_contact", "status"} and (
                lead.do_not_contact or suppressed or lead.status == "do_not_contact"
            ):
                # Re-import must not clear suppression / DNC.
                continue
            setattr(lead, model_field, payload[model_field])
        if suppressed or lead.do_not_contact:
            lead.do_not_contact = True
            lead.status = "do_not_contact"
            add_suppression(
                session,
                phone_e164=lead.phone_e164,
                reason="do_not_contact",
                source="csv_import",
                lead_id=lead.id,
            )
        lead.phone_input = payload["phone_input"]
        lead.phone_region = payload["phone_region"]
        lead.updated_at = utcnow()
        updated += 1
    session.commit()
    return {"created": created, "updated": updated, "skipped": skipped, "invalid": invalid}


def load_batch_file(path: Path) -> str:
    if not path.is_file():
        raise ValueError("The uploaded file is no longer available. Upload it again.")
    return read_csv_text(path.read_bytes())


def batch_mapping(batch: ImportBatch) -> dict[str, str]:
    if not batch.mapping_json:
        return {}
    loaded = json.loads(batch.mapping_json)
    if not isinstance(loaded, dict):
        return {}
    return {str(key): str(value) for key, value in loaded.items()}


def _row_data(raw: dict[str, str], default_region: str, *, force_example: bool) -> tuple[dict[str, object] | None, list[str]]:
    errors: list[str] = []
    name = raw.get("name", "").strip()
    if not name:
        errors.append("Name is required.")
    elif len(name) > 200:
        errors.append("Name must be 200 characters or fewer.")
    company = raw.get("company", "").strip()
    if len(company) > 200:
        errors.append("Company must be 200 characters or fewer.")
    notes = raw.get("notes", "").strip()
    if len(notes) > 5000:
        errors.append("Notes must be 5000 characters or fewer.")
    source = raw.get("permission_source", "").strip()
    if len(source) > 200:
        errors.append("Permission source must be 200 characters or fewer.")
    try:
        service = parse_service(raw.get("service_needed", ""))
    except ValueError as exc:
        service = ""
        errors.append(str(exc))
    try:
        permission = parse_permission(raw.get("contact_permission", ""))
    except ValueError as exc:
        permission = "unknown"
        errors.append(str(exc))
    try:
        country = parse_country(raw.get("country", ""))
    except ValueError as exc:
        country = None
        errors.append(str(exc))
    try:
        timezone_name = validate_timezone(raw.get("timezone", ""))
    except ValueError as exc:
        timezone_name = None
        errors.append(str(exc))
    try:
        permission_date = parse_permission_date(raw.get("permission_date", ""))
    except ValueError as exc:
        permission_date = None
        errors.append(str(exc))
    example_record = force_example or _example_flag(raw.get("example_record", ""), errors)
    region_for_parse = default_region.strip().upper()
    parsed = None
    try:
        parsed = normalize_phone(raw.get("phone", ""), region_for_parse or None)
    except PhoneError as exc:
        errors.append(exc.message)
    if errors or parsed is None:
        return None, errors
    status = "new"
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
        "permission_source": source,
        "permission_date": permission_date,
        "do_not_contact": False,
        "status": status,
        "example_record": example_record,
        "source": "csv",
        "stable_external_id": None,
        "email": "",
        "website": "",
    }, []


def _example_flag(value: str, errors: list[str]) -> bool:
    text = value.strip().lower()
    if text in {"", "false", "no", "0"}:
        return False
    if text in {"fictional", "true", "yes", "1", "example"}:
        return True
    errors.append("example_record must be fictional, true, false, or blank.")
    return False
