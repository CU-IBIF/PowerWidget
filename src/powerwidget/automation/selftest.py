"""Installation and operational qualification: ``powerwidget selftest`` (QA-05).

The self-test builds a throw-away workspace with its own configuration,
writes synthetic power-meter files with known answers, and runs every stage
of the tool on them: reading, statistics, ingest and the append-only
database, baselines and Westgard rules, spec limits, reproducibility, the
session report, and a verified backup. Each check reports on its own; none
stops the others. The record (JSON, HTML, and PDF) lists the environment
(IQ) and every check (OQ) with space for sign-off. The design follows
PSFWidget's ``automation/glp.py`` (commit 44e3689).
"""

from __future__ import annotations

import json
import platform
import socket
import statistics
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

from powerwidget import __version__

KEY_PACKAGES = (
    "numpy",
    "PyYAML",
    "matplotlib",
    "reportlab",
    "openpyxl",
    "pandas",
    "streamlit",
    "altair",
)
SELFTEST_PROFILE = """\
version: 1
id: selftest
name: PowerWidget self-test instrument
timezone: UTC
mapping: thorlabs_pm400_opm
session_gap_minutes: 60
power_meter: {console: Thorlabs PM400, sensor_model: S170C, sensor_serial: "SELFTEST"}
lasers:
  - {id: "405", wavelength_nm: 405, spec_min_mw: 4.0}
  - {id: "488", wavelength_nm: 488, spec_min_mw: 0.5}
  - {id: "639", wavelength_nm: 639, spec_min_mw: 1.0}
tracking:
  baseline_sessions: 5
  provisional: false
"""
SELFTEST_SETTINGS = """\
version: 1
database: data/selftest.sqlite
archive: true
output_root: output
backup_dir: backups
"""
POWERS_W = {405: 3.27e-3, 488: 0.821e-3, 639: 1.333e-3}


@dataclass(frozen=True)
class Check:
    """One self-test check and its outcome."""

    name: str
    requirement: str
    passed: bool
    detail: str
    seconds: float


def environment() -> dict[str, Any]:
    """The installation details recorded by the self-test (IQ)."""
    import getpass

    versions: dict[str, str | None] = {}
    for name in KEY_PACKAGES:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    try:
        user = getpass.getuser()
    except (KeyError, OSError):
        user = "unknown"
    return {
        "powerwidget": __version__,
        "python": sys.version.split()[0],
        "implementation": platform.python_implementation(),
        "os": platform.platform(),
        "machine": platform.machine(),
        "host": socket.gethostname(),
        "user": user,
        "executable": sys.executable,
        "frozen": bool(getattr(sys, "frozen", False)),
        "packages": versions,
    }


class _Workspace:
    """A temporary configuration, synthetic files, and database."""

    def __init__(self, folder: Path) -> None:
        from powerwidget.settings import load_config
        from powerwidget.synthetic import write_history

        self.folder = folder
        config = folder / "config"
        (config / "instruments").mkdir(parents=True)
        (config / "settings.yaml").write_text(SELFTEST_SETTINGS, encoding="utf-8")
        (config / "instruments" / "selftest.yaml").write_text(SELFTEST_PROFILE, encoding="utf-8")
        self.cfg = load_config(config)
        # 8 weekly sessions; 488 nm drops by 10 % from session 7 (index 6).
        self.files = folder / "files"
        write_history(
            self.files,
            sessions=8,
            powers_w=POWERS_W,
            session_sd_pct=0.5,
            step={488: (6, -10.0)},
            seed=7,
            sensor_serial="SELFTEST",
        )


def _check_reader(ws: _Workspace) -> str:
    from powerwidget.io import read_file
    from powerwidget.synthetic import write_opm_csv

    truth_w = [1.0e-3 + i * 1.234567e-7 for i in range(99)]
    path = write_opm_csv(
        ws.folder / "reader.csv",
        wavelength_nm=488,
        start=datetime(2026, 1, 1, 9, 0),
        power_w=truth_w,
        sensor_serial="SELFTEST",
    )
    cap = read_file(path, ws.cfg.mappings["thorlabs_pm400_opm"], timezone="UTC")
    written = [float(f"{v:.8e}") * 1000 for v in truth_w]  # the file keeps 9 digits
    worst = max(abs(r.power_mw / w - 1) for r, w in zip(cap.readings, written, strict=True))
    assert len(cap.readings) == 99, f"{len(cap.readings)} readings"
    assert worst <= 1e-12, f"largest relative difference {worst:.2e}"
    return f"99 readings in W converted to mW; largest relative difference {worst:.1e}"


def _check_statistics(ws: _Workspace) -> str:
    from powerwidget.io import read_file
    from powerwidget.metrics.power import power_stats
    from powerwidget.synthetic import write_opm_csv

    path = write_opm_csv(
        ws.folder / "stats.csv",
        wavelength_nm=488,
        start=datetime(2026, 1, 1, 9, 0),
        power_w=0.8e-3,
        noise_w=2e-6,
        seed=3,
        sensor_serial="SELFTEST",
    )
    cap = read_file(path, ws.cfg.mappings["thorlabs_pm400_opm"], timezone="UTC")
    st = power_stats(cap.readings)
    assert st is not None and st.sd_mw is not None and st.cv_pct is not None
    p = [r.power_mw for r in cap.readings]
    t = [r.elapsed_s or 0.0 for r in cap.readings]
    mean, sd = statistics.fmean(p), statistics.stdev(p)  # independent reference
    tm = statistics.fmean(t)
    slope = sum((a - tm) * (b - mean) for a, b in zip(t, p, strict=True)) / sum(
        (a - tm) ** 2 for a in t
    )
    pairs = {
        "mean": (st.mean_mw, mean),
        "SD": (st.sd_mw, sd),
        "CV": (st.cv_pct, 100 * sd / mean),
        "drift": (st.drift_pct_per_min, 100 * slope * 60 / mean),
    }
    worst = 0.0
    for name, (got, ref) in pairs.items():
        assert got is not None, f"{name} missing"
        rel = abs(got / ref - 1)
        worst = max(worst, rel)
        assert rel <= 1e-9, f"{name}: {got!r} vs reference {ref!r}"
    return f"mean, SD, CV, and drift agree with a reference calculation (≤ {worst:.1e})"


def _ingest(ws: _Workspace, name: str) -> Any:
    from powerwidget.ingest import ingest
    from powerwidget.tracking.store import Database

    db = Database(ws.folder / f"{name}.sqlite", "selftest", host="selftest")
    summary = ingest(db, ws.cfg, [ws.files], instrument="selftest")
    return db, summary


def _check_database(ws: _Workspace) -> str:
    import sqlite3

    from powerwidget.ingest import ingest

    db, summary = _ingest(ws, "database")
    with db:
        assert summary.count("loaded") == 24, summary.lines()[0]
        assert len(db.sessions("selftest")) == 8
        again = ingest(db, ws.cfg, [ws.files], instrument="selftest")
        assert again.count("duplicate") == 24, again.lines()[0]
        refused = []
        for sql in ("UPDATE readings SET power_mw = 0", "DELETE FROM metrics"):
            try:
                db.conn.execute(sql)
            except sqlite3.DatabaseError as exc:
                refused.append(str(exc))
            else:
                raise AssertionError(f"{sql!r} was not refused")
        audit = len(db.audit_log())
        assert audit > 0
    return (
        f"24 files in 8 sessions; re-ingest found 24 duplicates; UPDATE and DELETE refused "
        f"({refused[0]}); {audit} audit entries"
    )


def _check_rules(ws: _Workspace) -> str:
    from powerwidget.report.document import Status
    from powerwidget.status import session_status
    from powerwidget.tracking.control import all_series

    db, _ = _ingest(ws, "rules")
    with db:
        profile = ws.cfg.profile("selftest")
        series = all_series(db, profile)
        last = db.sessions("selftest")[-1]
        st = {s.laser: s for s in session_status(db, profile, last, series)}
        power = next(s for s in series if s.key.laser == "488" and s.key.metric == "power_mw")
        assert power.current_segment.state == "established", power.current_segment.status
        assert "1_3s" in (power.latest.rules if power.latest else ()), power.latest
        assert st["488"].status is Status.FAIL, st["488"]
        assert st["639"].status is Status.PASS, st["639"]
        assert st["405"].status is Status.FAIL and "spec" in st["405"].reasons[0], st["405"]
    return (
        "baseline of 5 sessions established; 10 % drop at 488 nm flagged "
        f"{', '.join(power.latest.rules if power.latest else ())} → FAIL; "
        "405 nm below its spec minimum → FAIL; 639 nm → PASS"
    )


def _check_reproducibility(ws: _Workspace) -> str:
    a, _ = _ingest(ws, "first")
    b, _ = _ingest(ws, "second")
    with a, b:
        rows = []
        for db in (a, b):
            rows.append(
                [
                    (m.laser, m.set_point, m.metric, m.value)
                    for s in db.sessions("selftest")
                    for m in db.metrics(s.id)
                ]
            )
    assert rows[0] == rows[1], "metrics differ between two ingests of the same files"
    return f"two ingests into empty databases give identical metrics ({len(rows[0])} values)"


def _check_report(ws: _Workspace) -> str:
    from powerwidget.api import issue_session_report
    from powerwidget.tracking.store import Database

    with Database(ws.cfg.settings.database, "selftest", host="selftest") as db:
        from powerwidget.ingest import ingest

        ingest(db, ws.cfg, [ws.files], instrument="selftest")
        pub, status = issue_session_report(db, ws.cfg, 8)
    sizes = {k: p.stat().st_size for k, p in pub.files.items()}
    assert pub.files["pdf"].read_bytes().startswith(b"%PDF")
    assert sizes["html"] > 10_000 and sizes["pdf"] > 10_000, sizes
    return (
        "HTML and PDF written ("
        + ", ".join(f"{k} {v // 1024} KB" for k, v in sizes.items())
        + (f"), status {status.value if status else '-'}")
    )


def _check_backup(ws: _Workspace) -> str:
    from powerwidget.automation.backup import backup_database, restore_check

    db_path = ws.cfg.settings.database
    if not db_path.exists():
        _check_report(ws)
    b = backup_database(db_path, ws.cfg.settings.backup_dir, 2, datetime.now(UTC))
    check = restore_check(b.path, against=db_path)
    assert check.passed, check.differences
    return f"backup verified (SHA-256 {b.sha256[:12]}…); restored copy matches the database"


CHECKS: tuple[tuple[str, str, Callable[[_Workspace], str]], ...] = (
    ("reader keeps the source values", "IMP-05, NFR-01", _check_reader),
    ("power statistics match a reference calculation", "MET-01, NFR-01", _check_statistics),
    ("ingest, duplicates, and append-only database", "IMP-09, NFR-06, QA-01", _check_database),
    ("baseline, Westgard rules, and spec limits", "TRK-04, TRK-06, REP-07", _check_rules),
    ("reproducible results", "NFR-02", _check_reproducibility),
    ("session report in HTML and PDF", "REP-01, REP-03", _check_report),
    ("verified backup and restore", "AUT-06", _check_backup),
)


def selftest(out: Path | None = None) -> tuple[bool, dict[str, Any], dict[str, Path]]:
    """Run the self-test; return whether it passed, the record, and the files written."""
    started = datetime.now(UTC).replace(microsecond=0)
    checks: list[Check] = []
    with tempfile.TemporaryDirectory(prefix="powerwidget-selftest-") as temp:
        try:
            ws = _Workspace(Path(temp))
        except Exception as exc:
            checks.append(Check("workspace", "QA-05", False, f"{type(exc).__name__}: {exc}", 0.0))
        else:
            for name, requirement, run in CHECKS:
                began = time.perf_counter()
                try:
                    detail, passed = run(ws), True
                except Exception as exc:  # every check reports; none stops the others
                    detail, passed = f"{type(exc).__name__}: {exc}", False
                checks.append(
                    Check(name, requirement, passed, detail, round(time.perf_counter() - began, 2))
                )
    record: dict[str, Any] = {
        "record": "PowerWidget installation and operational qualification (IQ/OQ)",
        "started_utc": started.isoformat(),
        "environment": environment(),
        "checks": [asdict(c) for c in checks],
        "result": "PASS" if checks and all(c.passed for c in checks) else "FAIL",
        "sign_off": {"performed_by": "", "reviewed_by": "", "date": "", "comments": ""},
    }
    files: dict[str, Path] = {}
    if out is not None:
        files = write_record(record, out)
    return record["result"] == "PASS", record, files


def write_record(record: dict[str, Any], folder: Path) -> dict[str, Path]:
    """Write the IQ/OQ record as JSON, HTML, and PDF for sign-off."""
    from powerwidget.report import document as doc
    from powerwidget.report.paths import unique
    from powerwidget.report.render_html import render_html
    from powerwidget.report.render_pdf import render_pdf

    folder.mkdir(parents=True, exist_ok=True)
    started = datetime.fromisoformat(record["started_utc"])
    stem = f"selftest_{record['environment']['host']}_{started:%Y%m%dT%H%M%SZ}"
    base = unique(folder / f"{stem}.json").with_suffix("")
    env = record["environment"]
    passed = record["result"] == "PASS"
    report = doc.Report(
        title="PowerWidget installation and operational qualification",
        subtitle=f"Self-test on {env['host']}, {started:%Y-%m-%d %H:%M UTC}",
        status=doc.Status.PASS if passed else doc.Status.FAIL,
        generated_utc=started,
        blocks=(
            doc.StatusLine(
                doc.Status.PASS if passed else doc.Status.FAIL,
                "All checks passed" if passed else "One or more checks failed",
            ),
            doc.Heading("Installation (IQ)"),
            doc.KeyValues(
                tuple((k, str(v)) for k, v in env.items() if k != "packages")
                + tuple((f"package {k}", v or "not installed") for k, v in env["packages"].items())
            ),
            doc.Heading("Operation (OQ)"),
            doc.Table(
                ("Check", "Requirements", "Result", "Detail", "s"),
                tuple(
                    (
                        c["name"],
                        c["requirement"],
                        doc.Status.PASS.value if c["passed"] else doc.Status.FAIL.value,
                        c["detail"],
                        f"{c['seconds']:.1f}",
                    )
                    for c in record["checks"]
                ),
                numeric=frozenset({4}),
                status_column=2,
            ),
            doc.Heading("Sign-off"),
            doc.Table(
                ("Role", "Name", "Signature", "Date"),
                (
                    ("Performed by", "", "", ""),
                    ("Reviewed by", "", "", ""),
                ),
            ),
        ),
    )
    json_path = base.with_suffix(".json")
    json_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    html_path = base.with_suffix(".html")
    html_path.write_text(render_html(report), encoding="utf-8")
    pdf_path = base.with_suffix(".pdf")
    render_pdf(report, pdf_path)
    return {"json": json_path, "html": html_path, "pdf": pdf_path}
