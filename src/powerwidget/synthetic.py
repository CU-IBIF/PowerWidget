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
