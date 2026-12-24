"""IQ/OQ self-test (QA-05) and the run, backup, and selftest commands (UI-02)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from powerwidget.automation import selftest as st
from powerwidget.automation.cli import main


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = main(list(argv), out, err)
    return code, out.getvalue(), err.getvalue()


@pytest.mark.req("QA-05")
def test_selftest_passes_and_writes_a_record(tmp_path: Path) -> None:
    passed, record, files = st.selftest(tmp_path)
    assert passed, [c for c in record["checks"] if not c["passed"]]
    assert len(record["checks"]) == len(st.CHECKS)
    assert record["environment"]["packages"]["numpy"]
    assert json.loads(files["json"].read_text(encoding="utf-8"))["result"] == "PASS"
    assert files["pdf"].read_bytes().startswith(b"%PDF")
    assert "Sign-off" in files["html"].read_text(encoding="utf-8")


@pytest.mark.req("QA-05")
def test_a_failing_check_is_reported_and_others_run(monkeypatch) -> None:
    def broken(ws: object) -> str:
        raise AssertionError("deliberate")

    checks = (("broken", "QA-05", broken), *st.CHECKS[:1])
    monkeypatch.setattr(st, "CHECKS", checks)
    passed, record, files = st.selftest(None)
    assert not passed and files == {}
    assert record["checks"][0]["detail"] == "AssertionError: deliberate"
    assert record["checks"][1]["passed"]


@pytest.mark.req("UI-02", "QA-05")
def test_selftest_command(tmp_path: Path) -> None:
    code, out, _ = run("selftest", "-o", str(tmp_path))
    assert code == 0 and "Self-test PASS" in out and len(list(tmp_path.glob("*.pdf"))) == 1


@pytest.mark.req("UI-02", "AUT-06")
def test_backup_commands(history, tmp_config: Path, monkeypatch) -> None:
    history(sessions=2)
    monkeypatch.setenv("POWERWIDGET_CONFIG", str(tmp_config))
    code, out, _ = run("backup", "--keep", "3")
    assert code == 0 and "verified" in out
    path = out.split("Wrote ")[1].split(" (")[0]
    assert run("backup", "verify", path)[0] == 0
    code, out, _ = run("backup", "restore-check", path)
    assert code == 0 and "Restore check passed" in out
    Path(path).write_bytes(b"junk")
    code, _, err = run("backup", "verify", path)
    assert code == 1 and "Backup error" in err


@pytest.mark.req("UI-02", "AUT-02")
def test_run_command(tmp_config: Path, monkeypatch) -> None:
    from powerwidget.synthetic import write_history

    (tmp_config / "automation.yaml").write_text(
        "version: 1\nwatch:\n  - folder: incoming\n    instrument: lsm980\n"
        "    settle_seconds: 0\n",
        encoding="utf-8",
    )
    write_history(tmp_config.parent / "incoming", sessions=1)
    monkeypatch.setenv("POWERWIDGET_CONFIG", str(tmp_config))
    code, out, _ = run("run", "--job", "ingest", "--normal-priority")
    assert code == 0 and "ingest: 5 file(s), 1 report(s)" in out
    assert run("run", "--job", "ingest", "--normal-priority")[1] == "Nothing due.\n"
    assert run("run", "--job", "nonsense")[0] == 2
    (tmp_config.parent / "incoming" / "bad.csv").write_text("x\n")
    code, out, _ = run("run", "--job", "ingest", "--force", "--normal-priority")
    assert code == 1 and "ERROR" in out
    code, out, _ = run("check-config")
    assert "1 watch folder(s)" in out
