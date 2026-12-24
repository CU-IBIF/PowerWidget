"""Database commands of the CLI (UI-02, IMP-09, MDA-05, TRK-07, TRK-08)."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from powerwidget.automation.cli import main


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = main(list(argv), out, err)
    return code, out.getvalue(), err.getvalue()


@pytest.fixture
def cli(tmp_config: Path, monkeypatch):
    monkeypatch.setenv("POWERWIDGET_CONFIG", str(tmp_config))
    monkeypatch.setenv("POWERWIDGET_OPERATOR", "CLI Tester")
    return run


@pytest.mark.req("UI-02", "IMP-09")
def test_ingest_sessions_show(cli, gold_dir) -> None:
    code, out, _ = cli("ingest", str(gold_dir), "--instrument", "lsm980", "--progress")
    assert code == 0 and "5 loaded" in out
    code, out, _ = cli("ingest", str(gold_dir), "--instrument", "lsm980")
    assert code == 0 and "5 duplicate" in out
    code, out, _ = cli("sessions")
    assert code == 0 and "lsm980-open-aperture rev 1" in out and " 5/6 " in out
    code, out, _ = cli("show", "1")
    assert code == 0
    assert "sensor_serial        1925510  (file)" in out
    assert "561   not measured (not in method)" in out
    assert "Power" in out and "3.27219 mW" in out


@pytest.mark.req("UI-02", "MDA-05", "TRK-08", "TRK-07", "QA-01")
def test_edits(cli, gold_dir) -> None:
    cli("ingest", str(gold_dir), "--instrument", "lsm980")
    assert cli("metadata", "1", "operator", "J. Smith")[0] == 0
    assert cli("exclude", "1", "--laser", "405", "--reason", "sensor bumped")[0] == 0
    code, out, _ = cli("show", "1")
    assert "operator             J. Smith  (user, CLI Tester)" in out
    assert "EXCLUDED laser 405: sensor bumped" in out
    assert cli("include", "1", "--laser", "405", "--reason", "checked")[0] == 0
    assert "EXCLUDED" not in cli("show", "1")[1]
    code, out, _ = cli(
        "event", "add", "--instrument", "lsm980", "--kind", "service", "--date", "2026-12-09",
        "--description", "Zeiss visit", "--laser", "488", "--rebaseline",
    )  # fmt: skip
    assert code == 0 and "new baseline" in out
    code, out, _ = cli("event", "list", "--instrument", "lsm980")
    assert "laser 488" in out and "REBASELINE Zeiss visit  (CLI Tester)" in out
    assert cli("recompute", "--reason", "settings changed")[1].startswith("Recomputed 1")


def test_errors(cli, gold_dir) -> None:
    assert cli("show", "9")[0] == 2
    assert cli("ingest", str(gold_dir), "--instrument", "nope")[0] == 2
    code, _, err = cli(
        "event", "add", "--instrument", "lsm980", "--kind", "other", "--date", "yesterday",
        "--description", "x",
    )  # fmt: skip
    assert code == 2 and "--date" in err
    code, _, err = cli(
        "event", "add", "--instrument", "lsm980", "--kind", "other", "--date", "2026-01-01",
        "--description", "x", "--laser", "999",
    )  # fmt: skip
    assert code == 2 and "999" in err


@pytest.mark.req("IMP-08")
def test_ingest_exit_status_on_rejection(cli, opm_session) -> None:
    d = opm_session()
    (d / "bad.csv").write_text("nonsense")
    code, out, _ = cli(
        "ingest", str(d), "--instrument", "lsm980", "--database", str(d.parent / "x.sqlite")
    )
    assert code == 1 and "REJECTED" in out and "5 loaded" in out


@pytest.mark.req("UI-02", "REP-01", "REP-02", "REP-04", "QA-02", "UI-07", "REP-08")
def test_report_commands(cli, history, tmp_config: Path) -> None:
    cfg, _ = history(sessions=22, spec_488=0.85)
    code, out, _ = cli("report", "session", "22")
    assert code == 0 and "issue 1" in out and ".pdf" in out
    code, out, _ = cli("report", "trend", "--instrument", "lsm980", "--format", "html")
    assert code == 0 and ".html" in out and ".pdf" not in out
    code, out, _ = cli("reports")
    assert code == 0 and "session" in out and "trend" in out
    assert cli("approve", "1", "--decision", "approved", "--meaning", "reviewed")[0] == 0
    assert "approved" in cli("reports", "--kind", "session")[1]
    code, out, _ = cli("export", "--instrument", "lsm980", "--format", "xlsx")
    assert code == 0 and ".xlsx" in out
    code, out, _ = cli("status", "--instrument", "lsm980")
    assert code in (0, 1) and "FAIL" in out
    assert (cfg.settings.output_root / "status" / "lsm980_ALERT.txt").exists()
    code, out, _ = cli("lookup", "--instrument", "lsm980", "--laser", "488")
    assert code == 0 and "mW" in out
    code, out, _ = cli("lookup", "--instrument", "lsm980")
    assert code == 0 and "639" in out
    csv_out = tmp_config.parent / "audit.csv"
    code, out, _ = cli("audit", "-o", str(csv_out), "--report")
    assert code == 0 and csv_out.read_text(encoding="utf-8").startswith("id,")
    folder = tmp_config.parent / "bundle"
    assert cli("bundle", "export", str(folder))[0] == 0
    code, out, _ = cli("bundle", "import", str(folder))
    assert code == 0 and "duplicates: 110" in out
