"""The results database: append-only, audited, attributable (TRK-01, NFR-06, QA-01, QA-02)."""

from __future__ import annotations

import sqlite3
from datetime import date, datetime
from pathlib import Path

import pytest

from powerwidget.ingest import ingest
from powerwidget.tracking.schema import APPEND_ONLY
from powerwidget.tracking.store import Database, StoreError


@pytest.fixture
def loaded(db, cfg, gold_dir):
    ingest(db, cfg, [gold_dir], instrument="lsm980")
    db.add_event("lsm980", "service", datetime(2026, 12, 9), "visit")
    db.set_excluded(1, True, "test", laser="405")
    db.add_metadata(1, "operator", "J. Smith", "user")
    rid, _ = db.add_report("session", "lsm980/1", "PASS", Path("r.html"), "0" * 64)
    db.approve(rid, "approved", "reviewed and approved")
    return db


@pytest.mark.req("NFR-06", "TRK-01")
@pytest.mark.parametrize("table", APPEND_ONLY)
def test_every_table_refuses_update_and_delete(loaded, table) -> None:
    n = loaded.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    assert n > 0, f"fixture should put a row in {table}"
    col = loaded.conn.execute(f"SELECT * FROM {table}").description[0][0]
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        loaded.conn.execute(f"UPDATE {table} SET {col} = {col}")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        loaded.conn.execute(f"DELETE FROM {table}")


@pytest.mark.req("QA-01", "NFR-06")
def test_writes_are_audited_and_attributed(loaded) -> None:
    log = loaded.audit_log()
    actions = {r["action"] for r in log}
    assert {"create database", "ingest file", "create session", "compute session"} <= actions
    assert {"add event", "exclude", "set metadata", "issue report", "report approved"} <= actions
    assert {r["actor"] for r in log} == {"Test Operator"}
    assert {r["host"] for r in log} == {"test-host"}
    assert all(r["at"].endswith("+00:00") for r in log)  # UTC
    today = date.today()
    assert loaded.audit_log(today, today) or loaded.audit_log()


@pytest.mark.req("QA-01")
def test_operator_required(tmp_path: Path) -> None:
    with pytest.raises(StoreError, match="operator"):
        Database(tmp_path / "x.sqlite", "  ")


@pytest.mark.req("NFR-05")
def test_refuses_foreign_files(tmp_path: Path) -> None:
    bad = tmp_path / "bad.sqlite"
    bad.write_bytes(b"not a database" * 100)
    with pytest.raises(StoreError, match="not a PowerWidget database"):
        Database(bad, "x")


@pytest.mark.req("TRK-08")
def test_exclusion_and_reinclusion_keep_history(loaded) -> None:
    assert loaded.is_excluded(1, "405") == "test"
    assert loaded.is_excluded(1, "445") is None
    loaded.set_excluded(1, False, "was fine", laser="405")
    assert loaded.is_excluded(1, "405") is None
    loaded.set_excluded(1, True, "whole session")
    assert loaded.is_excluded(1, "445") == "whole session"
    assert [h["action"] for h in loaded.exclusion_history(1)] == ["exclude", "include", "exclude"]
    with pytest.raises(StoreError, match="reason"):
        loaded.set_excluded(1, True, " ")


@pytest.mark.req("MDA-05")
def test_user_metadata_overrides_and_keeps_origin(loaded) -> None:
    meta = loaded.metadata(1)
    assert meta["sensor_serial"][:2] == ("1925510", "file")
    assert meta["power_meter"][1] == "profile"
    assert meta["operator"] == ("J. Smith", "user", "Test Operator")
    loaded.add_metadata(1, "sensor_serial", "999", "user")
    assert loaded.metadata(1)["sensor_serial"][:2] == ("999", "user")


@pytest.mark.req("TRK-07")
def test_events(loaded) -> None:
    loaded.add_event(
        "lsm980",
        "laser replacement",
        datetime(2026, 12, 10),
        "new 488",
        laser="488",
        rebaseline=True,
    )
    assert [e.kind for e in loaded.events("lsm980")] == ["service", "laser replacement"]
    assert [e.kind for e in loaded.events("lsm980", "405")] == ["service"]
    with pytest.raises(StoreError, match="kind"):
        loaded.add_event("lsm980", "party", datetime(2026, 1, 1), "x")
    with pytest.raises(StoreError, match="describe"):
        loaded.add_event("lsm980", "other", datetime(2026, 1, 1), "")


@pytest.mark.req("QA-02")
def test_reports_are_versioned_and_approvals_append_only(loaded) -> None:
    rid2, version = loaded.add_report("session", "lsm980/1", "PASS", Path("r2.html"), "1" * 64)
    assert version == 2
    latest = loaded.report_version("session", "lsm980/1")
    assert latest is not None and latest["id"] == rid2 and latest["replaces"] == rid2 - 1
    assert latest["decision"] is None
    loaded.approve(rid2, "rejected", "reviewed", "wrong file")
    assert loaded.report_version("session", "lsm980/1")["decision"] == "rejected"
    with pytest.raises(StoreError):
        loaded.approve(rid2, "maybe", "x")
    with pytest.raises(StoreError, match="meaning"):
        loaded.approve(rid2, "approved", "")
    with pytest.raises(StoreError, match="no report"):
        loaded.approve(999, "approved", "x")


@pytest.mark.req("TRK-01")
def test_schema_version_check(cfg, loaded) -> None:
    path = loaded.path
    loaded.close()
    con = sqlite3.connect(path)
    con.execute("INSERT INTO schema_version VALUES (99, 'x', 'x')")
    con.commit()
    con.close()
    with pytest.raises(StoreError, match="schema version 99"):
        Database(path, "x")


def test_missing_records(db) -> None:
    with pytest.raises(StoreError):
        db.session(1)
    with pytest.raises(StoreError):
        db.file(1)
    assert db.sessions() == [] and db.instruments() == []
