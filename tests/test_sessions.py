"""Grouping files into sessions and per-laser results (IMP-01, MET-07, MET-09)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from conftest import EXAMPLES
from powerwidget.io import read_file
from powerwidget.mappings import load_mapping, load_mappings
from powerwidget.methods import load_methods
from powerwidget.profiles import Laser, load_profiles
from powerwidget.sessions import build_session, build_sessions

OPM = load_mappings(None)["thorlabs_pm400_opm"]


def read_dir(d):
    return [read_file(f, OPM) for f in sorted(d.glob("*.csv"))]


@pytest.fixture
def lsm980(config_dir):
    return load_profiles(config_dir)["lsm980"]


@pytest.fixture
def method(config_dir):
    return load_methods(config_dir)["lsm980-open-aperture"]


@pytest.mark.req("IMP-01")
def test_files_minutes_apart_form_one_session(opm_session, lsm980) -> None:
    sessions, problems = build_sessions(read_dir(opm_session()), lsm980)
    assert problems == [] and len(sessions) == 1
    assert [lr.laser.id for lr in sessions[0].lasers if lr.measured] == [
        "405",
        "445",
        "488",
        "514",
        "639",
    ]


@pytest.mark.req("IMP-01")
def test_gap_splits_sessions(opm_session, lsm980) -> None:
    d = opm_session(step_minutes=90)
    sessions, _ = build_sessions(read_dir(d), lsm980)
    assert len(sessions) == 5


@pytest.mark.req("MET-07")
def test_missing_lasers_without_method(opm_session, lsm980) -> None:
    s = build_sessions(read_dir(opm_session(lasers=((405, 3e-3),))), lsm980)[0][0]
    missing = [lr.laser.id for lr in s.lasers if not lr.measured]
    assert missing == ["445", "488", "514", "561", "639"]
    assert all(f"laser {m}: not measured in this session (MET-07)" in s.warnings for m in missing)


@pytest.mark.req("MET-07", "MDA-08")
def test_with_method_only_method_lasers_are_expected(opm_session, lsm980, method) -> None:
    s = build_sessions(read_dir(opm_session()), lsm980, method)[0][0]
    by = {lr.laser.id: lr for lr in s.lasers}
    assert not by["561"].expected and not by["561"].measured
    assert not any("561" in w for w in s.warnings)


@pytest.mark.req("MDA-08")
def test_set_point_from_method(opm_session, lsm980, method) -> None:
    steps = tuple(replace(st, set_point_pct=2.0) for st in method.lasers)
    m2 = replace(method, lasers=steps)
    s = build_sessions(read_dir(opm_session()), lsm980, m2)[0][0]
    p = s.lasers[0].points[0]
    assert (p.set_point, p.set_point_origin) == (2.0, "method")
    assert not any("set point not recorded" in w for w in s.warnings)


@pytest.mark.req("MDA-03")
def test_unexpected_sensor_serial_warned(opm_session, lsm980) -> None:
    s = build_sessions(read_dir(opm_session(sensor_serial="111")), lsm980)[0][0]
    assert any("expects 1925510" in w for w in s.warnings)


def test_repeated_capture_of_one_laser_is_pooled(opm_session, lsm980) -> None:
    s = build_sessions(read_dir(opm_session(lasers=((488, 8e-4), (488, 8.2e-4)))), lsm980)[0][0]
    lr = {lr.laser.id: lr for lr in s.lasers}["488"]
    assert lr.points[0].stats is not None and lr.points[0].stats.n == 198
    assert any("readings pooled" in w for w in s.warnings)


@pytest.mark.req("MDA-02")
def test_unknown_laser_in_file_is_warned(opm_session, lsm980) -> None:
    s = build_sessions(read_dir(opm_session(lasers=((600, 1e-3), (405, 3e-3)))), lsm980)[0][0]
    assert any("600 nm" in w for w in s.warnings)


@pytest.mark.req("MET-03", "MET-09")
def test_long_layout_gives_linearity_and_zero(config_dir) -> None:
    cap = read_file(
        EXAMPLES / "input" / "example_session.csv",
        load_mapping(EXAMPLES / "mappings" / "example_vendor_v1.yaml"),
    )
    profile = load_profiles(config_dir)["lsm980"]
    profile = replace(
        profile,
        lasers=(*profile.lasers, Laser("640x", 640.5)),
        power_meter=replace(profile.power_meter, sensor_serial=None),
    )
    s = build_session([cap], profile)
    lr = {lr.laser.id: lr for lr in s.lasers}["488"]
    assert lr.zero_mw == pytest.approx(0.0003)
    assert [p.set_point for p in lr.points] == [0, 1, 10, 50, 100]
    assert lr.points[0].is_zero
    st = lr.points[-1].stats
    assert st is not None and st.n == 5
    assert st.duration_s == pytest.approx(20.0)  # from time stamps 09:17:40 … 09:18:00
    assert st.drift_pct_per_min is not None
    assert lr.linearity is not None and lr.linearity.r_squared > 0.999
    assert lr.points[1].set_point_origin == "file"


def test_capture_without_time_is_refused(opm_session, lsm980) -> None:
    caps = read_dir(opm_session(lasers=((405, 3e-3),)))
    sessions, problems = build_sessions([replace(caps[0], measured_at=None)], lsm980)
    assert sessions == [] and "no measurement time" in problems[0]
