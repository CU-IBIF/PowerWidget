"""Power statistics, short-term stability, and linearity (MET-01, MET-03, MET-04, MET-06).

Definitions (metric version 1):

- mean, sample SD (n − 1), minimum, maximum of the readings used;
- CV % = 100 · SD / mean; peak-to-peak % = 100 · (max − min) / mean;
- drift = least-squares slope of power against elapsed time, as % of the
  mean per minute (needs ≥ 3 readings with elapsed times);
- resolution = smallest step between distinct values, so that a CV near the
  meter's digitisation step can be recognised as such;
- readings in the first ``warmup_s`` seconds, and readings below the noise
  floor, are excluded and counted (MET-06);
- linearity = least-squares line of mean power against set point (> 0 %) over
  ≥ 3 set points: slope, intercept, R², and the largest deviation from the
  line as % of the fitted power at the highest set point.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from powerwidget.model import Reading

METRIC_VERSION = 1


@dataclass(frozen=True)
class PowerStats:
    """Statistics of the readings of one laser at one set point."""

    n: int
    n_warmup: int
    n_below_floor: int
    mean_mw: float
    sd_mw: float | None
    min_mw: float
    max_mw: float
    cv_pct: float | None
    peak_to_peak_pct: float | None
    duration_s: float | None
    drift_pct_per_min: float | None
    resolution_mw: float | None
    metric_version: int = METRIC_VERSION


@dataclass(frozen=True)
class Linearity:
    """Linearity of power against set point."""

    n_points: int
    slope_mw_per_pct: float
    intercept_mw: float
    r_squared: float
    max_deviation_pct: float
    metric_version: int = METRIC_VERSION


def _seconds(readings: Sequence[Reading]) -> list[float | None]:
    """Seconds from the capture start: elapsed times, else differences of time stamps."""
    if all(r.elapsed_s is not None for r in readings):
        return [r.elapsed_s for r in readings]
    stamps = [r.timestamp for r in readings]
    if all(s is not None for s in stamps):
        first = min(s for s in stamps if s is not None)
        return [(s - first).total_seconds() if s is not None else None for s in stamps]
    return [None] * len(readings)


def power_stats(
    readings: Sequence[Reading], *, warmup_s: float = 0.0, noise_floor_mw: float = 0.0
) -> PowerStats | None:
    """Statistics of ``readings`` (one laser, one set point); ``None`` if none are usable."""
    if not readings:
        return None
    secs = _seconds(readings)
    t0 = min((s for s in secs if s is not None), default=None)
    kept: list[Reading] = []
    times: list[float | None] = []
    n_warm = n_floor = 0
    for r, sec in zip(readings, secs, strict=True):
        if warmup_s > 0 and sec is not None and t0 is not None and sec - t0 < warmup_s:
            n_warm += 1
        elif r.power_mw < noise_floor_mw:
            n_floor += 1
        else:
            kept.append(r)
            times.append(sec)
    if not kept:
        return None
    p = np.array([r.power_mw for r in kept], dtype=float)
    mean = float(p.mean())
    n = p.size
    sd = float(p.std(ddof=1)) if n >= 2 else None
    pmin, pmax = float(p.min()), float(p.max())
    cv = 100.0 * sd / mean if sd is not None and mean > 0 else None
    p2p = 100.0 * (pmax - pmin) / mean if n >= 2 and mean > 0 else None

    duration = drift = None
    if all(t is not None for t in times):
        t = np.array(times, dtype=float)
        duration = float(t.max() - t.min()) if n >= 2 else 0.0
        if n >= 3 and duration > 0 and mean > 0:
            slope = float(np.polyfit(t, p, 1)[0])  # mW per s
            drift = 100.0 * slope * 60.0 / mean
    steps = np.diff(np.unique(p))
    resolution = float(steps.min()) if steps.size else None
    return PowerStats(
        n=n,
        n_warmup=n_warm,
        n_below_floor=n_floor,
        mean_mw=mean,
        sd_mw=sd,
        min_mw=pmin,
        max_mw=pmax,
        cv_pct=cv,
        peak_to_peak_pct=p2p,
        duration_s=duration,
        drift_pct_per_min=drift,
        resolution_mw=resolution,
    )


def linearity(points: Sequence[tuple[float, float]]) -> Linearity | None:
    """Fit mean power (mW) against set point (%); ``None`` with fewer than 3 set points > 0."""
    pts = sorted((sp, mw) for sp, mw in points if sp > 0)
    if len({sp for sp, _ in pts}) < 3:
        return None
    x = np.array([sp for sp, _ in pts], dtype=float)
    y = np.array([mw for _, mw in pts], dtype=float)
    slope, intercept = (float(v) for v in np.polyfit(x, y, 1))
    fit = slope * x + intercept
    ss_res = float(((y - fit) ** 2).sum())
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 1.0
    top = slope * x.max() + intercept
    max_dev = 100.0 * float(np.abs(y - fit).max()) / top if top > 0 else float("nan")
    return Linearity(
        n_points=len(pts),
        slope_mw_per_pct=slope,
        intercept_mw=intercept,
        r_squared=r2,
        max_deviation_pct=max_dev,
    )
