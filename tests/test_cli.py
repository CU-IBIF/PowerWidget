"""Command-line interface (UI-02)."""

from __future__ import annotations

import csv
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from powerwidget.automation.cli import main


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = main(list(argv), out=out, err=err)
    return code, out.getvalue(), err.getvalue()


@pytest.mark.req("UI-02")
def test_check_config(config_dir) -> None:
    code, out, _ = run("check-config", "--config", str(config_dir))
    assert code == 0
    assert "thorlabs_pm400_opm v1" in out and "lsm980" in out and "lsm980-open-aperture rev" in out


@pytest.mark.req("UI-02")
def test_check_config_finds_bad_references(tmp_config: Path) -> None:
    m = tmp_config / "methods" / "lsm980-open-aperture.yaml"
    m.write_text(
        m.read_text(encoding="utf-8").replace('laser: "445"', 'laser: "446"'), encoding="utf-8"
    )
    code, out, _ = run("check-config", "--config", str(tmp_config))
    assert code == 1 and "laser '446' is not in profile lsm980" in out


@pytest.mark.req("UI-02", "MET-01", "QA-04")
def test_summarize_gold(config_dir, gold_dir, tmp_path: Path) -> None:
    csv_path, json_path = tmp_path / "new" / "s.csv", tmp_path / "new2" / "s.json"
    code, out, err = run(
        "summarize",
        str(gold_dir),
        "--instrument",
        "lsm980",
        "--method",
        "lsm980-open-aperture",
        "--config",
        str(config_dir),
        "--csv",
        str(csv_path),
        "--json",
        str(json_path),
    )
    assert code == 0, err
    assert "5 file(s): 5 read, 0 refused; 1 session(s)" in out
    assert "561    not measured (not in method)" in out
    assert "3.2722" in out  # 405 nm mean, mW
    rows = list(csv.DictReader(csv_path.open(encoding="utf-8")))
    assert [r["laser"] for r in rows] == ["405", "445", "488", "514", "561", "639"]
    r405 = rows[0]
    assert r405["status"] == "measured" and r405["n"] == "99"
    assert (
        r405["file_sha256"] == "210685c1ee6d135ebbb1d106a4480fb232d14fd79ffe71123dfb335d143e10a1"
    )
    assert r405["method_id"] == "lsm980-open-aperture" and len(r405["method_sha256"]) == 64
    assert r405["sensor_serial"] == "1925510"
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data[0]["instrument"] == "lsm980" and len(data[0]["files"]) == 5


@pytest.mark.req("IMP-08", "UI-02")
def test_summarize_reports_refused_files(config_dir, opm_session) -> None:
    d = opm_session(lasers=((405, 3e-3),))
    (d / "broken.csv").write_bytes(b"S170C;1925510;Photodiode\n")
    code, out, err = run(
        "summarize", str(d), "--instrument", "lsm980", "--config", str(config_dir)
    )
    assert code == 1
    assert "REFUSED" in err and "broken.csv" in err
    assert "2 file(s): 1 read, 1 refused" in out


def test_summarize_usage_errors(config_dir, gold_dir, tmp_path: Path) -> None:
    assert (
        run("summarize", str(gold_dir), "--instrument", "nope", "--config", str(config_dir))[0]
        == 2
    )
    assert (
        run(
            "summarize",
            str(gold_dir),
            "--instrument",
            "lsm980",
            "--method",
            "nope",
            "--config",
            str(config_dir),
        )[0]
        == 2
    )
    assert (
        run(
            "summarize",
            str(tmp_path / "missing"),
            "--instrument",
            "lsm980",
            "--config",
            str(config_dir),
        )[0]
        == 2
    )
    (tmp_path / "empty").mkdir()
    assert (
        run(
            "summarize",
            str(tmp_path / "empty"),
            "--instrument",
            "lsm980",
            "--config",
            str(config_dir),
        )[0]
        == 1
    )


@pytest.mark.req("UI-02", "IMP-10")
def test_inspect(gold_dir, config_dir) -> None:
    code, out, _ = run(
        "inspect",
        str(gold_dir / "cap2026_12_07_16_04_03_0.csv"),
        "--config",
        str(config_dir),
        "--rows",
        "2",
    )
    assert code == 0
    assert "thorlabs_pm400_opm v1" in out and "encoding cp1252" in out
    assert "meter_wavelength       405.0" in out
    assert "header_line[8]         None   (unmapped, kept)" in out
    assert "… 97 more" in out


def test_inspect_refusal(tmp_path: Path) -> None:
    p = tmp_path / "x.csv"
    p.write_text("nothing here\n")
    code, _, err = run("inspect", str(p))
    assert code == 1 and "no mapping recognises" in err


@pytest.mark.req("REP-10", "UI-02")
def test_method_sheet_never_overwrites(config_dir, tmp_path: Path) -> None:
    target = tmp_path / "new" / "sheet.html"
    code, _, _ = run(
        "method", "sheet", "lsm980-open-aperture", "-o", str(target), "--config", str(config_dir)
    )
    assert code == 0 and target.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")
    code, _, err = run(
        "method", "sheet", "lsm980-open-aperture", "-o", str(target), "--config", str(config_dir)
    )
    assert code == 2 and "--force" in err
    assert (
        run(
            "method",
            "sheet",
            "lsm980-open-aperture",
            "-o",
            str(target),
            "--force",
            "--config",
            str(config_dir),
        )[0]
        == 0
    )
    assert run("method", "sheet", "nope", "--config", str(config_dir))[0] == 2


def test_module_entry_point_and_version() -> None:
    r = subprocess.run(
        [sys.executable, "-m", "powerwidget", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0 and r.stdout.startswith("powerwidget ")
