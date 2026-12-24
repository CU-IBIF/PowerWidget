"""Automation config, unattended runs, state, locking, alerts (AUT-01 … AUT-05)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from powerwidget.automation.config import load_automation
from powerwidget.automation.runner import (
    RunLockedError,
    assign_instrument,
    run_due,
    state_dir,
)
from powerwidget.errors import ConfigError
from powerwidget.settings import load_config
from powerwidget.synthetic import write_history
from powerwidget.tracking.store import Database

NOW = datetime(2026, 3, 2, 8, 0, tzinfo=UTC)


def write_auto(config: Path, body: str) -> None:
    (config / "automation.yaml").write_text("version: 1\n" + body, encoding="utf-8")


WATCH = """\
watch:
  - folder: incoming
    instrument: lsm980
    settle_seconds: 0
schedule:
  ingest: every 15 minutes
  trend_report: weekly monday 07:30
  backup: daily 02:00
"""


@pytest.fixture
def setup(tmp_config: Path):
    def make(body: str = WATCH, sessions: int = 3):
        write_auto(tmp_config, body)
        write_history(tmp_config.parent / "incoming", sessions=sessions)
        cfg = load_config(tmp_config)
        return cfg, load_automation(cfg)

    return make


@pytest.mark.req("AUT-04")
def test_defaults_and_example(config_dir: Path, tmp_config: Path) -> None:
    cfg = load_config(config_dir)
    auto = load_automation(cfg)
    assert auto.watch[0].instrument == "lsm980" and auto.backup_keep == 30
    (tmp_config / "automation.yaml").unlink()
    assert load_automation(load_config(tmp_config)).source == "defaults"


@pytest.mark.req("AUT-04")
@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("watch:\n  - folder: x\n    instrument: nope\n", "unknown instrument"),
        ("watch:\n  - folder: x\n    method: nope\n", "unknown method"),
        ("watch:\n  - folder: x\n    colour: red\n", "unknown key"),
        ("watch:\n  - x\n", "expected a table"),
        ("watch:\n  - folder: x\n    assign: [{pattern: a}]\n", "needs pattern and instrument"),
        (
            "watch:\n  - folder: x\n    assign: [{pattern: a, instrument: b}]\n",
            "unknown instrument",
        ),
        ("watch:\n  - folder: x\n    patterns: '*.csv'\n", "list of file patterns"),
        ("watch:\n  - folder: x\n    recursive: 1\n", "true or false"),
        ("watch:\n  - folder: x\n    settle_seconds: -1\n", "0 or more"),
        ("schedule:\n  ingest: sometimes\n", "schedule.ingest"),
        ("schedule:\n  trend_days: 0\n", "trend_days"),
        ("backup:\n  keep: 0\n", "keep"),
        ("backup:\n  folder: x\n", "unknown key"),
    ],
)
def test_config_errors(tmp_config: Path, body: str, message: str) -> None:
    write_auto(tmp_config, body)
    with pytest.raises(ConfigError, match=message):
        load_automation(load_config(tmp_config))


def test_version_and_yaml_errors(tmp_config: Path) -> None:
    (tmp_config / "automation.yaml").write_text("version: 2\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="version 1"):
        load_automation(load_config(tmp_config))
    (tmp_config / "automation.yaml").write_text("version: [\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="not valid YAML"):
        load_automation(load_config(tmp_config))
    (tmp_config / "automation.yaml").write_text("- 1\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="table of keys"):
        load_automation(load_config(tmp_config))


@pytest.mark.req("AUT-01")
def test_assign_by_pattern_and_content(setup, tmp_config: Path) -> None:
    cfg, _ = setup(
        "watch:\n  - folder: incoming\n    assign: [{pattern: '*2026-01-05*', instrument: lsm980}]\n"
    )
    auto = load_automation(cfg)
    files = sorted((tmp_config.parent / "incoming").rglob("*.csv"))
    watch = auto.watch[0]
    assert assign_instrument(files[0], watch, cfg) == "lsm980"  # by folder name pattern
    assert assign_instrument(files[-1], watch, cfg) == "lsm980"  # by sensor serial 1925510
    other = files[-1].with_name("other.csv")
    from powerwidget.synthetic import write_opm_csv

    write_opm_csv(other, wavelength_nm=488, start=datetime(2026, 2, 1), power_w=1e-3,
                  sensor_serial="999")  # fmt: skip
    with pytest.raises(ValueError, match="matches 0 profiles"):
        assign_instrument(other, watch, cfg)


@pytest.mark.req("AUT-01", "AUT-02", "AUT-03", "AUT-05", "QA-01")
def test_run_ingests_reports_and_remembers(setup) -> None:
    cfg, auto = setup(sessions=3)
    runs = run_due(cfg, auto, now=NOW, jobs=("ingest",))
    (s,) = runs
    assert len(s.ingested) == 15 and not s.errors
    assert len(s.reports) == 3  # one session report per new session
    folder = state_dir(cfg)
    state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    assert len(state["files"]) == 15 and "ingest" in state["jobs"]
    summary = json.loads(next((folder / "runs").glob("*_ingest.json")).read_text(encoding="utf-8"))
    assert summary["account"].startswith("powerwidget-scheduler") and summary["software_version"]
    assert "run ingest finished: 15 file(s)" in (folder / "powerwidget.log").read_text(
        encoding="utf-8"
    )
    with Database(cfg.settings.database, "check") as db:
        assert db.session(1).created_by.startswith("powerwidget-scheduler")
    assert (cfg.settings.output_root / "status" / "lsm980_STATUS.json").exists()
    # Not due again within 15 minutes; when forced, nothing new is read.
    assert run_due(cfg, auto, now=NOW + timedelta(minutes=5), jobs=("ingest",)) == []
    (again,) = run_due(cfg, auto, now=NOW + timedelta(minutes=5), jobs=("ingest",), force=True)
    assert again.ingested == [] and again.reports == []


@pytest.mark.req("AUT-03", "AUT-05", "NFR-05")
def test_bad_files_and_missing_folders_do_not_stop_a_run(setup, tmp_config: Path) -> None:
    body = WATCH.replace("schedule:", "  - folder: missing\n    instrument: lsm980\nschedule:")
    cfg, auto = setup(body, sessions=1)
    (tmp_config.parent / "incoming" / "broken.csv").write_text("not a power file\n")
    (s,) = run_due(cfg, auto, now=NOW, jobs=("ingest",))
    assert len(s.ingested) == 5
    wheres = " ".join(e["where"] for e in s.errors)
    assert "missing" in wheres and "broken.csv" in wheres
    alert = (cfg.settings.output_root / "status" / "lsm980_ALERT.txt").read_text(encoding="utf-8")
    assert "ERROR" in alert and "broken.csv" in alert


@pytest.mark.req("AUT-01")
def test_files_still_being_written_wait(setup) -> None:
    cfg, auto = setup(WATCH.replace("settle_seconds: 0", "settle_seconds: 3600"), sessions=1)
    (s,) = run_due(cfg, auto, now=NOW, jobs=("ingest",))
    assert s.ingested == [] and len(s.skipped) == 5


@pytest.mark.req("AUT-02")
def test_lock_prevents_overlapping_runs(setup) -> None:
    cfg, auto = setup(sessions=1)
    lock = state_dir(cfg) / "run.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text(json.dumps({"since": NOW.isoformat()}))
    with pytest.raises(RunLockedError):
        run_due(cfg, auto, now=NOW + timedelta(minutes=1))
    # A stale lock (older than 6 h) is removed.
    assert run_due(cfg, auto, now=NOW + timedelta(hours=7), jobs=("ingest",))
    assert not lock.exists()


@pytest.mark.req("AUT-02", "REP-02", "AUT-06")
def test_trend_and_backup_jobs(setup) -> None:
    cfg, auto = setup(sessions=3)
    run_due(cfg, auto, now=NOW, jobs=("ingest",))
    # Schedules wait for their first time after the schedule was first seen.
    assert (
        run_due(cfg, auto, now=NOW + timedelta(minutes=1), jobs=("trend_report", "backup")) == []
    )
    later = NOW + timedelta(days=7)
    runs = {s.job: s for s in run_due(cfg, auto, now=later, jobs=("trend_report", "backup"))}
    assert runs["trend_report"].reports and runs["trend_report"].reports[0].endswith(".pdf")
    assert Path(runs["backup"].backups[0]).exists()
