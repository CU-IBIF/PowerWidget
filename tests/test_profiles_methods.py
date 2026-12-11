"""Instrument profiles and measurement methods (MDA-01, MDA-02, MDA-08, MDA-09)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
import yaml

from powerwidget.errors import ConfigError
from powerwidget.io import read_file
from powerwidget.mappings import load_mappings
from powerwidget.methods import load_method, load_methods
from powerwidget.profiles import load_profile, load_profiles
from powerwidget.synthetic import write_opm_csv

OPM = load_mappings(None)["thorlabs_pm400_opm"]


@pytest.fixture
def lsm980(config_dir):
    return load_profiles(config_dir)["lsm980"]


@pytest.fixture
def method(config_dir):
    return load_methods(config_dir)["lsm980-open-aperture"]


@pytest.mark.req("MDA-01", "MDA-06")
def test_lsm980_profile(lsm980) -> None:
    assert lsm980.name == "Zeiss LSM 980"
    assert lsm980.psfwidget_profile == "lsm980"
    assert [laser.id for laser in lsm980.lasers] == ["405", "445", "488", "514", "561", "639"]
    assert lsm980.power_meter.sensor_serial == "1925510"
    assert lsm980.power_meter.sensor_model == "S170C"


@pytest.mark.req("MDA-02")
@pytest.mark.parametrize(
    ("label", "laser"),
    [
        ("405", "405"),
        ("405 nm", "405"),
        ("L488", "488"),
        ("640", "639"),
        ("638", "639"),
        ("514.0", "514"),
        ("447", "445"),
    ],
)
def test_laser_matching(lsm980, label: str, laser: str) -> None:
    assert lsm980.match_laser(label).id == laser


@pytest.mark.req("MDA-02")
@pytest.mark.parametrize("label", ["600", "Argon", "470"])
def test_unmatched_laser(lsm980, label: str) -> None:
    with pytest.raises(KeyError):
        lsm980.match_laser(label)


@pytest.mark.req("MDA-02")
def test_equidistant_laser_is_ambiguous(tmp_path: Path) -> None:
    p = tmp_path / "p.yaml"
    p.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "id": "x",
                "wavelength_tolerance_nm": 10,
                "lasers": [{"id": "a", "wavelength_nm": 500}, {"id": "b", "wavelength_nm": 510}],
            }
        )
    )
    with pytest.raises(KeyError, match="equally near"):
        load_profile(p).match_laser("505")


@pytest.mark.req("AUT-04")
@pytest.mark.parametrize(
    ("data", "message"),
    [
        (
            {
                "version": 1,
                "id": "x",
                "lasers": [],
            },
            "give a list",
        ),
        ({"version": 1, "id": "x", "lasers": [{"id": "a"}]}, "missing required"),
        (
            {"version": 1, "id": "x", "lasers": [{"id": "a", "wavelength_nm": "blue"}]},
            "expected a number",
        ),
        (
            {"version": 1, "id": "x", "colour": 1, "lasers": [{"id": "a", "wavelength_nm": 1}]},
            "unknown key",
        ),
        (
            {
                "version": 1,
                "id": "x",
                "timezone": "Mars/Olympus",
                "lasers": [{"id": "a", "wavelength_nm": 1}],
            },
            "unknown time zone",
        ),
        (
            {
                "version": 1,
                "id": "x",
                "lasers": [{"id": "a", "wavelength_nm": 1}, {"id": "a", "wavelength_nm": 2}],
            },
            "duplicate",
        ),
    ],
)
def test_invalid_profiles(tmp_path: Path, data: dict, message: str) -> None:
    p = tmp_path / "p.yaml"
    p.write_text(yaml.safe_dump(data))
    with pytest.raises(ConfigError, match=message):
        load_profile(p)


@pytest.mark.req("MDA-08")
def test_method_loads_with_hash_and_revision(method) -> None:
    assert method.instrument == "lsm980"
    assert method.revision >= 1 and len(method.sha256) == 64
    assert method.status == "draft"
    assert [s.laser for s in method.lasers] == ["405", "445", "488", "514", "639"]
    assert method.meter.range_mode == "manual" and method.meter.unit == "W"
    assert method.sensor_serial == "1925510"
    assert method.label.startswith(f"lsm980-open-aperture rev {method.revision} (")


@pytest.mark.req("MDA-09")
def test_gold_files_conform_to_method(method, gold_dir) -> None:
    for f in sorted(gold_dir.glob("*.csv")):
        cap = read_file(f, OPM)
        laser = {"639": "639"}.get(cap.lasers[0], cap.lasers[0])
        assert method.check_capture(cap, laser) == []


@pytest.mark.req("MDA-09")
@pytest.mark.parametrize(
    ("kw", "message"),
    [
        ({"sensor_serial": "999"}, "sensor serial"),
        ({"range_mode": "auto"}, "range mode"),
        ({"attenuation_db": 10}, "attenuation"),
        ({"interval_ms": 50}, "sample interval"),
        ({"n": 20}, "20 samples"),
        ({"wavelength_nm": 491}, "meter wavelength 491 nm"),
    ],
)
def test_deviations_from_method_are_reported(
    method, tmp_path: Path, kw: dict, message: str
) -> None:
    args = {"wavelength_nm": 488, "start": datetime(2026, 12, 7, 16, 0), "power_w": 8e-4} | kw
    cap = read_file(write_opm_csv(tmp_path / "a.csv", **args), OPM)
    problems = method.check_capture(cap, "488")
    assert any(message in p for p in problems), problems


@pytest.mark.req("MDA-09")
def test_laser_not_in_method(method, tmp_path: Path) -> None:
    cap = read_file(
        write_opm_csv(
            tmp_path / "a.csv", wavelength_nm=561, start=datetime(2026, 12, 7), power_w=1e-3
        ),
        OPM,
    )
    assert any("not part of method" in p for p in method.check_capture(cap, "561"))


@pytest.mark.req("AUT-04")
@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"revision": 0}, "revision"),
        ({"status": "final"}, "status"),
        ({"version": 2}, "schema version"),
        ({"effective_from": "next week"}, "YYYY-MM-DD"),
        ({"capture": {"min_samples": 0}}, "min_samples"),
        ({"lasers": [{"laser": "405", "set_point_pct": 150}]}, "0–100"),
        ({"power_meter": {"settings": {"gain": 1}}}, "unknown key"),
        ({"steps": "do it"}, "list of text"),
    ],
)
def test_invalid_methods(config_dir, tmp_path: Path, change: dict, message: str) -> None:
    data = yaml.safe_load(
        (config_dir / "methods" / "lsm980-open-aperture.yaml").read_text(encoding="utf-8")
    )
    data.update(change)
    p = tmp_path / "m.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ConfigError, match=message):
        load_method(p)


@pytest.mark.req("QA-03")
def test_any_edit_changes_the_method_hash(config_dir, tmp_path: Path) -> None:
    src = (config_dir / "methods" / "lsm980-open-aperture.yaml").read_text(encoding="utf-8")
    a = tmp_path / "a.yaml"
    b = tmp_path / "b.yaml"
    a.write_text(src, encoding="utf-8")
    b.write_text(src.replace("duration_s: 10", "duration_s: 11"), encoding="utf-8")
    assert load_method(a).sha256 != load_method(b).sha256
