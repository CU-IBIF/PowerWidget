"""Validation and refusal of bad files (IMP-08, NFR-05)."""

from __future__ import annotations

import contextlib
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from powerwidget.errors import FileRejected
from powerwidget.io import detect_mapping, read_file
from powerwidget.mappings import load_mappings
from powerwidget.synthetic import opm_text, write_opm_csv

OPM = load_mappings(None)["thorlabs_pm400_opm"]
START = datetime(2026, 12, 7, 16, 4, 3)


def write(tmp_path: Path, text: str, name: str = "f.csv", encoding: str = "cp1252") -> Path:
    p = tmp_path / name
    p.write_bytes(text.encode(encoding))
    return p


def good(**kw) -> str:
    return opm_text(wavelength_nm=488, start=START, power_w=8.2e-4, n=10, **kw)


@pytest.mark.req("IMP-04")
def test_utf8_file_with_degree_sign_is_read(tmp_path: Path) -> None:
    cap = read_file(write(tmp_path, good(), encoding="utf-8"), OPM)
    assert cap.encoding == "utf-8-sig"
    assert cap.metadata["temperature_unit"] == "°F"


@pytest.mark.req("IMP-04")
def test_crlf_line_endings(tmp_path: Path) -> None:
    cap = read_file(write(tmp_path, good().replace("\n", "\r\n")), OPM)
    assert len(cap.readings) == 10


@pytest.mark.req("IMP-08", "NFR-05")
@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda t: t.replace("; 8.2", "; x8.2", 1), "'x8.20000000e-04' is not a number"),
        (lambda t: t.replace("; 8.20000000e-04;   NAN", "", 1), "truncated|missing"),
        (lambda t: "\n".join(t.splitlines()[:2]) + "\n", "no readings"),
        (lambda t: t.replace(";W;None", ";mW;None", 1), "differs from column unit"),
        (lambda t: t.replace("Dec 07 2026", "Dez 07 2026", 1), "matches none of the formats"),
        (lambda t: t.replace("488 nm", "488 THz", 1), "does not match the layout"),
        (lambda t: t.replace("[W]", "[dBm]", 1), "does not match the layout"),
        (lambda t: t.replace("; 8.20000000e-04;", "; nan;", 1), "not a finite number"),
    ],
)
def test_refusals_name_the_problem(tmp_path: Path, mutate, message: str) -> None:
    with pytest.raises(FileRejected, match=message) as exc:
        read_file(write(tmp_path, mutate(good())), OPM)
    assert "f.csv" in str(exc.value)


@pytest.mark.req("IMP-08")
def test_refusal_names_line_and_field(tmp_path: Path) -> None:
    text = good().replace("; 8.2", "; oops", 1)
    with pytest.raises(FileRejected) as exc:
        read_file(write(tmp_path, text), OPM)
    assert exc.value.line == 3 and exc.value.field == "power"


@pytest.mark.req("NFR-05")
def test_empty_file(tmp_path: Path) -> None:
    with pytest.raises(FileRejected, match="empty"):
        read_file(write(tmp_path, "  \n"), OPM)


@pytest.mark.req("NFR-05")
def test_random_bytes_are_refused_not_crashed(tmp_path: Path) -> None:
    rng = np.random.default_rng(1)
    for i in range(200):
        data = rng.integers(0, 256, size=int(rng.integers(1, 400)), dtype=np.uint8).tobytes()
        p = tmp_path / f"r{i}.csv"
        p.write_bytes(data)
        with pytest.raises(FileRejected):
            read_file(p, OPM)


@pytest.mark.req("NFR-05")
def test_mangled_real_layout_never_crashes(tmp_path: Path) -> None:
    """Deleting or doubling characters in a valid file gives a refusal or a valid read, never another error."""
    base = good()
    rng = np.random.default_rng(7)
    for i in range(300):
        chars = list(base)
        for _ in range(int(rng.integers(1, 6))):
            j = int(rng.integers(0, len(chars)))
            if rng.random() < 0.5:
                del chars[j]
            else:
                chars.insert(j, chars[j])
        p = write(tmp_path, "".join(chars), name=f"m{i}.csv", encoding="utf-8")
        with contextlib.suppress(FileRejected):
            read_file(p, OPM)


@pytest.mark.req("IMP-03")
def test_unknown_layout_is_refused_by_detection(tmp_path: Path) -> None:
    with pytest.raises(FileRejected, match="no mapping recognises"):
        detect_mapping(write(tmp_path, "a,b,c\n1,2,3\n"), load_mappings(None))


@pytest.mark.req("IMP-06")
def test_time_zone_makes_times_aware(tmp_path: Path) -> None:
    p = write_opm_csv(tmp_path / "a.csv", wavelength_nm=405, start=START, power_w=1e-3, n=3)
    cap = read_file(p, OPM, timezone="America/Denver")
    assert cap.measured_at is not None and cap.measured_at.utcoffset() is not None
    assert cap.readings[0].timestamp is not None and cap.readings[0].timestamp.tzinfo is not None
    assert cap.warnings == ()
    naive = read_file(p, OPM)
    assert naive.warnings and "no time zone" in naive.warnings[0]
