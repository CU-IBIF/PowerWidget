"""Verified backups with retention, and the restore check (AUT-06); after PSFWidget's tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from powerwidget.automation.backup import (
    BackupError,
    backup_database,
    is_network_path,
    restore_check,
    verify,
)


@pytest.mark.req("AUT-06")
def test_backup_is_verified_and_retention_applies(history, tmp_path: Path) -> None:
    cfg, _ = history(sessions=2)
    folder = tmp_path / "backups"
    t0 = datetime(2026, 3, 2, 2, 0, tzinfo=UTC)
    made = [
        backup_database(cfg.settings.database, folder, 2, t0 + timedelta(days=i)) for i in range(3)
    ]
    assert [p.name for p in made[2].removed] == [made[0].path.name]
    assert sorted(p.name for p in folder.glob("*.sqlite")) == [
        made[1].path.name,
        made[2].path.name,
    ]
    assert verify(made[2].path) == made[2].sha256
    assert (
        (folder / (made[2].path.name + ".sha256"))
        .read_text(encoding="utf-8")
        .startswith(made[2].sha256)
    )
    check = restore_check(made[2].path, against=cfg.settings.database)
    assert check.passed and check.counts["sessions"] == 2 and check.counts["readings"] == 990


@pytest.mark.req("AUT-06")
def test_damage_is_detected(history, tmp_path: Path) -> None:
    cfg, _ = history(sessions=1)
    b = backup_database(cfg.settings.database, tmp_path, 5, datetime.now(UTC))
    data = bytearray(b.path.read_bytes())
    data[-100] ^= 0xFF
    b.path.write_bytes(bytes(data))
    with pytest.raises(BackupError, match=r"SHA-256|integrity"):
        verify(b.path)
    with pytest.raises(BackupError, match="no database"):
        backup_database(tmp_path / "none.sqlite", tmp_path, 5, datetime.now(UTC))


@pytest.mark.req("AUT-06")
def test_restore_check_finds_missing_records(history, tmp_path: Path) -> None:
    cfg, _ = history(sessions=2)
    b = backup_database(cfg.settings.database, tmp_path / "b", 5, datetime.now(UTC))
    from powerwidget.tracking.store import Database

    with Database(tmp_path / "empty.sqlite", "x"):
        pass
    check = restore_check(b.path, against=tmp_path / "empty.sqlite")
    assert not check.passed and any("source_files" in d for d in check.differences)


@pytest.mark.req("NFR-10")
def test_network_paths(tmp_path: Path) -> None:
    assert is_network_path(Path("//server/share/db.sqlite"))
    assert not is_network_path(tmp_path / "db.sqlite")
