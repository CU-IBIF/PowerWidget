"""Golden-file tests on the real LSM 980 / PM400 exports (GOLD-CSV, VV_PLAN §2.2)."""

from __future__ import annotations

import json
import statistics
from datetime import datetime

import pytest

from conftest import GOLD
from powerwidget.io import detect_mapping, read_file
from powerwidget.mappings import load_mappings
from powerwidget.profiles import load_profiles
from powerwidget.sessions import build_sessions

MANIFEST = json.loads((GOLD / "MANIFEST.json").read_text(encoding="utf-8"))
FILES = sorted(MANIFEST["files"])


def independent_powers_w(name: str) -> list[float]:
    """Parse the file without PowerWidget: line 3 on, second field, in W."""
    lines = (GOLD / name).read_bytes().decode("cp1252").splitlines()
    return [float(line.split(";")[1]) for line in lines[2:] if line.strip()]


@pytest.mark.req("IMP-02", "IMP-03", "IMP-07", "MDA-03")
@pytest.mark.parametrize("name", FILES)
def test_reads_each_file(name: str) -> None:
    expected = MANIFEST["files"][name]
    path = GOLD / name
    mapping = detect_mapping(path, load_mappings(None))
    assert mapping.id == "thorlabs_pm400_opm"
    cap = read_file(path, mapping)
    assert cap.source.sha256 == expected["sha256"]
    assert cap.encoding == "cp1252"
    assert cap.measured_at == datetime.fromisoformat(expected["measured_at"])
    assert len(cap.readings) == expected["n"]
    md = cap.metadata
    assert md["sensor_model"] == "S170C"
    assert md["sensor_serial"] == "1925510"
    assert md["meter_wavelength"] == expected["meter_wavelength_nm"]
    assert md["range_mode"] == "manual"
    assert md["attenuation"] == 0.0
    assert md["unit"] == "W"
    assert md["sample_interval"] == 100.0
    assert md["temperature_unit"] == "°F"
    assert cap.attributes == {"header_line[8]": "None"}  # unmapped value kept (IMP-10)
    assert cap.lasers == (f"{expected['meter_wavelength_nm']}",)


@pytest.mark.req("IMP-05", "NFR-01")
@pytest.mark.parametrize("name", FILES)
def test_values_equal_source_in_mw(name: str) -> None:
    cap = read_file(GOLD / name, load_mappings(None)["thorlabs_pm400_opm"])
    source = independent_powers_w(name)
    assert [r.original_value for r in cap.readings] == source
    for r, w in zip(cap.readings, source, strict=True):
        assert r.original_unit == "W"
        assert r.power_mw == pytest.approx(w * 1000, rel=1e-12)
    assert cap.readings[0].elapsed_s == pytest.approx(
        int((GOLD / name).read_bytes().splitlines()[2].split(b";")[0]) / 1000
    )


@pytest.mark.req("MET-01", "MET-04", "NFR-01", "NFR-02")
def test_session_metrics_match_independent_calculation(config_dir) -> None:
    profile = load_profiles(config_dir)["lsm980"]
    mapping = load_mappings(None)["thorlabs_pm400_opm"]
    caps = [read_file(GOLD / n, mapping) for n in FILES]
    sessions, problems = build_sessions(caps, profile)
    assert problems == []
    assert len(sessions) == 1
    s = sessions[0]
    by_laser = {lr.laser.id: lr for lr in s.lasers}
    for name in FILES:
        wl = MANIFEST["files"][name]["meter_wavelength_nm"]
        laser = {639: "639"}.get(wl, str(wl))
        mw = [w * 1000 for w in independent_powers_w(name)]
        st = by_laser[laser].points[0].stats
        assert st is not None
        assert st.n == len(mw)
        assert st.mean_mw == pytest.approx(statistics.fmean(mw), rel=1e-9)
        assert st.sd_mw == pytest.approx(statistics.stdev(mw), rel=1e-9)
        assert st.cv_pct == pytest.approx(
            100 * statistics.stdev(mw) / statistics.fmean(mw), rel=1e-9
        )
        assert st.min_mw == min(mw) and st.max_mw == max(mw)
    # Reproducibility (NFR-02): the same files give identical results.
    again, _ = build_sessions([read_file(GOLD / n, mapping) for n in FILES], profile)
    assert again[0].lasers == s.lasers


@pytest.mark.req("MET-07")
def test_561_reported_not_measured(config_dir) -> None:
    profile = load_profiles(config_dir)["lsm980"]
    mapping = load_mappings(None)["thorlabs_pm400_opm"]
    s = build_sessions([read_file(GOLD / n, mapping) for n in FILES], profile)[0][0]
    lr = {lr.laser.id: lr for lr in s.lasers}["561"]
    assert not lr.measured and lr.points == ()
    assert "laser 561: not measured in this session (MET-07)" in s.warnings
