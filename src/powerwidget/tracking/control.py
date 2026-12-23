"""Control limits, "once available" baselines, Westgard rules, trends (TRK-03 … TRK-10, TRK-12).

A tracked **series** is one metric of one configuration: instrument → laser →
measurement plane → set point (TRK-02). Its history is cut into **segments**
at every event marked *rebaseline* for the instrument or that laser (TRK-07).
Each segment's control limits come from (TRK-04):

* the laser's target mean and SD for the metric, when the profile gives one;
* otherwise the first N included sessions of the segment (N from the
  profile, default 20).

Until a segment has N sessions its state is *in progress* (fewer than 5: no
limits) or *provisional* (5 … N − 1: limits from the sessions so far, shown
as provisional, when the profile allows). Westgard rules are evaluated only
when limits are *established* (TRK-05, TRK-06). Excluded sessions are shown
but take no part in limits or rules (TRK-08).
"""

from __future__ import annotations

import contextlib
import math
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import numpy as np

from powerwidget.io.values import at_or_before
from powerwidget.profiles import Laser, Profile
from powerwidget.tracking.metrics import METRICS
from powerwidget.tracking.store import Database, Event, MetricValue
from powerwidget.tracking.westgard import evaluate, parse_rules, severity

MIN_BASELINE = 5
DAYS_PER_MONTH = 30.4375
#: An SD below this fraction of the mean is rounding error: the values are identical.
MIN_RELATIVE_SD = 1e-9


@dataclass(frozen=True)
class Key:
    """One tracked series (TRK-02)."""

    instrument: str
    laser: str
    set_point: float | None
    plane: str
    metric: str

    @property
    def label(self) -> str:
        """e.g. ``lsm980 · 488 · 10 % · Power``."""
        sp = "set point not recorded" if self.set_point is None else f"{self.set_point:g} %"
        if not METRICS[self.metric].per_set_point:
            sp = "all set points"
        plane = "" if self.plane == "unspecified" else f" · {self.plane}"
        return f"{self.instrument} · {self.laser}{plane} · {sp} · {METRICS[self.metric].label}"


@dataclass
class Segment:
    """A run of sessions between rebaselines, with its limits."""

    index: int
    event: Event | None
    state: str  # "in progress", "provisional", "established", "target"
    n_baseline: int
    n_needed: int
    mean: float | None = None
    sd: float | None = None
    baseline_span: tuple[datetime, datetime] | None = None
    """Start of the first and last session the limits come from."""

    @property
    def has_limits(self) -> bool:
        """Whether limits are drawn."""
        return self.mean is not None and self.sd is not None

    @property
    def rules_apply(self) -> bool:
        """Whether Westgard rules are evaluated (only on established or target limits)."""
        return self.state in ("established", "target") and bool(self.sd)

    @property
    def status(self) -> str:
        """Human-readable state, as on the chart (TRK-05)."""
        if self.state == "in progress":
            return f"Baseline in progress: {self.n_baseline} of {self.n_needed} sessions"
        if self.state == "provisional":
            return f"Provisional limits from {self.n_baseline} of {self.n_needed} sessions"
        if self.state == "target":
            return "Target mean and SD from the instrument profile"
        return f"Baseline of {self.n_baseline} sessions"


@dataclass
class Point:
    """One session's value in a series."""

    session_id: int
    start: datetime
    value: float
    unit: str
    n: int
    segment: int
    excluded: str | None = None
    z: float | None = None
    rules: tuple[str, ...] = ()
    severity: str = "none"  # ok, warning, rejection, none


@dataclass
class Trend:
    """Slope over the latest sessions and the projected spec crossing (TRK-10)."""

    n: int
    pct_per_month: float
    projected_crossing: datetime | None
    limit: float | None


@dataclass
class Series:
    """A tracked metric over time, with limits, rule results, and trend."""

    key: Key
    unit: str
    points: list[Point]
    segments: list[Segment]
    events: list[Event]
    spec_min: float | None
    trend: Trend | None = None
    rules: tuple[str, ...] = field(default_factory=tuple)

    @property
    def latest(self) -> Point | None:
        """The latest included point."""
        inc = [p for p in self.points if p.excluded is None]
        return inc[-1] if inc else None

    def point(self, session_id: int) -> Point | None:
        """The point of a session, if it has one."""
        return next((p for p in self.points if p.session_id == session_id), None)

    @property
    def current_segment(self) -> Segment:
        """The latest segment."""
        return self.segments[-1]


def _naive(t: datetime) -> datetime:
    return t.astimezone(UTC).replace(tzinfo=None) if t.tzinfo is not None else t


def _laser(profile: Profile, laser: str) -> Laser | None:
    """A laser of the profile, or ``None`` for one that was removed from it since."""
    return next((x for x in profile.lasers if x.id == laser), None)


def _limits(values: list[float]) -> tuple[float, float]:
    """Mean and sample SD; the SD of values that differ only by rounding is 0."""
    arr = np.array(values)
    mean, sd = float(arr.mean()), float(arr.std(ddof=1))
    return mean, sd if sd > MIN_RELATIVE_SD * abs(mean) else 0.0


def spec_limit(profile: Profile, laser: str, metric: str) -> float | None:
    """The lower spec limit of a metric, when the profile has one (TRK-09)."""
    found = _laser(profile, laser)
    spec = found.spec_min_mw if found else None
    if spec is None:
        return None
    if metric == "power_mw":
        return spec
    if metric == "pct_of_spec":
        return 100.0
    return None


def build_series(db: Database, profile: Profile, key: Key) -> Series:
    """Assemble a series from the database and evaluate it."""
    values: list[MetricValue] = db.series(
        key.instrument, key.laser, key.set_point, key.metric, key.plane
    )
    events = db.events(key.instrument, key.laser)
    rebaselines = [e for e in events if e.rebaseline]
    exclusions = db.exclusions()
    tracking = profile.tracking
    known = _laser(profile, key.laser)
    target = known.targets.get(key.metric) if known else None

    def segment_of(t: datetime) -> int:
        return sum(1 for e in rebaselines if at_or_before(e.occurred_at, t, profile.timezone))

    points = []
    for v in values:
        excluded = exclusions.get((v.session_id, None)) or exclusions.get(
            (v.session_id, key.laser)
        )
        points.append(
            Point(v.session_id, v.start, v.value, v.unit, v.n, segment_of(v.start), excluded)
        )
    segments: list[Segment] = []
    rules = parse_rules(tracking.rules_for(key.metric))
    for index in range(len(rebaselines) + 1):
        event = rebaselines[index - 1] if index > 0 else None
        members = [p for p in points if p.segment == index]
        included = [p for p in members if p.excluded is None and math.isfinite(p.value)]
        n_needed = tracking.baseline_sessions
        base = included[:n_needed]
        seg = Segment(index, event, "in progress", len(base), n_needed)
        if target is not None:
            seg.state, seg.mean, seg.sd = "target", target[0], target[1]
        elif len(base) >= n_needed:
            seg.state = "established"
            seg.mean, seg.sd = _limits([p.value for p in base])
        elif len(base) >= MIN_BASELINE and tracking.provisional:
            seg.state = "provisional"
            seg.mean, seg.sd = _limits([p.value for p in base])
        if seg.state in ("established", "provisional"):
            seg.baseline_span = (base[0].start, base[-1].start)
        segments.append(seg)
        if seg.has_limits and seg.sd:
            assert seg.mean is not None
            for p in included:
                p.z = (p.value - seg.mean) / seg.sd
        if seg.rules_apply:
            found = evaluate([p.z for p in included], rules)
            for p, violated in zip(included, found, strict=True):
                p.rules = tuple(sorted(r.value for r in violated))
                p.severity = severity(violated)
    series = Series(
        key=key,
        unit=METRICS[key.metric].unit,
        points=points,
        segments=segments,
        events=events,
        spec_min=spec_limit(profile, key.laser, key.metric),
        rules=tuple(r.value for r in rules),
    )
    series.trend = trend(series, tracking.trend_sessions)
    return series


def trend(series: Series, n: int) -> Trend | None:
    """Least-squares slope of the last ``n`` included sessions of the latest segment."""
    seg = series.current_segment.index
    pts = [p for p in series.points if p.segment == seg and p.excluded is None][-n:]
    if len(pts) < 3:
        return None
    t0 = _naive(pts[0].start)
    days = np.array([(_naive(p.start) - t0).total_seconds() / 86400 for p in pts])
    if float(days.max() - days.min()) <= 0:
        return None
    y = np.array([p.value for p in pts])
    slope, intercept = (float(v) for v in np.polyfit(days, y, 1))
    mean = float(y.mean())
    pct = 100.0 * slope * DAYS_PER_MONTH / mean if mean else float("nan")
    crossing = None
    limit = series.spec_min
    if limit is not None and slope < 0:
        last_fit = slope * days[-1] + intercept
        if last_fit > limit:
            d = (limit - intercept) / slope
            with contextlib.suppress(OverflowError):  # practically flat: never reached
                crossing = pts[0].start + timedelta(days=float(d))
    return Trend(len(pts), pct, crossing, limit)


def tracked_keys(db: Database, profile: Profile) -> list[Key]:
    """Every tracked series of an instrument that has values, in laser and set-point order."""
    wanted = set(profile.tracking.metrics)
    order = {m: i for i, m in enumerate(profile.tracking.metrics)}
    keys = [
        Key(profile.id, laser, sp, plane, metric)
        for laser, sp, plane, metric in db.metric_keys(profile.id)
        if metric in wanted
    ]
    lasers = {laser.id: i for i, laser in enumerate(profile.lasers)}
    return sorted(
        keys,
        key=lambda k: (
            lasers.get(k.laser, 99),
            k.plane,
            k.set_point is None,
            k.set_point or 0.0,
            order[k.metric],
        ),
    )


def all_series(db: Database, profile: Profile) -> list[Series]:
    """Series of every tracked key that has at least one value."""
    out = []
    for k in tracked_keys(db, profile):
        s = build_series(db, profile, k)
        if s.points:
            out.append(s)
    return out


@dataclass(frozen=True)
class Overdue:
    """A laser with no valid session within the profile's interval (TRK-12)."""

    laser: str
    last: datetime | None
    days: float | None


def overdue(db: Database, profile: Profile, now: datetime | None = None) -> list[Overdue]:
    """Lasers of the profile that are overdue for measurement."""
    now = now or datetime.now(UTC)
    excluded = db.exclusions()
    last: dict[str, datetime] = {}
    for s in db.sessions(profile.id):
        if (s.id, None) in excluded:
            continue
        for lid, info in s.lasers.items():
            if info["measured"] and (s.id, lid) not in excluded:
                last[lid] = s.start
    out = []
    for laser in profile.lasers:
        t = last.get(laser.id)
        if t is None:
            out.append(Overdue(laser.id, None, None))
            continue
        age = (_naive(now) - _naive(t)).total_seconds() / 86400
        if age > profile.tracking.overdue_days:
            out.append(Overdue(laser.id, t, age))
    return out
