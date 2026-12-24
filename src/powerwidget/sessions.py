"""Assemble captures into measurement sessions and compute per-laser results.

A **session** is one measurement run on one instrument. Layouts that write
one file per laser (the Thorlabs PM400 export) are grouped by time: files
whose capture starts are no more than the profile's ``session_gap_minutes``
apart belong to the same session (NEEDS §4, assumption 1).

Each reading's laser is mapped to the profile (MDA-02); its set point comes
from the file or, when the file has none, from the method (origin recorded).
Lasers in the profile with no readings are reported as *not measured*, not
as zero (MET-07).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from powerwidget.methods import Method
from powerwidget.metrics import Linearity, PowerStats, linearity, power_stats
from powerwidget.model import Capture, Reading
from powerwidget.profiles import Laser, Profile

#: Default noise floor (MET-06): readings below it are excluded and counted.
NOISE_FLOOR_MW = 0.001


@dataclass(frozen=True)
class SetPointResult:
    """One laser at one set point."""

    set_point: float | None
    set_point_origin: str | None  # "file", "method", or None (unknown)
    files: tuple[str, ...]
    stats: PowerStats | None
    is_zero: bool = False


@dataclass(frozen=True)
class LaserResult:
    """One laser in a session."""

    laser: Laser
    measured: bool
    expected: bool  # part of the method (or of the profile when there is no method)
    points: tuple[SetPointResult, ...]
    zero_mw: float | None
    linearity: Linearity | None


@dataclass(frozen=True)
class Session:
    """One measurement session on one instrument."""

    profile: Profile
    method: Method | None
    start: datetime
    end: datetime
    captures: tuple[Capture, ...]
    lasers: tuple[LaserResult, ...]
    warnings: tuple[str, ...]

    @property
    def sensor_serials(self) -> tuple[str, ...]:
        """Distinct sensor serials of the session's files."""
        return tuple(
            sorted(
                {
                    str(c.metadata["sensor_serial"])
                    for c in self.captures
                    if c.metadata.get("sensor_serial")
                }
            )
        )


def _order(c: Capture) -> tuple[datetime, str]:
    """Sort key: capture start, then file name (captures here always have a start)."""
    assert c.measured_at is not None
    return (c.measured_at, c.source.name)


def group_captures(
    captures: Sequence[Capture], gap_minutes: float
) -> tuple[list[list[Capture]], list[str]]:
    """Split captures into time-ordered groups; files without a time are refused."""
    problems = [
        f"{c.source.name}: no measurement time in the file; cannot assign it to a session"
        for c in captures
        if c.measured_at is None
    ]
    timed = sorted((c for c in captures if c.measured_at is not None), key=_order)
    groups: list[list[Capture]] = []
    last: datetime | None = None
    for c in timed:
        assert c.measured_at is not None
        if last is None or (c.measured_at - last).total_seconds() > gap_minutes * 60:
            groups.append([])
        groups[-1].append(c)
        last = c.measured_at
    return groups, problems


def _end_time(c: Capture) -> datetime:
    assert c.measured_at is not None
    times = [r.timestamp for r in c.readings if r.timestamp is not None]
    return max([c.measured_at, *times])


def build_session(
    captures: Sequence[Capture],
    profile: Profile,
    method: Method | None = None,
    *,
    noise_floor_mw: float = NOISE_FLOOR_MW,
) -> Session:
    """Compute per-laser results for captures that form one session."""
    warnings: list[str] = []
    for c in captures:
        warnings.extend(c.warnings)
    by_laser: dict[str, list[tuple[Capture, Reading]]] = defaultdict(list)
    matched: dict[str, Laser] = {}  # one match per distinct label, not per reading
    for c in captures:
        lasers_in_file: set[str] = set()
        for r in c.readings:
            assert r.laser is not None
            try:
                if r.laser not in matched:
                    matched[r.laser] = profile.match_laser(r.laser)
                laser = matched[r.laser]
            except KeyError as exc:
                msg = f"{c.source.name}: {exc.args[0]}"
                if msg not in warnings:
                    warnings.append(msg)
                continue
            by_laser[laser.id].append((c, r))
            lasers_in_file.add(laser.id)
        if method is not None:
            for lid in sorted(lasers_in_file):
                warnings.extend(method.check_capture(c, lid))

    # Expected sensor (MDA-03): compare with the profile.
    expected_serial = profile.power_meter.sensor_serial
    if expected_serial:
        for c in captures:
            serial = c.metadata.get("sensor_serial")
            if serial is not None and str(serial) != expected_serial:
                warnings.append(
                    f"{c.source.name}: sensor serial {serial}, "
                    f"profile {profile.id} expects {expected_serial}"
                )

    # Meter wavelength against the laser line (MDA-04).
    for lid, pairs in by_laser.items():
        nominal = profile.laser(lid).wavelength_nm
        off = sorted(
            {
                (c.source.name, r.meter_wavelength_nm)
                for c, r in pairs
                if r.meter_wavelength_nm is not None
                and abs(r.meter_wavelength_nm - nominal) > profile.wavelength_tolerance_nm
            }
        )
        for name, wl in off:
            warnings.append(
                f"{name}: meter set to {wl:g} nm for laser {lid} ({nominal:g} nm), more than "
                f"{profile.wavelength_tolerance_nm:g} nm away (MDA-04)"
            )
    # Calibration age at the time of measurement (MDA-04).
    cal = profile.power_meter.calibration_date
    first = min((c.measured_at for c in captures if c.measured_at is not None), default=None)
    if cal is not None and first is not None:
        months = (first.date() - cal).days / 30.4375
        if months > profile.power_meter.calibration_interval_months:
            warnings.append(
                f"power meter calibrated {cal.isoformat()}, {months:.1f} months before this "
                f"session (limit {profile.power_meter.calibration_interval_months:g}) (MDA-04)"
            )
    elif cal is None and expected_serial:
        warnings.append("power meter calibration date not recorded in the profile (MDA-04)")

    warmup = method.warmup_s if method else 0.0
    results: list[LaserResult] = []
    for laser in profile.lasers:
        expected = method.step_for(laser.id) is not None if method else True
        pairs = by_laser.get(laser.id, [])
        if not pairs:
            results.append(
                LaserResult(
                    laser,
                    measured=False,
                    expected=expected,
                    points=(),
                    zero_mw=None,
                    linearity=None,
                )
            )
            if expected:
                warnings.append(f"laser {laser.id}: not measured in this session (MET-07)")
            continue
        files = sorted({c.source.name for c, _ in pairs})
        if len(files) > 1 and all(r.set_point is None for _, r in pairs):
            warnings.append(
                f"laser {laser.id}: captured in {len(files)} files "
                f"({', '.join(files)}); readings pooled"
            )
        step = method.step_for(laser.id) if method else None
        groups: dict[tuple[float | None, str | None], list[tuple[Capture, Reading]]] = defaultdict(
            list
        )
        for c, r in pairs:
            if r.set_point is not None:
                key: tuple[float | None, str | None] = (r.set_point, "file")
            elif step is not None and step.set_point_pct is not None:
                key = (step.set_point_pct, "method")
            else:
                key = (None, None)
            groups[key].append((c, r))
        points = []
        zero = None
        for (sp, origin), items in sorted(
            groups.items(), key=lambda kv: (kv[0][0] is None, kv[0][0] or 0.0)
        ):
            is_zero = sp == 0
            stats = power_stats(
                [r for _, r in items],
                warmup_s=warmup,
                noise_floor_mw=0.0 if is_zero else noise_floor_mw,
            )
            if is_zero and stats is not None:
                zero = stats.mean_mw
            points.append(
                SetPointResult(
                    sp,
                    origin,
                    tuple(sorted({c.source.name for c, _ in items})),
                    stats,
                    is_zero=is_zero,
                )
            )
            if stats is None and not is_zero:
                warnings.append(
                    f"laser {laser.id}: no usable readings at set point {sp} "
                    "(all below the noise floor or in warm-up)"
                )
        if any(p.set_point is None for p in points) and expected:
            warnings.append(f"laser {laser.id}: set point not recorded in the file or the method")
        lin = linearity(
            [
                (p.set_point, p.stats.mean_mw)
                for p in points
                if p.set_point is not None and p.stats is not None
            ]
        )
        results.append(
            LaserResult(
                laser,
                measured=True,
                expected=expected,
                points=tuple(points),
                zero_mw=zero,
                linearity=lin,
            )
        )

    start = min(c.measured_at for c in captures if c.measured_at is not None)
    end = max(_end_time(c) for c in captures)
    return Session(
        profile=profile,
        method=method,
        start=start,
        end=end,
        captures=tuple(sorted(captures, key=_order)),
        lasers=tuple(results),
        warnings=tuple(dict.fromkeys(warnings)),  # each message once, in order
    )


def build_sessions(
    captures: Sequence[Capture],
    profile: Profile,
    method: Method | None = None,
    *,
    noise_floor_mw: float = NOISE_FLOOR_MW,
) -> tuple[list[Session], list[str]]:
    """Group captures into sessions and compute each; returns sessions and refusals."""
    groups, problems = group_captures(captures, profile.session_gap_minutes)
    sessions = [build_session(g, profile, method, noise_floor_mw=noise_floor_mw) for g in groups]
    return sessions, problems
