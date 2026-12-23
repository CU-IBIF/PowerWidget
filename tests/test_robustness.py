"""Interrupted runs, changed configurations, time zones, and edge values."""

from __future__ import annotations

import io
import json
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from conftest import set_profile
from powerwidget import ingest as ingest_module
from powerwidget.api import export_base, issue_session_report, latest_table, lookup
from powerwidget.automation.backup import BackupError, backup_database, verify
from powerwidget.automation.cli import main
from powerwidget.automation.config import load_automation
from powerwidget.automation.runner import RunLockedError, _Lock, run_due, state_dir
from powerwidget.exports import export_bundle, export_tables, import_bundle, table_rows
from powerwidget.ingest import ingest
from powerwidget.metrics import Linearity
from powerwidget.report.trend import build_trend_report
from powerwidget.settings import load_config
from powerwidget.synthetic import write_history, write_opm_csv
from powerwidget.tracking import control
from powerwidget.tracking.control import Key, all_series, build_series
from powerwidget.tracking.store import Database

NOW = datetime(2026, 3, 2, 8, 0, tzinfo=UTC)
AUTO = """\
version: 1
watch:
  - folder: incoming
    instrument: lsm980
    settle_seconds: 0
schedule:
  ingest: every 15 minutes
  trend_report: "off"
  backup: daily 02:00
"""


def set_zone(config: Path, name: str) -> None:
    p = config / "instruments" / "lsm980.yaml"
    lines = [
        f"timezone: {name}" if x.startswith("timezone:") else x
        for x in p.read_text(encoding="utf-8").splitlines()
    ]
    assert f"timezone: {name}" in lines
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")


def power_series(db: Database, cfg: Any, laser: str = "488") -> control.Series:
    return next(
        s
        for s in all_series(db, cfg.profile("lsm980"))
        if s.key.laser == laser and s.key.metric == "power_mw"
    )


# ------------------------------------------------------------ interrupted or failed runs
@pytest.mark.req("NFR-05", "IMP-07")
def test_session_stored_but_not_computed_is_computed_by_the_next_ingest(
    cfg, db, opm_session, monkeypatch
) -> None:
    folder = opm_session()
    real = ingest_module.compute_session

    def broken(*args: Any, **kw: Any) -> int:
        raise RuntimeError("power cut")

    monkeypatch.setattr(ingest_module, "compute_session", broken)
    first = ingest(db, cfg, [folder], instrument="lsm980")
    assert first.sessions_created == []
    assert "power cut" in first.errors[0]
    assert any(line.startswith("ERROR") for line in first.lines())
    assert db.sessions("lsm980") == [] and len(db.uncomputed_sessions("lsm980")) == 1
    monkeypatch.setattr(ingest_module, "compute_session", real)
    second = ingest(db, cfg, [folder], instrument="lsm980")
    assert second.count("duplicate") == 5 and not second.errors
    assert len(db.sessions("lsm980")) == 1 and db.uncomputed_sessions("lsm980") == []


@pytest.fixture
def auto_setup(tmp_config: Path):
    (tmp_config / "automation.yaml").write_text(AUTO, encoding="utf-8")
    incoming = tmp_config.parent / "incoming"
    write_history(incoming, sessions=1)
    cfg = load_config(tmp_config)
    return cfg, load_automation(cfg), incoming


@pytest.mark.req("AUT-01", "NFR-05")
def test_file_that_cannot_be_archived_is_tried_again(auto_setup, monkeypatch) -> None:
    cfg, auto, _ = auto_setup
    real = ingest_module.archive_file

    def locked(*args: Any, **kw: Any) -> Path:
        raise PermissionError("in use by another program")

    monkeypatch.setattr(ingest_module, "archive_file", locked)
    (s,) = run_due(cfg, auto, now=NOW, jobs=("ingest",))
    assert len(s.errors) == 5 and not s.ingested
    monkeypatch.setattr(ingest_module, "archive_file", real)
    (s,) = run_due(cfg, auto, now=NOW + timedelta(minutes=15), jobs=("ingest",))
    assert len(s.ingested) == 5 and not s.errors


@pytest.mark.req("AUT-01", "IMP-08")
def test_refused_file_is_tried_again_when_the_configuration_changes(
    auto_setup, tmp_config: Path
) -> None:
    cfg, auto, incoming = auto_setup
    write_opm_csv(
        incoming / "new.csv", wavelength_nm=730, start=datetime(2026, 2, 1), power_w=1e-3
    )
    (s,) = run_due(cfg, auto, now=NOW, jobs=("ingest",))
    assert len(s.ingested) == 5 and len(s.errors) == 1
    # Unchanged configuration: the refused file is not read again.
    (s,) = run_due(cfg, auto, now=NOW + timedelta(minutes=15), jobs=("ingest",))
    assert not s.errors and not s.ingested
    set_profile(tmp_config, "lasers:\n", 'lasers:\n  - { id: "730", wavelength_nm: 730 }\n')
    cfg = load_config(tmp_config)
    (s,) = run_due(cfg, auto, now=NOW + timedelta(minutes=30), jobs=("ingest",))
    assert [Path(f["file"]).name for f in s.ingested] == ["new.csv"] and not s.errors


@pytest.mark.req("AUT-05", "AUT-06")
def test_backup_error_stays_in_the_alert_until_a_backup_succeeds(auto_setup) -> None:
    cfg, auto, _ = auto_setup
    alert = cfg.settings.output_root / "status" / "lsm980_ALERT.txt"
    blocker = cfg.settings.backup_dir
    blocker.write_text("a file where the backup folder should be")
    run_due(cfg, auto, now=NOW, jobs=("ingest", "backup"), force=True)
    assert "backup" in alert.read_text(encoding="utf-8")
    run_due(cfg, auto, now=NOW + timedelta(minutes=15), jobs=("ingest",))
    assert alert.exists() and "backup" in alert.read_text(encoding="utf-8")
    blocker.unlink()
    run_due(cfg, auto, now=NOW + timedelta(minutes=30), jobs=("backup",), force=True)
    assert not alert.exists()


@pytest.mark.req("AUT-02")
def test_lock_taken_at_the_same_moment(auto_setup, monkeypatch) -> None:
    cfg, _, _ = auto_setup
    path = state_dir(cfg) / "run.lock"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"since": NOW.isoformat()}))
    monkeypatch.setattr(Path, "exists", lambda self: False)  # it appeared after the check
    with pytest.raises(RunLockedError), _Lock(path, NOW):
        pass


# ------------------------------------------------------------ backups
@pytest.mark.req("AUT-06")
def test_backup_never_removes_every_copy(cfg, db, tmp_path: Path) -> None:
    for keep in (0, -1):
        with pytest.raises(BackupError, match="at least 1"):
            backup_database(db.path, tmp_path / "b", keep, NOW)


@pytest.mark.req("AUT-06")
def test_backup_folder_with_special_characters(cfg, db, tmp_path: Path) -> None:
    b = backup_database(db.path, tmp_path / "QA #2 100%25", 3, NOW)
    assert verify(b.path) == b.sha256


@pytest.mark.req("AUT-06", "UI-02")
def test_backup_uses_the_database_option(tmp_config: Path, tmp_path: Path) -> None:
    other = tmp_path / "other.sqlite"
    with Database(other, "Test Operator"):
        pass
    out = io.StringIO()
    args = ["backup", "--config", str(tmp_config), "--database", str(other)]
    assert main(args, out, out) == 0, out.getvalue()
    assert "other_" in out.getvalue()


# ------------------------------------------------------------ time zones
@pytest.mark.req("IMP-06", "MDA-07")
def test_time_zone_set_after_the_first_sessions(tmp_config: Path, opm_session) -> None:
    cfg = load_config(tmp_config)
    with Database(cfg.settings.database, "Test Operator") as db:
        ingest(db, cfg, [opm_session()], instrument="lsm980")
        set_zone(tmp_config, "America/Denver")
        cfg = load_config(tmp_config)
        later = opm_session(start=datetime(2026, 12, 14, 9, 0), folder="later")
        summary = ingest(db, cfg, [later], instrument="lsm980")
        assert summary.count("loaded") == 5 and not summary.errors
        assert len(db.sessions("lsm980")) == 2


@pytest.mark.req("UI-07", "REP-02", "REP-04", "REP-05", "TRK-07")
def test_dates_are_those_at_the_instrument(tmp_config: Path, opm_session) -> None:
    """A session at 19:00 in Denver is on the next day in UTC."""
    set_zone(tmp_config, "America/Denver")
    cfg = load_config(tmp_config)
    day = date(2026, 12, 7)
    with Database(cfg.settings.database, "Test Operator") as db:
        ingest(
            db,
            cfg,
            [opm_session(start=datetime(2026, 12, 7, 19, 0))],
            instrument="lsm980",
        )
        assert lookup(db, cfg, "lsm980", "488", at=datetime(2026, 12, 7, 23, 59)) is not None
        assert lookup(db, cfg, "lsm980", "488", at=datetime(2026, 12, 7, 18, 0)) is None
        assert table_rows(db, "lsm980", start=day, end=day)[1]
        assert not table_rows(db, "lsm980", start=day + timedelta(days=1))[1]
        report, _ = build_trend_report(db, cfg, "lsm980", start=day, end=day)
        assert "1 session(s)" in report.subtitle
        pub, _ = issue_session_report(db, cfg, 1, ("html",))
        assert pub.main.name.startswith("2026-12-07_1900")
        # A service entered for the 8th does not start a new baseline on the 7th.
        db.add_event("lsm980", "service", datetime(2026, 12, 8), "service", rebaseline=True)
        assert power_series(db, cfg).points[0].segment == 0


# ------------------------------------------------------------ tracking
@pytest.mark.req("TRK-02", "MDA-01")
def test_laser_removed_from_the_profile_keeps_its_history(history, tmp_config: Path) -> None:
    _, db = history(sessions=3)
    p = tmp_config / "instruments" / "lsm980.yaml"
    lines = p.read_text(encoding="utf-8").splitlines()
    p.write_text("\n".join(x for x in lines if 'id: "445"' not in x) + "\n", encoding="utf-8")
    cfg = load_config(tmp_config)
    assert len(power_series(db, cfg, "445").points) == 3
    assert "445" in {r["laser"] for r in latest_table(db, cfg, "lsm980")}
    build_trend_report(db, cfg, "lsm980")


@pytest.mark.req("TRK-06")
def test_identical_values_are_not_judged_on_rounding(history, monkeypatch) -> None:
    cfg, db = history(sessions=12, baseline=6)
    key = power_series(db, cfg).key
    real = db.series

    def flat(*args: Any) -> list[Any]:
        from dataclasses import replace

        return [
            replace(v, value=1.0 if i % 2 else 1.0 - 2.2e-16) for i, v in enumerate(real(*args))
        ]

    monkeypatch.setattr(db, "series", flat)
    s = build_series(db, cfg.profile("lsm980"), key)
    assert s.segments[0].state == "established" and s.segments[0].sd == 0.0
    assert all(p.rules == () for p in s.points)


@pytest.mark.req("TRK-10")
def test_flat_trend_has_no_crossing_date() -> None:
    points = [
        control.Point(i, NOW + timedelta(days=i), 1.0 - i * 1e-13, "mW", 9, 0) for i in range(5)
    ]
    series = control.Series(
        Key("lsm980", "488", None, "unspecified", "power_mw"),
        "mW",
        points,
        [control.Segment(0, None, "in progress", 5, 20)],
        [],
        spec_min=0.5,
    )
    t = control.trend(series, 10)
    assert t is not None and t.projected_crossing is None


@pytest.mark.req("TRK-05")
def test_baseline_span_does_not_depend_on_the_period_shown(history) -> None:
    from powerwidget.report.trend import crop

    cfg, db = history(sessions=12, baseline=6)
    s = power_series(db, cfg)
    span = (s.points[0].start, s.points[5].start)
    assert s.segments[0].baseline_span == span
    shown = crop(s, s.points[8].start.date(), None, None)
    assert len(shown.points) == 4 and shown.segments[0].baseline_span == span


@pytest.mark.req("MET-08")
def test_metric_that_is_not_a_number_is_left_out(cfg, db, opm_session, monkeypatch) -> None:
    from powerwidget import sessions

    monkeypatch.setattr(
        sessions, "linearity", lambda points: Linearity(3, 0.0, 0.0, 1.0, float("nan"))
    )
    summary = ingest(db, cfg, [opm_session()], instrument="lsm980")
    assert not summary.errors
    names = {m.metric for m in db.metrics(1)}
    assert "lin_r2" in names and "lin_max_dev_pct" not in names


# ------------------------------------------------------------ exports and bundles
@pytest.mark.req("REP-04", "REP-05")
def test_second_export_does_not_replace_the_first(cfg, db, opm_session) -> None:
    ingest(db, cfg, [opm_session()], instrument="lsm980")
    first = export_tables(db, "lsm980", export_base(cfg, "lsm980"))
    second = export_tables(db, "lsm980", export_base(cfg, "lsm980"))
    assert not set(first) & set(second) and all(p.exists() for p in [*first, *second])


@pytest.mark.req("TRK-11")
def test_bundle_import_twice_and_with_a_refused_file(
    cfg, db, opm_session, tmp_path: Path, tmp_config: Path
) -> None:
    ingest(db, cfg, [opm_session()], instrument="lsm980")
    db.set_excluded(1, True, "shutter closed")
    db.add_metadata(1, "operator", "A. Smith", "user")
    export_bundle(db, tmp_path / "bundle")
    p = tmp_config / "instruments" / "lsm980.yaml"
    lines = p.read_text(encoding="utf-8").splitlines()
    p.write_text("\n".join(x for x in lines if 'id: "405"' not in x) + "\n", encoding="utf-8")
    target = load_config(tmp_config)
    with Database(tmp_path / "target.sqlite", "Importer") as other:
        counts = import_bundle(other, target, tmp_path / "bundle")
        assert counts["files"] == 4 and counts["rejected"] == 1
        assert counts["exclusions"] == 1 and counts["metadata"] == 1
        again = import_bundle(other, target, tmp_path / "bundle")
        assert again["exclusions"] == again["metadata"] == again["files"] == 0
        assert len(other.exclusion_history(1)) == 1


@pytest.mark.req("UI-02")
def test_bad_options_give_a_message(tmp_config: Path, tmp_path: Path) -> None:
    for args in (
        ["audit", "--from", "yesterday"],
        ["lookup", "--instrument", "lsm980", "--laser", "488", "--at", "yesterday"],
    ):
        err = io.StringIO()
        assert main([*args, "--config", str(tmp_config)], io.StringIO(), err) == 2
        assert "yesterday" in err.getvalue() and "YYYY-MM-DD" in err.getvalue()


def test_append_only_still_holds(cfg, db, opm_session) -> None:
    ingest(db, cfg, [opm_session()], instrument="lsm980")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        db.conn.execute("DELETE FROM session_files")
