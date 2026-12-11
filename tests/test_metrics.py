"""Power statistics and linearity against hand calculations (MET-01, MET-03, MET-04, MET-06)."""

from __future__ import annotations

import statistics

import pytest

from powerwidget.metrics import linearity, power_stats
from powerwidget.model import Reading


def readings(values, dt=0.1):
    return [
        Reading(
            row=i + 3, power_mw=v, original_value=v, original_unit="mW", elapsed_s=(i + 1) * dt
        )
        for i, v in enumerate(values)
    ]


@pytest.mark.req("MET-01", "MET-04")
def test_basic_statistics() -> None:
    v = [1.0, 1.2, 0.9, 1.1, 1.05]
    s = power_stats(readings(v))
    assert s is not None
    assert s.n == 5
    assert s.mean_mw == pytest.approx(statistics.fmean(v), rel=1e-12)
    assert s.sd_mw == pytest.approx(statistics.stdev(v), rel=1e-12)
    assert s.cv_pct == pytest.approx(100 * statistics.stdev(v) / statistics.fmean(v), rel=1e-12)
    assert s.peak_to_peak_pct == pytest.approx(100 * 0.3 / statistics.fmean(v), rel=1e-12)
    assert s.duration_s == pytest.approx(0.4)
    assert s.resolution_mw == pytest.approx(0.05)


@pytest.mark.req("MET-04")
def test_drift_of_a_linear_ramp() -> None:
    # 1 mW rising 0.01 mW per s over 60 s → slope 0.6 mW/min on a mean of 1.3 mW.
    v = [1.0 + 0.01 * t for t in range(61)]
    s = power_stats(readings(v, dt=1.0))
    assert s is not None
    assert s.drift_pct_per_min == pytest.approx(100 * 0.6 / statistics.fmean(v), rel=1e-9)


@pytest.mark.req("MET-04")
def test_constant_power_has_zero_spread() -> None:
    s = power_stats(readings([2.0] * 10))
    assert s is not None
    assert s.sd_mw == 0 and s.cv_pct == 0 and s.drift_pct_per_min == pytest.approx(0, abs=1e-9)
    assert s.resolution_mw is None


@pytest.mark.req("MET-06")
def test_warmup_and_noise_floor_excluded_and_counted() -> None:
    v = [0.0001, 0.0002, 1.0, 1.0, 1.0, 0.0005]
    s = power_stats(readings(v, dt=1.0), warmup_s=1.5, noise_floor_mw=0.001)
    assert s is not None
    assert (s.n_warmup, s.n_below_floor, s.n) == (2, 1, 3)
    assert s.mean_mw == 1.0


@pytest.mark.req("MET-01")
def test_no_usable_readings() -> None:
    assert power_stats([]) is None
    assert power_stats(readings([0.0001]), noise_floor_mw=0.001) is None
    single = power_stats(readings([1.0]))
    assert single is not None and single.sd_mw is None and single.cv_pct is None


@pytest.mark.req("MET-03")
def test_linearity_exact_line() -> None:
    li = linearity([(0, 0.0), (10, 1.0), (50, 5.0), (100, 10.0)])
    assert li is not None
    assert li.n_points == 3  # 0 % is a zero reading, not part of the fit
    assert li.slope_mw_per_pct == pytest.approx(0.1)
    assert li.intercept_mw == pytest.approx(0.0, abs=1e-12)
    assert li.r_squared == pytest.approx(1.0)
    assert li.max_deviation_pct == pytest.approx(0.0, abs=1e-9)


@pytest.mark.req("MET-03")
def test_linearity_deviation() -> None:
    li = linearity([(10, 1.0), (50, 5.5), (100, 10.0)])
    assert li is not None and li.r_squared < 1
    assert li.max_deviation_pct > 0
    assert linearity([(10, 1.0), (100, 10.0)]) is None
