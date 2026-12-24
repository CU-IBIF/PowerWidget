"""Overall PASS / WARNING / FAIL status per laser and per instrument (REP-07, MET-07).

As in PSFWidget, a laser **fails** if its power is below the profile's spec
minimum or a tracked metric breaks a Westgard rejection rule at this session;
it is a **warning** if a tracked metric breaks only the 1_2s rule, if it was
expected but not measured (MET-07), or if the meter wavelength did not match
the laser (MDA-04). It **passes** if at least one spec or control check was
evaluated and none failed or warned. With no spec limits and no established
control limits it is **not evaluated**: a report never says PASS when
nothing was checked.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from powerwidget.profiles import Profile
from powerwidget.report.document import Status, worst
from powerwidget.tracking.control import Series
from powerwidget.tracking.metrics import METRICS
from powerwidget.tracking.store import Database, SessionRow


@dataclass(frozen=True)
class LaserStatus:
    """The status of one laser in a session and why."""

    laser: str
    status: Status
    reasons: tuple[str, ...]


def laser_status(
    db: Database, profile: Profile, session: SessionRow, laser: str, series: Sequence[Series]
) -> LaserStatus:
    """Status of one laser of a session; ``series`` are the instrument's tracked series."""
    info = session.lasers.get(laser, {"measured": False, "expected": False})
    excluded = db.is_excluded(session.id, laser)
    if excluded:
        return LaserStatus(laser, Status.NOT_EVALUATED, (f"excluded: {excluded}",))
    if not info["measured"]:
        if info["expected"]:
            return LaserStatus(laser, Status.WARNING, ("not measured in this session",))
        return LaserStatus(laser, Status.NOT_EVALUATED, ("not in the method; not measured",))
    reasons: list[str] = []
    failed = warned = evaluated = False
    spec = profile.laser(laser).spec_min_mw
    if spec is not None:
        for m in db.metrics(session.id):
            if m.laser == laser and m.metric == "power_mw":
                sp = "" if m.set_point is None else f" at {m.set_point:g} %"
                if m.value < spec:
                    failed = True
                    reasons.append(f"power {m.value:.4g} mW{sp} is below spec {spec:g} mW")
                else:
                    evaluated = True
    for s in series:
        if s.key.laser != laser:
            continue
        p = s.point(session.id)
        if p is None or p.excluded:
            continue
        label = METRICS[s.key.metric].label
        if p.severity == "rejection":
            failed = True
            reasons.append(f"{label}: Westgard {', '.join(p.rules)}")
        elif p.severity == "warning":
            warned = True
            reasons.append(f"{label}: Westgard {', '.join(p.rules)}")
        elif p.severity == "ok":
            evaluated = True
    for w in session.warnings:
        if f"for laser {laser} (" in w and "MDA-04" in w:
            warned = True
            reasons.append("meter wavelength did not match the laser")
    if failed:
        status = Status.FAIL
    elif warned:
        status = Status.WARNING
    elif evaluated:
        status = Status.PASS
        reasons.append("all spec and control checks passed")
    else:
        status = Status.NOT_EVALUATED
        reasons.append("no spec limit set and no control limits established yet")
    return LaserStatus(laser, status, tuple(dict.fromkeys(reasons)))


def session_status(
    db: Database, profile: Profile, session: SessionRow, series: Sequence[Series]
) -> list[LaserStatus]:
    """Status of every laser of the profile in a session."""
    return [laser_status(db, profile, session, lz.id, series) for lz in profile.lasers]


def overall(statuses: Sequence[LaserStatus]) -> Status:
    """The most severe laser status (an excluded session is not evaluated)."""
    return worst([s.status for s in statuses])
