"""Measurement methods: how power is measured on an instrument (MDA-08, MDA-09).

A method is a versioned YAML file in ``config/methods``. It records what an
operator does on a data collection day: the Zen experiment and laser set
points, where the sensor goes, the power-meter settings, how long each
capture lasts, and the steps. Its SHA-256 and revision are stored with every
session measured with it (QA-03), captures are checked against its meter
settings (MDA-09), and it prints as a sheet with a record table
(:mod:`powerwidget.methods.sheet`, REP-10).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from powerwidget.config_files import check_keys, opt_float, opt_str, read_yaml
from powerwidget.errors import ConfigError
from powerwidget.model import Capture

STATUSES = {"draft", "approved", "retired"}


@dataclass(frozen=True)
class MethodLaser:
    """One laser step of a method."""

    laser: str
    meter_wavelength_nm: float | None = None
    set_point_pct: float | None = None
    zen_settings: dict[str, str] = field(default_factory=dict)
    note: str | None = None


@dataclass(frozen=True)
class MeterSettings:
    """Power-meter settings the method requires; ``None`` means not checked."""

    range_mode: str | None = None
    attenuation_db: float | None = None
    unit: str | None = None
    sample_interval_ms: float | None = None


@dataclass(frozen=True)
class Method:
    """A validated measurement method."""

    id: str
    revision: int
    status: str
    title: str
    instrument: str
    source: str
    sha256: str
    effective_from: date | None
    approved_by: str | None
    purpose: str
    measurement_plane: str | None
    zen: dict[str, str | None]
    console: str | None
    sensor_model: str | None
    sensor_serial: str | None
    meter: MeterSettings
    duration_s: float | None
    min_samples: int | None
    warmup_s: float
    lasers: tuple[MethodLaser, ...]
    steps: tuple[str, ...]
    record_columns: tuple[str, ...]
    open_items: tuple[str, ...]

    @property
    def label(self) -> str:
        """``id rev N (sha256 prefix)``, as printed on sheets and reports."""
        return f"{self.id} rev {self.revision} ({self.sha256[:12]})"

    def step_for(self, laser_id: str) -> MethodLaser | None:
        """The method's step for this laser, if any."""
        return next((m for m in self.lasers if m.laser == laser_id), None)

    def check_capture(self, capture: Capture, laser_id: str) -> list[str]:
        """Differences between a capture and this method (MDA-09); empty if none."""
        out: list[str] = []
        md = capture.metadata
        name = capture.source.name

        def differs(key: str, expected: str | float | None, *, what: str) -> None:
            if expected is None or key not in md:
                return
            found = md[key]
            if isinstance(expected, float) and isinstance(found, float):
                bad = abs(found - expected) > 1e-9
            else:
                bad = str(found).strip().lower() != str(expected).strip().lower()
            if bad:
                out.append(f"{name}: {what} is {found!r}, method {self.id} expects {expected!r}")

        differs("sensor_model", self.sensor_model, what="sensor model")
        differs("sensor_serial", self.sensor_serial, what="sensor serial")
        differs("range_mode", self.meter.range_mode, what="meter range mode")
        differs("attenuation", self.meter.attenuation_db, what="meter attenuation (dB)")
        differs("unit", self.meter.unit, what="meter unit")
        differs("sample_interval", self.meter.sample_interval_ms, what="sample interval (ms)")
        step = self.step_for(laser_id)
        if step is None:
            out.append(f"{name}: laser {laser_id} is not part of method {self.id}")
        elif step.meter_wavelength_nm is not None:
            found_wl = {r.meter_wavelength_nm for r in capture.readings if r.laser is not None}
            for wl in sorted(w for w in found_wl if w is not None):
                if abs(wl - step.meter_wavelength_nm) > 0.5:
                    out.append(
                        f"{name}: meter wavelength {wl:g} nm, method expects "
                        f"{step.meter_wavelength_nm:g} nm for laser {laser_id}"
                    )
        if self.min_samples is not None and len(capture.readings) < self.min_samples:
            out.append(
                f"{name}: {len(capture.readings)} samples, method requires ≥ {self.min_samples}"
            )
        return out


def _text_list(where: str, value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(s, str) for s in value):
        raise ConfigError(f"{where}: expected a list of text")
    return tuple(s.strip() for s in value)


def parse_method(data: dict[str, Any], *, source: str, sha256: str) -> Method:
    """Validate a method read from YAML."""
    w = source
    check_keys(
        w,
        data,
        {
            "version", "id", "revision", "status", "title", "instrument", "effective_from",
            "approved_by", "purpose", "measurement_plane", "zen", "power_meter", "capture",
            "lasers", "steps", "record_columns", "open_items",
        },
        {"version", "id", "revision", "title", "instrument", "lasers"},
    )  # fmt: skip
    if data["version"] != 1:
        raise ConfigError(f"{w}.version: only schema version 1 is supported")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", str(data["id"])):
        raise ConfigError(f"{w}.id: use letters, digits, '_', '-', '.'")
    rev = data["revision"]
    if not isinstance(rev, int) or isinstance(rev, bool) or rev < 1:
        raise ConfigError(f"{w}.revision: must be a whole number ≥ 1")
    status = str(data.get("status", "draft"))
    if status not in STATUSES:
        raise ConfigError(f"{w}.status: one of {sorted(STATUSES)}")
    eff = data.get("effective_from")
    if eff is not None and not isinstance(eff, date):
        raise ConfigError(f"{w}.effective_from: write a date as YYYY-MM-DD")

    zen = data.get("zen") or {}
    if not isinstance(zen, dict):
        raise ConfigError(f"{w}.zen: expected a table")
    check_keys(f"{w}.zen", zen, {"software", "experiment", "export_file", "note"})

    pm = data.get("power_meter") or {}
    if not isinstance(pm, dict):
        raise ConfigError(f"{w}.power_meter: expected a table")
    check_keys(f"{w}.power_meter", pm, {"console", "sensor_model", "sensor_serial", "settings"})
    st = pm.get("settings") or {}
    if not isinstance(st, dict):
        raise ConfigError(f"{w}.power_meter.settings: expected a table")
    check_keys(
        f"{w}.power_meter.settings",
        st,
        {"wavelength", "range_mode", "attenuation_db", "unit", "sample_interval_ms"},
    )

    cap = data.get("capture") or {}
    if not isinstance(cap, dict):
        raise ConfigError(f"{w}.capture: expected a table")
    check_keys(f"{w}.capture", cap, {"duration_s", "min_samples", "warmup_s"})
    ms = cap.get("min_samples")
    if ms is not None and (not isinstance(ms, int) or isinstance(ms, bool) or ms < 1):
        raise ConfigError(f"{w}.capture.min_samples: must be a whole number ≥ 1")

    lasers_raw = data["lasers"]
    if not isinstance(lasers_raw, list) or not lasers_raw:
        raise ConfigError(f"{w}.lasers: give a list of laser steps")
    lasers = []
    for i, item in enumerate(lasers_raw):
        lw = f"{w}.lasers[{i}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{lw}: expected a table")
        check_keys(
            lw,
            item,
            {"laser", "meter_wavelength_nm", "set_point_pct", "zen_settings", "note"},
            {"laser"},
        )
        zs = item.get("zen_settings") or {}
        if not isinstance(zs, dict):
            raise ConfigError(f"{lw}.zen_settings: expected a table")
        sp = opt_float(f"{lw}.set_point_pct", item.get("set_point_pct"))
        if sp is not None and not 0 <= sp <= 100:
            raise ConfigError(f"{lw}.set_point_pct: must be 0–100")
        lasers.append(
            MethodLaser(
                laser=str(item["laser"]),
                meter_wavelength_nm=opt_float(
                    f"{lw}.meter_wavelength_nm", item.get("meter_wavelength_nm")
                ),
                set_point_pct=sp,
                zen_settings={str(k): str(v) for k, v in zs.items()},
                note=opt_str(f"{lw}.note", item.get("note")),
            )
        )
    warmup = opt_float(f"{w}.capture.warmup_s", cap.get("warmup_s", 0))
    assert warmup is not None
    return Method(
        id=str(data["id"]),
        revision=rev,
        status=status,
        title=str(data["title"]),
        instrument=str(data["instrument"]),
        source=source,
        sha256=sha256,
        effective_from=eff,
        approved_by=opt_str(f"{w}.approved_by", data.get("approved_by")),
        purpose=str(data.get("purpose") or "").strip(),
        measurement_plane=opt_str(f"{w}.measurement_plane", data.get("measurement_plane")),
        zen={
            k: opt_str(f"{w}.zen.{k}", zen.get(k))
            for k in ("software", "experiment", "export_file", "note")
        },
        console=opt_str(f"{w}.power_meter.console", pm.get("console")),
        sensor_model=opt_str(f"{w}.power_meter.sensor_model", pm.get("sensor_model")),
        sensor_serial=opt_str(f"{w}.power_meter.sensor_serial", pm.get("sensor_serial")),
        meter=MeterSettings(
            range_mode=opt_str(f"{w}.power_meter.settings.range_mode", st.get("range_mode")),
            attenuation_db=opt_float(
                f"{w}.power_meter.settings.attenuation_db", st.get("attenuation_db")
            ),
            unit=opt_str(f"{w}.power_meter.settings.unit", st.get("unit")),
            sample_interval_ms=opt_float(
                f"{w}.power_meter.settings.sample_interval_ms", st.get("sample_interval_ms")
            ),
        ),
        duration_s=opt_float(f"{w}.capture.duration_s", cap.get("duration_s")),
        min_samples=ms,
        warmup_s=warmup,
        lasers=tuple(lasers),
        steps=_text_list(f"{w}.steps", data.get("steps")),
        record_columns=_text_list(f"{w}.record_columns", data.get("record_columns"))
        or ("Laser", "File name", "Start time", "Power shown (with unit)", "Initials", "Notes"),
        open_items=_text_list(f"{w}.open_items", data.get("open_items")),
    )


def load_method(path: Path) -> Method:
    """Load and validate one method file."""
    data, sha = read_yaml(path)
    return parse_method(data, source=str(path), sha256=sha)


def load_methods(config_dir: Path) -> dict[str, Method]:
    """All methods in ``config_dir/methods``, by id (one current revision per id)."""
    out: dict[str, Method] = {}
    for path in sorted((config_dir / "methods").glob("*.y*ml")):
        m = load_method(path)
        if m.id in out:
            raise ConfigError(
                f"method id {m.id!r} is defined twice: {out[m.id].source} and {m.source}"
            )
        out[m.id] = m
    return out
