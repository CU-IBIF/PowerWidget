"""Schedules (AUT-02); ported from PSFWidget tests/test_cron.py and test_automation.py (44e3689)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from powerwidget.automation.schedule import ScheduleError, parse_cron, parse_schedule


@pytest.mark.req("AUT-02")
@pytest.mark.parametrize(
    ("expression", "now", "expected"),
    [
        ("30 7 * * *", datetime(2026, 3, 4, 8, 0), datetime(2026, 3, 4, 7, 30)),
        ("30 7 * * *", datetime(2026, 3, 4, 7, 29), datetime(2026, 3, 3, 7, 30)),
        ("30 7 * * *", datetime(2026, 3, 4, 7, 30), datetime(2026, 3, 4, 7, 30)),
        ("*/15 * * * *", datetime(2026, 3, 4, 8, 44), datetime(2026, 3, 4, 8, 30)),
        ("0 8-18/2 * * *", datetime(2026, 3, 4, 13, 5), datetime(2026, 3, 4, 12, 0)),
        ("0 9 * * 1-5", datetime(2026, 3, 8, 12, 0), datetime(2026, 3, 6, 9, 0)),  # Sun → Fri
        ("0 9 * * sat,sun", datetime(2026, 3, 4, 12, 0), datetime(2026, 3, 1, 9, 0)),
        ("0 9 * * 7", datetime(2026, 3, 4, 12, 0), datetime(2026, 3, 1, 9, 0)),  # 7 = Sunday
        ("15 6 1,15 * *", datetime(2026, 3, 14, 0, 0), datetime(2026, 3, 1, 6, 15)),
        ("0 0 1 jan *", datetime(2026, 6, 1), datetime(2026, 1, 1, 0, 0)),
        ("0 0 31 * *", datetime(2026, 3, 30), datetime(2026, 1, 31, 0, 0)),  # Feb has none
        # Both day fields restricted: either matches (cron semantics).
        ("0 12 13 * 5", datetime(2026, 3, 13, 13, 0), datetime(2026, 3, 13, 12, 0)),
        ("0 12 13 * 5", datetime(2026, 3, 11, 13, 0), datetime(2026, 3, 6, 12, 0)),
    ],
)
def test_latest_occurrence(expression: str, now: datetime, expected: datetime) -> None:
    assert parse_cron(expression).latest(now) == expected


@pytest.mark.req("AUT-02")
def test_cron_schedule_due_logic_and_time_zones() -> None:
    schedule = parse_schedule("cron 30 7 * * mon")
    assert schedule.kind == "cron"
    first_seen = datetime(2026, 3, 2, 6, 0)  # Monday before 07:30
    assert not schedule.is_due(datetime(2026, 3, 2, 7, 0), None, first_seen)
    assert schedule.is_due(datetime(2026, 3, 2, 7, 31), None, first_seen)
    ran = datetime(2026, 3, 2, 7, 31)
    assert not schedule.is_due(datetime(2026, 3, 5, 9, 0), ran, first_seen)
    assert schedule.is_due(datetime(2026, 3, 9, 7, 30), ran, first_seen)
    # Aware times (as the runner uses) keep their zone; a later DST change does
    # not make a job run twice, because "due" compares against the last run.
    cet = timezone(timedelta(hours=1))
    aware = datetime(2026, 3, 30, 7, 31, tzinfo=cet)
    assert schedule.latest_occurrence(aware) == datetime(2026, 3, 30, 7, 30, tzinfo=cet)
    utc_run = datetime(2026, 3, 30, 6, 31, tzinfo=UTC)
    assert not schedule.is_due(aware + timedelta(minutes=5), utc_run.astimezone(cet), first_seen)


@pytest.mark.req("AUT-02", "AUT-04")
@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("cron 30 7 * *", "5 fields"),
        ("cron 61 7 * * *", "minute: 61 is outside"),
        ("cron 0 7 * * funday", "not a number"),
        ("cron 0 7 5-1 * *", "runs backwards"),
        ("cron */0 7 * * *", "invalid step"),
    ],
)
def test_bad_cron_expressions(text: str, message: str) -> None:
    with pytest.raises(ScheduleError, match=message):
        parse_schedule(text)


T0 = datetime(2026, 3, 2, 6, 0, tzinfo=UTC)  # a Monday


@pytest.mark.req("AUT-02")
@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("every 15 minutes", "interval"),
        ("Every 2 Hours", "interval"),
        ("every 1 day", "interval"),
        ("daily 07:30", "daily"),
        ("weekly monday 7:30", "weekly"),
        ("monthly 1 23:59", "monthly"),
        ("off", "off"),
        ("", "off"),
    ],
)
def test_parse_schedule(text: str, kind: str) -> None:
    assert parse_schedule(text).kind == kind


@pytest.mark.req("AUT-02")
@pytest.mark.parametrize(
    "text",
    [
        "hourly",
        "every 0 minutes",
        "daily 25:00",
        "weekly someday 07:00",
        "monthly 31 07:00",
        "daily",
        "every minutes",
    ],
)
def test_parse_schedule_rejects(text: str) -> None:
    with pytest.raises(ScheduleError):
        parse_schedule(text)


@pytest.mark.req("AUT-02")
def test_interval_due() -> None:
    schedule = parse_schedule("every 15 minutes")
    assert schedule.is_due(T0, None, T0)
    assert not schedule.is_due(T0 + timedelta(minutes=14), T0, T0)
    assert schedule.is_due(T0 + timedelta(minutes=15), T0, T0)


@pytest.mark.req("AUT-02")
def test_calendar_schedules_wait_for_their_time() -> None:
    weekly = parse_schedule("weekly monday 07:30")
    start = datetime(2026, 3, 2, 6, 0)  # Monday 06:00, naive local
    assert not weekly.is_due(start, None, start)  # not yet 07:30
    at = datetime(2026, 3, 2, 7, 31)
    assert weekly.is_due(at, None, start)
    assert not weekly.is_due(at + timedelta(days=3), at, start)  # already ran this week
    assert weekly.is_due(at + timedelta(days=7), at, start)
    monthly = parse_schedule("monthly 15 08:00")
    assert monthly.latest_occurrence(datetime(2026, 3, 10)) == datetime(2026, 2, 15, 8, 0)
    assert monthly.latest_occurrence(datetime(2026, 1, 10)) == datetime(2025, 12, 15, 8, 0)
    daily = parse_schedule("daily 07:30")
    assert daily.latest_occurrence(datetime(2026, 3, 2, 7, 0)) == datetime(2026, 3, 1, 7, 30)
    assert not parse_schedule("off").is_due(at, None, start)
