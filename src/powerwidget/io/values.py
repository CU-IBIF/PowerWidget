"""Parsing of numbers, quantities, power units, and times (IMP-04 … IMP-06)."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from powerwidget.errors import ConfigError

#: Factors to milliwatts. Both micro signs (U+00B5 and U+03BC) and "u" are accepted.
POWER_UNITS_TO_MW: dict[str, float] = {
    "W": 1e3,
    "mW": 1.0,
    "uW": 1e-3,
    "µW": 1e-3,
    "μW": 1e-3,
    "nW": 1e-6,
}

_QUANTITY = re.compile(r"^\s*([-+]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][-+]?\d+)?)\s*(\S*)\s*$")


def parse_number(text: str, decimal: str = ".") -> float:
    """Parse a number written with the given decimal separator.

    Raises
    ------
    ValueError
        If the text is not a finite number.
    """
    s = text.strip()
    if decimal == ",":
        s = s.replace(".", "").replace(",", ".") if s.count(",") == 1 else s
    try:
        value = float(s)
    except ValueError:
        raise ValueError(f"{text.strip()!r} is not a number") from None
    if not math.isfinite(value):
        raise ValueError(f"{text.strip()!r} is not a finite number")
    return value


def parse_quantity(text: str, expected_unit: str | None, decimal: str = ".") -> float:
    """Parse ``"405 nm"``-style text; the unit, if written, must be ``expected_unit``."""
    m = _QUANTITY.match(text)
    if not m:
        raise ValueError(f"{text.strip()!r} is not a number with a unit")
    value = parse_number(m.group(1), decimal)
    unit = m.group(2)
    if expected_unit is not None and unit and unit != expected_unit:
        raise ValueError(f"{text.strip()!r}: expected unit {expected_unit!r}, found {unit!r}")
    return value


def power_to_mw(value: float, unit: str) -> float:
    """Convert a power value to milliwatts; unknown units are refused (IMP-05)."""
    try:
        return value * POWER_UNITS_TO_MW[unit.strip()]
    except KeyError:
        known = ", ".join(sorted(POWER_UNITS_TO_MW))
        raise ValueError(f"unknown power unit {unit.strip()!r} (known: {known})") from None


def parse_datetime(text: str, formats: tuple[str, ...]) -> datetime:
    """Parse a date and time with the first matching format.

    ``%p`` matches ``am``/``pm`` in any case. A format with no date part
    returns a time on 1900-01-01; see :func:`combine_time`.
    """
    s = " ".join(text.split())
    for fmt in formats:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    raise ValueError(f"{text.strip()!r} matches none of the formats {list(formats)}")


def parse_date(text: str, formats: tuple[str, ...]) -> date:
    """Parse a date with the first matching format (``%Y-%m-%d`` is always tried)."""
    return parse_datetime(text, (*formats, "%Y-%m-%d")).date()


def combine_time(value: datetime, day: date | None) -> datetime:
    """Put a time-only value (parsed as 1900-01-01) on the session's day."""
    if value.date() == date(1900, 1, 1) and day is not None:
        return datetime.combine(
            day, time(value.hour, value.minute, value.second, value.microsecond)
        )
    return value


def wall_time(t: datetime, tz: str | None) -> datetime:
    """``t`` as naive wall-clock time in zone ``tz``; naive times are local already."""
    if t.tzinfo is None:
        return t
    return (t.astimezone(zone(tz)) if tz else t).replace(tzinfo=None)


def at_or_before(a: datetime, b: datetime, tz: str | None) -> bool:
    """Whether ``a`` is at or before ``b``; a naive time is wall-clock time in zone ``tz``."""
    if a.tzinfo is not None and b.tzinfo is not None:
        return a <= b
    return wall_time(a, tz) <= wall_time(b, tz)


def zone(name: str) -> ZoneInfo:
    """Return the IANA time zone ``name``, or raise :class:`ConfigError`."""
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ConfigError(
            f"unknown time zone {name!r} (use an IANA name such as 'America/Denver')"
        ) from None
