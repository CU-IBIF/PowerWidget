"""Data model shared by readers, sessions, and metrics.

All types are frozen dataclasses so that every pipeline stage has typed,
immutable inputs and outputs (DEVELOPMENT_PLAN §3.1).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class SourceFile:
    """Provenance of one data file (IMP-07, QA-04)."""

    path: Path
    name: str
    size: int
    sha256: str


@dataclass(frozen=True, slots=True)
class Reading:
    """One power reading in canonical units.

    Attributes
    ----------
    row
        1-based line number in the source file.
    power_mw
        Power in milliwatts (IMP-05).
    original_value, original_unit
        The value and unit as written in the file.
    elapsed_s
        Time since the start of the capture, when the file gives one.
    timestamp
        Absolute time of the reading (time-zone aware when the zone is known).
    laser
        Laser name or wavelength as written in the file (or taken from the
        meter wavelength), before mapping to a profile laser (MDA-02).
    set_point
        Laser set point in %, when the file gives one.
    meter_wavelength_nm
        Wavelength the power meter was set to, when known (MDA-03).
    attributes
        Unmapped values, kept verbatim (IMP-10).
    """

    row: int
    power_mw: float
    original_value: float
    original_unit: str
    elapsed_s: float | None = None
    timestamp: datetime | None = None
    laser: str | None = None
    set_point: float | None = None
    meter_wavelength_nm: float | None = None
    attributes: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Capture:
    """The parsed content of one data file.

    A file may hold one laser (the Thorlabs PM400 export used on the LSM 980)
    or many lasers and set points (a long table); readings carry their own
    laser and set point.
    """

    source: SourceFile
    mapping_id: str
    mapping_version: int
    mapping_sha256: str
    encoding: str
    metadata: dict[str, str | float | None]
    measured_at: datetime | None
    readings: tuple[Reading, ...]
    attributes: dict[str, str] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()

    @property
    def lasers(self) -> tuple[str, ...]:
        """Distinct laser labels in file order."""
        seen: dict[str, None] = {}
        for r in self.readings:
            if r.laser is not None:
                seen.setdefault(r.laser, None)
        return tuple(seen)
