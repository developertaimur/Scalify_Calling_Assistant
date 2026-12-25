"""UTC storage and IANA timezone checks. Country is never used as a timezone."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def validate_timezone(name: str | None) -> str | None:
    if name is None:
        return None
    text = name.strip()
    if not text:
        return None
    # Abbreviations such as EST are not accepted. Area/Location names keep daylight saving.
    if text != "UTC" and "/" not in text:
        raise ValueError(f"Use an IANA timezone such as America/New_York, not {text}.")
    try:
        ZoneInfo(text)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown IANA timezone: {text}") from exc
    return text


def local_parts(moment_utc: datetime, timezone_name: str) -> tuple[int, int]:
    local = as_utc(moment_utc).astimezone(ZoneInfo(timezone_name))
    return local.hour, local.minute


def within_local_hours(
    moment_utc: datetime,
    timezone_name: str,
    start_hour: int,
    end_hour: int,
) -> bool:
    """Future calling-window check. The dialer does not use this in milestone 1."""
    hour, _minute = local_parts(moment_utc, timezone_name)
    if start_hour == end_hour:
        return False
    if start_hour < end_hour:
        return start_hour <= hour < end_hour
    return hour >= start_hour or hour < end_hour


def utc_offset_hours(moment_utc: datetime, timezone_name: str) -> int:
    local = as_utc(moment_utc).astimezone(ZoneInfo(timezone_name))
    offset = local.utcoffset()
    if offset is None:
        return 0
    return int(offset.total_seconds() // 3600)


def format_utc(value: datetime | None) -> str:
    normalized = as_utc(value)
    if normalized is None:
        return "—"
    return normalized.strftime("%Y-%m-%d %H:%M:%S UTC")


def milliseconds_to_utc(value: int | float | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromtimestamp(float(value) / 1000, tz=timezone.utc)
