"""The metrics stored per session, and how a session is flattened into them (MET-08, TRK-02).

Every metric is stored with its unit, the number of readings it used, and the
hash of the settings that produced it. Metrics of one laser at one set point
are keyed by ``(laser, set_point)``; linearity belongs to the laser as a whole
and has no set point.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from powerwidget.sessions import LaserResult, Session


@dataclass(frozen=True)
class MetricInfo:
    """What a metric is and how it is shown."""

    label: str
    unit: str
    per_set_point: bool = True
    higher_is_better: bool | None = None


METRICS: dict[str, MetricInfo] = {
    "power_mw": MetricInfo("Power", "mW", higher_is_better=True),
    "sd_mw": MetricInfo("SD", "mW"),
    "min_mw": MetricInfo("Minimum", "mW"),
    "max_mw": MetricInfo("Maximum", "mW"),
    "cv_pct": MetricInfo("CV", "%", higher_is_better=False),
    "p2p_pct": MetricInfo("Peak-to-peak", "%", higher_is_better=False),
    "drift_pct_per_min": MetricInfo("Drift", "%/min"),
    "duration_s": MetricInfo("Duration", "s"),
    "resolution_mw": MetricInfo("Meter step", "mW"),
    "n_warmup": MetricInfo("Readings in warm-up", ""),
    "n_below_floor": MetricInfo("Readings below noise floor", ""),
    "pct_of_spec": MetricInfo("Power / spec minimum", "%", higher_is_better=True),
    "pct_of_nominal": MetricInfo("Power / nominal output", "%", higher_is_better=True),
    "zero_mw": MetricInfo("Zero reading", "mW", per_set_point=False),
    "lin_slope": MetricInfo("Linearity slope", "mW/%", per_set_point=False),
    "lin_intercept": MetricInfo("Linearity intercept", "mW", per_set_point=False),
    "lin_r2": MetricInfo("Linearity R²", "", per_set_point=False, higher_is_better=True),
    "lin_max_dev_pct": MetricInfo(
        "Linearity max deviation", "%", per_set_point=False, higher_is_better=False
    ),
}


@dataclass(frozen=True)
class MetricRow:
    """One stored metric value."""

    laser: str
    set_point: float | None
    metric: str
    value: float
    n: int

    @property
    def unit(self) -> str:
        """The metric's unit."""
        return METRICS[self.metric].unit


def laser_metric_rows(lr: LaserResult) -> list[MetricRow]:
    """Metric rows for one laser of a session (none when it was not measured)."""
    rows: list[MetricRow] = []
    lid = lr.laser.id
    for p in lr.points:
        s = p.stats
        if s is None or p.is_zero:
            continue
        values: dict[str, float | None] = {
            "power_mw": s.mean_mw,
            "sd_mw": s.sd_mw,
            "min_mw": s.min_mw,
            "max_mw": s.max_mw,
            "cv_pct": s.cv_pct,
            "p2p_pct": s.peak_to_peak_pct,
            "drift_pct_per_min": s.drift_pct_per_min,
            "duration_s": s.duration_s,
            "resolution_mw": s.resolution_mw,
            "n_warmup": float(s.n_warmup),
            "n_below_floor": float(s.n_below_floor),
            "pct_of_spec": (
                100.0 * s.mean_mw / lr.laser.spec_min_mw if lr.laser.spec_min_mw else None
            ),
            "pct_of_nominal": (
                100.0 * s.mean_mw / lr.laser.nominal_mw if lr.laser.nominal_mw else None
            ),
        }
        rows.extend(
            MetricRow(lid, p.set_point, name, float(v), s.n)
            for name, v in values.items()
            if v is not None
        )
    n_points = len([p for p in lr.points if p.stats is not None and not p.is_zero])
    if lr.zero_mw is not None:
        zero_n = next((p.stats.n for p in lr.points if p.is_zero and p.stats), 0)
        rows.append(MetricRow(lid, None, "zero_mw", lr.zero_mw, zero_n))
    if lr.linearity is not None:
        lin = lr.linearity
        for name, v in (
            ("lin_slope", lin.slope_mw_per_pct),
            ("lin_intercept", lin.intercept_mw),
            ("lin_r2", lin.r_squared),
            ("lin_max_dev_pct", lin.max_deviation_pct),
        ):
            rows.append(MetricRow(lid, None, name, v, n_points))
    return rows


def session_metric_rows(session: Session) -> list[MetricRow]:
    """All metric rows of a session; values that are not finite numbers are left out."""
    return [
        row for lr in session.lasers for row in laser_metric_rows(lr) if math.isfinite(row.value)
    ]
