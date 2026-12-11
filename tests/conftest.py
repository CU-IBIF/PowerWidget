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
