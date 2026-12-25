from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from scalify_calling.timeutil import (
    as_utc,
    local_parts,
    utc_offset_hours,
    validate_timezone,
    within_local_hours,
)


def test_unknown_and_abbreviated_timezones_are_rejected():
    assert validate_timezone("  ") is None
    assert validate_timezone("America/New_York") == "America/New_York"
    with pytest.raises(ValueError):
        validate_timezone("EST")
    with pytest.raises(ValueError):
        validate_timezone("UTC+8")


def test_london_daylight_saving_changes_the_local_hour():
    winter = datetime(2026, 1, 15, 8, 30, tzinfo=timezone.utc)
    summer = datetime(2026, 7, 15, 8, 30, tzinfo=timezone.utc)
    assert local_parts(winter, "Europe/London") == (8, 30)
    assert local_parts(summer, "Europe/London") == (9, 30)
    assert within_local_hours(winter, "Europe/London", 9, 17) is False
    assert within_local_hours(summer, "Europe/London", 9, 17) is True
    assert utc_offset_hours(winter, "Europe/London") == 0
    assert utc_offset_hours(summer, "Europe/London") == 1


def test_new_york_spring_forward_and_fall_back():
    before_gap = datetime(2026, 3, 8, 6, 30, tzinfo=timezone.utc)
    after_gap = datetime(2026, 3, 8, 7, 30, tzinfo=timezone.utc)
    assert local_parts(before_gap, "America/New_York") == (1, 30)
    assert local_parts(after_gap, "America/New_York") == (3, 30)

    first = datetime(2026, 11, 1, 1, 30, fold=0, tzinfo=ZoneInfo("America/New_York"))
    second = datetime(2026, 11, 1, 1, 30, fold=1, tzinfo=ZoneInfo("America/New_York"))
    first_utc = first.astimezone(timezone.utc)
    second_utc = second.astimezone(timezone.utc)
    assert second_utc - first_utc == timedelta(hours=1)
    assert as_utc(first_utc).tzinfo == timezone.utc


def test_kuala_lumpur_has_no_daylight_saving_shift():
    january = datetime(2026, 1, 15, 2, 0, tzinfo=timezone.utc)
    july = datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc)
    assert utc_offset_hours(january, "Asia/Kuala_Lumpur") == 8
    assert utc_offset_hours(july, "Asia/Kuala_Lumpur") == 8
    assert local_parts(january, "Asia/Kuala_Lumpur") == local_parts(july, "Asia/Kuala_Lumpur")
