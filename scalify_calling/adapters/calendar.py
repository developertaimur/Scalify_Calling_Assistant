"""Calendar adapter. Provider choice remains unresolved; stub is the default."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from scalify_calling.timeutil import utcnow


@dataclass
class CalendarSlot:
    starts_at: datetime
    ends_at: datetime
    timezone_name: str


@dataclass
class CalendarBooking:
    event_id: str
    meeting_url: str
    status: str
    error: str = ""


class CalendarAdapter:
    def availability(self, *, timezone_name: str, days: int, duration_minutes: int) -> list[CalendarSlot]:
        raise NotImplementedError

    def book(
        self,
        *,
        starts_at: datetime,
        duration_minutes: int,
        timezone_name: str,
        title: str,
        attendee_email: str,
    ) -> CalendarBooking:
        raise NotImplementedError


class StubCalendarAdapter(CalendarAdapter):
    """Returns deterministic weekday slots. Does not create a real meeting."""

    def availability(self, *, timezone_name: str, days: int, duration_minutes: int) -> list[CalendarSlot]:
        now = utcnow().replace(minute=0, second=0, microsecond=0) + timedelta(hours=24)
        slots: list[CalendarSlot] = []
        cursor = now
        while len(slots) < max(1, days) * 2:
            if cursor.weekday() < 5 and cursor.hour in {14, 16}:
                slots.append(
                    CalendarSlot(
                        starts_at=cursor,
                        ends_at=cursor + timedelta(minutes=duration_minutes),
                        timezone_name=timezone_name,
                    )
                )
            cursor += timedelta(hours=1)
            if cursor > now + timedelta(days=14):
                break
        return slots[: days * 2]

    def book(
        self,
        *,
        starts_at: datetime,
        duration_minutes: int,
        timezone_name: str,
        title: str,
        attendee_email: str,
    ) -> CalendarBooking:
        if starts_at.tzinfo is None:
            starts_at = starts_at.replace(tzinfo=timezone.utc)
        return CalendarBooking(
            event_id=f"stub-{int(starts_at.timestamp())}",
            meeting_url="",
            status="stub_recorded",
            error=(
                "Stub calendar only. No real meeting was created. "
                "Choose a calendar provider before promising Zoom Meetings links."
            ),
        )


def get_calendar_adapter(provider: str) -> CalendarAdapter:
    if provider == "stub":
        return StubCalendarAdapter()
    return StubCalendarAdapter()
