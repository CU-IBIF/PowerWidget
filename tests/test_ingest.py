"""Folder ingest into the database (IMP-01 … IMP-09, QA-04, NFR-02, NFR-05, MDA-04, MDA-07)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from powerwidget.ingest import archive_file, find_files, ingest, recompute, sha256_of
from powerwidget.tracking.store import Database

GOLD_MEANS = {"405": 3.2722, "445": 0.43817, "488": 0.82139, "514": 0.94269, "639": 1.3328}


@pytest.mark.req("IMP-01", "IMP-02", "IMP-09", "TRK-01", "MET-07")
def test_gold_folder(db, cfg, gold_dir) -> None:
    s = ingest(db, cfg, [gold_dir], instrument="lsm980")
    assert (s.count("loaded"), s.count("duplicate"), s.count("rejected")) == (5, 0, 0)
    assert s.sessions_created == [1] and s.sessions_updated == []
    (row,) = db.sessions("lsm980")
    assert row.method_id == "lsm980-open-aperture"
    power = {m.laser: m.value for m in db.metrics(1) if m.metric == "power_mw"}
    assert power == pytest.approx(GOLD_MEANS, rel=1e-4)
    assert row.lasers["561"] == {
        "measured": False, "expected": False, "set_points": [], "set_point_origins": [],
        "files": [], "zero_mw": None,
    }  # fmt: skip
    assert s.to_dict()["loaded"] == 5
    assert s.lines()[0].startswith("5 file(s) found: 5 loaded")


@pytest.mark.req("IMP-07", "IMP-09")
def test_duplicates_skipped_and_sessions_completed_later(db, cfg, gold_dir) -> None:
    files = sorted(gold_dir.glob("*.csv"))
    first = ingest(db, cfg, files[:2], instrument="lsm980")
    assert first.sessions_created == [1]
    second = ingest(db, cfg, [gold_dir], instrument="lsm980")
    assert (second.count("loaded"), second.count("duplicate")) == (3, 2)
    assert second.sessions_created == [] and second.sessions_updated == [1]
    assert len(db.computations(1)) == 2  # the first stays in the history
    assert len(db.session_files(1)) == 5
    f = db.file(1)
    assert (f.name, f.size, f.sha256) == (
        files[0].name,
        files[0].stat().st_size,
        sha256_of(files[0]),
    )


@pytest.mark.req("IMP-06")
def test_sessions_split_by_time_gap(db, cfg, opm_session) -> None:
    a = opm_session(folder="a", start=datetime(2026, 12, 1, 9, 0))
    b = opm_session(folder="b", start=datetime(2026, 12, 1, 14, 0))
    s = ingest(db, cfg, [a, b], instrument="lsm980")
    assert len(s.sessions_created) == 2
    starts = [r.start for r in db.sessions()]
    assert starts == [datetime(2026, 12, 1, 9, 0), datetime(2026, 12, 1, 14, 0)]


@pytest.mark.req("IMP-06")
def test_time_zone_stored_as_utc(tmp_config, opm_session) -> None:
    p = tmp_config / "instruments" / "lsm980.yaml"
    p.write_text(
        p.read_text(encoding="utf-8").replace("timezone: null", "timezone: America/Denver"),
        encoding="utf-8",
    )
    from powerwidget.settings import load_config

    cfg = load_config(tmp_config)
    with Database(cfg.settings.database, "t") as db:
        ingest(db, cfg, [opm_session(start=datetime(2026, 12, 1, 9, 0))], instrument="lsm980")
        start = db.sessions()[0].start
        assert start.utcoffset().total_seconds() == 0
        assert start.hour == 16  # 09:00 MST = 16:00 UTC
        assert (
            db.conn.execute("SELECT measured_at FROM source_files")
            .fetchone()[0]
            .endswith("+00:00")
        )


@pytest.mark.req("IMP-08", "NFR-05")
def test_bad_files_rejected_whole_without_stopping(db, cfg, opm_session, tmp_path: Path) -> None:
    d = opm_session()
    (d / "truncated.csv").write_bytes(b"S170C;1925510;Photodiode\n")
    (d / "garbage.csv").write_bytes(bytes(range(256)) * 10)
    from powerwidget.synthetic import write_opm_csv

    write_opm_csv(
        d / "unknown_laser.csv",
        wavelength_nm=700,
        start=datetime(2026, 12, 7, 16, 30),
        power_w=1e-3,
    )
    write_opm_csv(
        d / "too_high.csv", wavelength_nm=488, start=datetime(2026, 12, 7, 16, 31), power_w=9.0
    )
    write_opm_csv(
        d / "negative.csv", wavelength_nm=488, start=datetime(2026, 12, 7, 16, 32), power_w=-1e-3
    )
    s = ingest(db, cfg, [d], instrument="lsm980")
    reasons = {Path(f.path).name: f.reason for f in s.rejected}
    assert set(reasons) == {
        "truncated.csv",
        "garbage.csv",
        "unknown_laser.csv",
        "too_high.csv",
        "negative.csv",
    }
    assert "700 nm" in reasons["unknown_laser.csv"] and "[laser]" in reasons["unknown_laser.csv"]
    assert "outside 0 … 5000 mW" in reasons["too_high.csv"]
    assert "line 3 [power]" in reasons["negative.csv"]
    assert s.count("loaded") == 5
    # nothing of a rejected file is stored
    assert db.counts()["source_files"] == 5
    assert any(line.startswith("REJECTED") for line in s.lines())


@pytest.mark.req("QA-04")
def test_archive_verified(db, cfg, gold_dir, tmp_path: Path) -> None:
    ingest(db, cfg, [gold_dir], instrument="lsm980")
    f = db.file(1)
    assert f.archived_path is not None
    assert sha256_of(Path(f.archived_path)) == f.sha256
    # A second archive of the same file is a no-op; a corrupted copy is detected.
    src = gold_dir / f.name
    assert archive_file(src, f.sha256, db.path) == Path(f.archived_path)
    Path(f.archived_path).write_bytes(b"tampered")
    with pytest.raises(OSError, match="different content"):
        archive_file(src, f.sha256, db.path)


@pytest.mark.req("NFR-02", "NFR-01")
def test_reproducible_from_stored_readings(cfg, gold_dir, tmp_path: Path) -> None:
    def metrics(path: Path) -> list[tuple]:
        with Database(path, "t") as d:
            ingest(d, cfg, [gold_dir], instrument="lsm980")
            recompute(d, cfg, reason="check")
            comps = d.computations(1)
            a = d.conn.execute(
                "SELECT laser, set_point, metric, value FROM metrics WHERE computation_id=? ORDER BY id",
                (comps[0]["id"],),
            ).fetchall()
            b = d.conn.execute(
                "SELECT laser, set_point, metric, value FROM metrics WHERE computation_id=? ORDER BY id",
                (comps[1]["id"],),
            ).fetchall()
            assert [tuple(r) for r in a] == [
                tuple(r) for r in b
            ]  # recomputed from stored readings
            return [tuple(r) for r in a]

    assert metrics(tmp_path / "one.sqlite") == metrics(tmp_path / "two.sqlite")


@pytest.mark.req("NFR-01")
def test_stored_values_equal_source(db, cfg, gold_dir) -> None:
    ingest(db, cfg, [gold_dir], instrument="lsm980")
    row = db.conn.execute(
        "SELECT r.original_value, r.power_mw FROM readings r JOIN source_files f ON f.id = r.file_id "
        "WHERE f.name = 'cap2026_12_07_16_04_03_0.csv' ORDER BY r.id LIMIT 1"
    ).fetchone()
    assert row[0] == 3.27259588e-03 and row[1] == pytest.approx(3.27259588, rel=1e-12)


@pytest.mark.req("MDA-07")
def test_sensor_change_flagged(db, cfg, opm_session) -> None:
    ingest(db, cfg, [opm_session(folder="a", start=datetime(2026, 12, 1, 9))], instrument="lsm980")
    ingest(
        db,
        cfg,
        [opm_session(folder="b", start=datetime(2026, 12, 8, 9), sensor_serial="777")],
        instrument="lsm980",
    )
    w = db.session(2).warnings
    assert any("sensor serial changed from 1925510 to 777" in x for x in w)
    assert any("profile lsm980 expects 1925510" in x for x in w)


@pytest.mark.req("MDA-04")
def test_calibration_age(tmp_config, opm_session) -> None:
    p = tmp_config / "instruments" / "lsm980.yaml"
    p.write_text(
        p.read_text(encoding="utf-8").replace(
            "calibration_date: null", "calibration_date: 2025-06-01"
        ),
        encoding="utf-8",
    )
    from powerwidget.settings import load_config

    cfg = load_config(tmp_config)
    with Database(cfg.settings.database, "t") as db:
        ingest(db, cfg, [opm_session(start=datetime(2026, 12, 1, 9))], instrument="lsm980")
        assert any("calibrated 2025-06-01, 18.0 months" in w for w in db.session(1).warnings)
        assert db.metadata(1)["calibration_date"][:2] == ("2025-06-01", "profile")


@pytest.mark.req("IMP-01")
def test_find_files(tmp_path: Path, opm_session) -> None:
    d = opm_session()
    (d / "sub").mkdir()
    (d / "sub" / "x.csv").write_text("x")
    (d / "notes.docx").write_text("x")
    assert len(find_files([d])) == 6
    assert len(find_files([d], recursive=False)) == 5
    assert find_files([d / "sub" / "x.csv", d / "sub" / "x.csv"]) == [d / "sub" / "x.csv"]
    with pytest.raises(FileNotFoundError):
        find_files([tmp_path / "nope"])


def test_progress_and_summary_dict(db, cfg, gold_dir) -> None:
    seen: list[tuple[int, int, str]] = []
    s = ingest(db, cfg, [gold_dir], instrument="lsm980", progress=lambda *a: seen.append(a))
    assert seen[0][:2] == (0, 5) and seen[-1] == (5, 5, "")
    assert json.dumps(s.to_dict())
