"""Baselines, once-available limits, Westgard per segment, trend, overdue (TRK-03 … TRK-12)."""

from __future__ import annotations

from datetime import datetime

import pytest

from powerwidget.tracking.control import Key, all_series, build_series, overdue, tracked_keys


def power(cfg, db, laser="488"):
    return build_series(
        db, cfg.profile("lsm980"), Key("lsm980", laser, None, "unspecified", "power_mw")
    )


@pytest.mark.req("TRK-05")
def test_in_progress_then_provisional(history) -> None:
    cfg, db = history(sessions=4)
    s = power(cfg, db)
    seg = s.current_segment
    assert seg.state == "in progress" and not seg.has_limits
    assert seg.status == "Baseline in progress: 4 of 20 sessions"
    assert all(p.severity == "none" and p.z is None for p in s.points)


@pytest.mark.req("TRK-05")
def test_provisional_limits_without_rules(history) -> None:
    cfg, db = history(sessions=8, step={488: (7, -20.0)})
    s = power(cfg, db)
    seg = s.current_segment
    assert seg.state == "provisional" and seg.has_limits and not seg.rules_apply
    assert seg.status == "Provisional limits from 8 of 20 sessions"
    assert all(p.severity == "none" for p in s.points)  # rules not evaluated yet


@pytest.mark.req("TRK-04", "TRK-06")
def test_established_baseline_and_rules(history) -> None:
    cfg, db = history(sessions=26, step={488: (22, -8.0)})
    s = power(cfg, db)
    seg = s.current_segment
    assert seg.state == "established" and seg.n_baseline == 20
    vals = [p.value for p in s.points[:20]]
    import numpy as np

    assert seg.mean == pytest.approx(np.mean(vals), rel=1e-12)
    assert seg.sd == pytest.approx(np.std(vals, ddof=1), rel=1e-12)
    assert all(p.severity == "rejection" for p in s.points[22:])
    assert "1_3s" in s.points[22].rules
    assert s.latest is s.points[-1]


@pytest.mark.req("TRK-04")
def test_baseline_n_from_profile_and_minimum(history, tmp_config) -> None:
    cfg, db = history(sessions=12, baseline=10)
    assert power(cfg, db).current_segment.state == "established"
    from conftest import set_profile
    from powerwidget.errors import ConfigError
    from powerwidget.settings import load_config

    set_profile(tmp_config, "baseline_sessions: 10 ", "baseline_sessions: 3 ")
    with pytest.raises(ConfigError, match="at least 5"):
        load_config(tmp_config)


@pytest.mark.req("TRK-04")
def test_target_limits(history, tmp_config) -> None:
    from conftest import set_profile

    set_profile(
        tmp_config,
        '{ id: "488", wavelength_nm: 488, aliases: ["488 nm", "L488"], spec_min_mw: null }',
        '{ id: "488", wavelength_nm: 488, aliases: ["488 nm", "L488"], spec_min_mw: null, '
        "targets: { power_mw: { mean: 0.9, sd: 0.01 } } }",
    )
    cfg, db = history(sessions=3)
    s = power(cfg, db)
    assert s.current_segment.state == "target" and s.current_segment.rules_apply
    assert all(p.severity == "rejection" for p in s.points)  # 0.82 is 8 SD below 0.9


@pytest.mark.req("TRK-07", "TRK-08")
def test_rebaseline_and_exclusions(history) -> None:
    cfg, db = history(sessions=26, step={488: (21, -8.0)})
    db.add_event(
        "lsm980",
        "laser replacement",
        datetime(2026, 5, 30),
        "new laser",
        laser="488",
        rebaseline=True,
    )
    db.add_event("lsm980", "service", datetime(2026, 2, 1), "visit")
    db.set_excluded(3, True, "bad placement", laser="488")
    s = power(cfg, db)
    assert len(s.segments) == 2 and s.segments[1].event.kind == "laser replacement"
    assert s.segments[1].state == "provisional"  # 5 sessions since the event
    assert {p.segment for p in s.points[21:]} == {1}
    assert all(p.severity == "none" for p in s.points[21:])  # no rules until established
    assert s.points[2].excluded == "bad placement" and s.points[2].z is None
    assert s.segments[0].n_baseline == 20
    assert [e.kind for e in s.events] == ["service", "laser replacement"]
    assert power(cfg, db, "405").segments.__len__() == 1  # event was for 488 only


@pytest.mark.req("TRK-10")
def test_trend_and_projected_crossing(history) -> None:
    cfg, db = history(
        sessions=24, spec_488=0.6, drift_pct_per_session={488: -1.0}, session_sd_pct=0.1
    )
    s = power(cfg, db)
    t = s.trend
    assert t is not None and t.n == 10
    last10 = [p.value for p in s.points[-10:]]
    expected = 100 * (-0.01 * 0.821 / 7 * 30.4375) / (sum(last10) / 10)
    assert t.pct_per_month == pytest.approx(expected, rel=0.05)
    assert t.limit == 0.6 and t.projected_crossing is not None
    assert t.projected_crossing > s.points[-1].start
    assert s.spec_min == 0.6
    flat = power(cfg, db, "405").trend
    assert flat is not None and flat.projected_crossing is None


@pytest.mark.req("TRK-12")
def test_overdue(history) -> None:
    cfg, db = history(sessions=3)
    late = overdue(db, cfg.profile("lsm980"), now=datetime(2026, 3, 1))
    assert {o.laser for o in late} == {"405", "445", "488", "514", "561", "639"}
    assert next(o for o in late if o.laser == "561").last is None
    assert {o.laser for o in overdue(db, cfg.profile("lsm980"), now=datetime(2026, 1, 25))} == {
        "561"
    }


@pytest.mark.req("TRK-02", "TRK-03")
def test_tracked_keys(history) -> None:
    cfg, db = history(sessions=3)
    keys = tracked_keys(db, cfg.profile("lsm980"))
    assert [k.metric for k in keys[:2]] == ["power_mw", "cv_pct"]
    assert {k.laser for k in keys} == {"405", "445", "488", "514", "639"}
    assert keys[0].label == "lsm980 · 405 · set point not recorded · Power"
    assert len(all_series(db, cfg.profile("lsm980"))) == len(keys)
