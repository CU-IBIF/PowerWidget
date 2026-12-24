"""Seeded generators of test files with known answers (T0.4, SYN-CSV).

:func:`write_opm_csv` writes a file in the Thorlabs Optical Power Monitor
layout (one laser per file, Windows-1252), byte-compatible with the PM400
exports in ``tests/data/gold``. Values are exactly reproducible for a seed.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import numpy as np


def opm_text(
    *,
    wavelength_nm: float,
    start: datetime,
    power_w: float | Sequence[float],
    n: int = 99,
    interval_ms: float = 100.0,
    noise_w: float = 0.0,
    seed: int = 0,
    sensor_model: str = "S170C",
    sensor_serial: str = "1925510",
    range_mode: str = "manual",
    attenuation_db: float = 0.0,
    unit: str = "W",
) -> str:
    """Return the text of a synthetic OPM export.

    ``power_w`` is a constant or one value per sample; Gaussian noise of SD
    ``noise_w`` is added with the given seed.
    """
    rng = np.random.default_rng(seed)
    if isinstance(power_w, int | float):
        base = np.full(n, float(power_w))
    else:
        base = np.asarray(power_w, dtype=float)
    if base.size != n:
        raise ValueError("power_w must be a number or have n values")
    values = base + (rng.normal(0.0, noise_w, n) if noise_w > 0 else 0.0)
    # The OPM writes the month capitalised and am/pm in lower case.
    stamp = start.strftime("%b %d %Y %I:%M:%S ") + start.strftime("%p").lower()
    lines = [
        f"{sensor_model};{sensor_serial};Photodiode;{interval_ms:g} ms;{wavelength_nm:g} nm;"
        f"{range_mode};{attenuation_db:g} dB;{unit};None;°F;{stamp}",
        f"[ms];[{unit}];[°F*10]",
    ]
    for i, v in enumerate(values):
        t = round((i + 1) * interval_ms)
        lines.append(f"{t:010d}; {v:.8e};   NAN")
    return "\n".join(lines) + "\n"


def write_opm_csv(path: Path, **kwargs: object) -> Path:
    """Write :func:`opm_text` to ``path`` in Windows-1252, as the OPM does."""
    path.write_bytes(opm_text(**kwargs).encode("cp1252"))  # type: ignore[arg-type]
    return path


#: Nominal LSM 980 powers in W, from the 2026-12-07 files (for LJ-SIM).
LSM980_POWER_W = {405: 3.27e-3, 445: 0.438e-3, 488: 0.821e-3, 514: 0.943e-3, 639: 1.333e-3}


def write_history(
    folder: Path,
    *,
    sessions: int = 30,
    start: datetime | None = None,
    interval_days: float = 7.0,
    powers_w: dict[int, float] | None = None,
    session_sd_pct: float = 1.0,
    drift_pct_per_session: dict[int, float] | None = None,
    step: dict[int, tuple[int, float]] | None = None,
    seed: int = 0,
    sensor_serial: str = "1925510",
) -> list[Path]:
    """Write a seeded history of OPM sessions (LJ-SIM, VV_PLAN §3).

    Each session has one file per laser, one minute apart. A laser's power
    varies between sessions with SD ``session_sd_pct`` % of its nominal value,
    drifts by ``drift_pct_per_session`` % per session, and ``step`` gives a
    step change ``{wavelength: (from_session, pct)}``. Returns the folders.
    """
    from datetime import timedelta

    rng = np.random.default_rng(seed)
    start = start or datetime(2026, 1, 5, 9, 0)
    powers = powers_w or LSM980_POWER_W
    out = []
    for i in range(sessions):
        t0 = start + timedelta(days=i * interval_days)
        d = folder / f"{t0:%Y-%m-%d}"
        d.mkdir(parents=True, exist_ok=True)
        for j, (wl, p) in enumerate(sorted(powers.items())):
            factor = 1 + rng.normal(0, session_sd_pct / 100)
            factor += (drift_pct_per_session or {}).get(wl, 0.0) / 100 * i
            if step and wl in step and i >= step[wl][0]:
                factor += step[wl][1] / 100
            t = t0 + timedelta(minutes=j)
            write_opm_csv(
                d / f"cap{t:%Y_%m_%d_%H_%M_%S}_0.csv",
                wavelength_nm=wl,
                start=t,
                power_w=p * factor,
                noise_w=p * 0.0005,
                seed=seed * 1000 + i * 10 + j,
                sensor_serial=sensor_serial,
            )
        out.append(d)
    return out
