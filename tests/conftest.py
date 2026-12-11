from __future__ import annotations

import shutil
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from powerwidget.synthetic import write_opm_csv

ROOT = Path(__file__).resolve().parent.parent
GOLD = ROOT / "tests" / "data" / "gold" / "thorlabs_pm400_lsm980_2026-12-07"
CONFIG = ROOT / "config"
EXAMPLES = ROOT / "examples"


@pytest.fixture
def gold_dir() -> Path:
    return GOLD


@pytest.fixture
def config_dir() -> Path:
    return CONFIG


@pytest.fixture
def tmp_config(tmp_path: Path) -> Path:
    """A writable copy of the facility configuration."""
    dst = tmp_path / "config"
    shutil.copytree(CONFIG, dst)
    return dst


@pytest.fixture
def opm_session(tmp_path: Path):
    """Write a synthetic LSM 980 session (one OPM file per laser)."""

    def make(
        lasers=((405, 3.0e-3), (445, 0.4e-3), (488, 0.8e-3), (514, 0.9e-3), (639, 1.3e-3)),
        start=datetime(2026, 12, 7, 16, 4, 3),
        step_minutes=1.0,
        folder="session",
        **kw,
    ) -> Path:
        d = tmp_path / folder
        d.mkdir(exist_ok=True)
        for i, (wl, p) in enumerate(lasers):
            t = start + timedelta(minutes=i * step_minutes)
            write_opm_csv(
                d / f"cap{t:%Y_%m_%d_%H_%M_%S}_0.csv",
                wavelength_nm=wl,
                start=t,
                power_w=p,
                seed=i,
                **kw,
            )
        return d

    return make


@pytest.fixture
def cfg(tmp_config: Path):
    """The facility configuration, with the database and outputs in a temporary folder."""
    from powerwidget.settings import load_config

    return load_config(tmp_config)


@pytest.fixture
def db(cfg):
    """An empty results database in the temporary folder."""
    from powerwidget.tracking.store import Database

    with Database(cfg.settings.database, "Test Operator", host="test-host") as d:
        yield d


def set_profile(config: Path, old: str, new: str) -> None:
    """Edit the lsm980 profile of a test configuration."""
    p = config / "instruments" / "lsm980.yaml"
    text = p.read_text(encoding="utf-8")
    assert old in text, old
    p.write_text(text.replace(old, new), encoding="utf-8")


@pytest.fixture
def history(tmp_config: Path, tmp_path: Path):
    """Build a database with a synthetic history (LJ-SIM); returns (cfg, db) factory."""
    from powerwidget.ingest import ingest
    from powerwidget.settings import load_config
    from powerwidget.synthetic import write_history
    from powerwidget.tracking.store import Database

    opened = []

    def make(sessions=24, *, spec_488=None, baseline=None, **kw):
        if spec_488 is not None:
            set_profile(
                tmp_config,
                '{ id: "488", wavelength_nm: 488, aliases: ["488 nm", "L488"], spec_min_mw: null }',
                f'{{ id: "488", wavelength_nm: 488, aliases: ["488 nm", "L488"], spec_min_mw: {spec_488} }}',
            )
        if baseline is not None:
            set_profile(tmp_config, "baseline_sessions: 20 ", f"baseline_sessions: {baseline} ")
        cfg = load_config(tmp_config)
        write_history(tmp_path / "lj", sessions=sessions, **kw)
        db = Database(cfg.settings.database, "Test Operator", host="test-host")
        opened.append(db)
        ingest(db, cfg, [tmp_path / "lj"], instrument="lsm980")
        return cfg, db

    yield make
    for db in opened:
        db.close()
