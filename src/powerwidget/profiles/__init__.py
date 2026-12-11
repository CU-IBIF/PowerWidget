"""Instrument profiles: installed lasers, aliases, power meter, time zone (MDA-01, MDA-02).

A profile is a YAML file in ``config/instruments``. Instrument IDs follow
PSFWidget's profiles (MDA-06): the LSM 980 is ``lsm980`` in both tools.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from powerwidget.config_files import check_keys, opt_float, opt_str, read_yaml
from powerwidget.errors import ConfigError
from powerwidget.io.values import zone


@dataclass(frozen=True)
class Laser:
    """One installed laser line."""

    id: str
    wavelength_nm: float
    aliases: tuple[str, ...] = ()
    model: str | None = None
    spec_min_mw: float | None = None  # specified minimum power at the measurement plane
    note: str | None = None


@dataclass(frozen=True)
class PowerMeter:
    """The power meter and sensor expected on this instrument (MDA-03)."""

    console: str | None = None
    sensor_model: str | None = None
    sensor_serial: str | None = None


@dataclass(frozen=True)
class Profile:
    """A validated instrument profile."""

    id: str
    name: str
    version: int
    source: str
    sha256: str
    timezone: str | None
    mapping: str | None
    psfwidget_profile: str | None
    wavelength_tolerance_nm: float
    session_gap_minutes: float
    power_meter: PowerMeter
    lasers: tuple[Laser, ...]

    def match_laser(self, label: str) -> Laser:
        """Map a laser name or wavelength from a file to a profile laser (MDA-02).

        Exact ids and aliases (ignoring case and spaces) come first; otherwise
        a number is matched to the nearest laser wavelength within the
        tolerance. No match, or two lasers equally near, raises ``KeyError``.
        """
        key = "".join(label.split()).lower()
        for laser in self.lasers:
            names = (laser.id, *laser.aliases)
            if key in {"".join(n.split()).lower() for n in names}:
                return laser
        try:
            nm = float(key.removesuffix("nm"))
        except ValueError:
            raise KeyError(f"laser {label!r} is not in profile {self.id!r}") from None
        near = sorted(
            (abs(laser.wavelength_nm - nm), laser.id, laser)
            for laser in self.lasers
            if abs(laser.wavelength_nm - nm) <= self.wavelength_tolerance_nm
        )
        if not near:
            raise KeyError(
                f"no laser of {self.id!r} within {self.wavelength_tolerance_nm:g} nm of {nm:g} nm"
            )
        if len(near) > 1 and near[0][0] == near[1][0]:
            raise KeyError(f"{nm:g} nm is equally near lasers {near[0][1]!r} and {near[1][1]!r}")
        return near[0][2]

    def laser(self, laser_id: str) -> Laser:
        """The laser with this id."""
        for laser in self.lasers:
            if laser.id == laser_id:
                return laser
        raise KeyError(f"laser {laser_id!r} is not in profile {self.id!r}")


def parse_profile(data: dict[str, Any], *, source: str, sha256: str) -> Profile:
    """Validate a profile read from YAML."""
    w = source
    check_keys(
        w,
        data,
        {
            "version", "id", "name", "timezone", "mapping", "psfwidget_profile",
            "wavelength_tolerance_nm", "session_gap_minutes", "power_meter", "lasers",
        },
        {"version", "id", "lasers"},
    )  # fmt: skip
    if not isinstance(data["version"], int):
        raise ConfigError(f"{w}.version: must be a whole number")
    tz = opt_str(f"{w}.timezone", data.get("timezone"))
    if tz is not None:
        zone(tz)
    pm = data.get("power_meter") or {}
    if not isinstance(pm, dict):
        raise ConfigError(f"{w}.power_meter: expected a table")
    check_keys(f"{w}.power_meter", pm, {"console", "sensor_model", "sensor_serial"})
    lasers_raw = data["lasers"]
    if not isinstance(lasers_raw, list) or not lasers_raw:
        raise ConfigError(f"{w}.lasers: give a list of lasers")
    lasers = []
    for i, item in enumerate(lasers_raw):
        lw = f"{w}.lasers[{i}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{lw}: expected a table")
        check_keys(
            lw,
            item,
            {"id", "wavelength_nm", "aliases", "model", "spec_min_mw", "note"},
            {"id", "wavelength_nm"},
        )
        wl = opt_float(f"{lw}.wavelength_nm", item["wavelength_nm"])
        assert wl is not None
        aliases = item.get("aliases", [])
        if not isinstance(aliases, list):
            raise ConfigError(f"{lw}.aliases: expected a list")
        lasers.append(
            Laser(
                id=str(item["id"]),
                wavelength_nm=wl,
                aliases=tuple(str(a) for a in aliases),
                model=opt_str(f"{lw}.model", item.get("model")),
                spec_min_mw=opt_float(f"{lw}.spec_min_mw", item.get("spec_min_mw")),
                note=opt_str(f"{lw}.note", item.get("note")),
            )
        )
    ids = [laser.id for laser in lasers]
    if len(set(ids)) != len(ids):
        raise ConfigError(f"{w}.lasers: duplicate laser id")
    tol = opt_float(f"{w}.wavelength_tolerance_nm", data.get("wavelength_tolerance_nm", 5))
    gap = opt_float(f"{w}.session_gap_minutes", data.get("session_gap_minutes", 60))
    assert tol is not None
    assert gap is not None
    return Profile(
        id=str(data["id"]),
        name=str(data.get("name", data["id"])),
        version=data["version"],
        source=source,
        sha256=sha256,
        timezone=tz,
        mapping=opt_str(f"{w}.mapping", data.get("mapping")),
        psfwidget_profile=opt_str(f"{w}.psfwidget_profile", data.get("psfwidget_profile")),
        wavelength_tolerance_nm=tol,
        session_gap_minutes=gap,
        power_meter=PowerMeter(
            console=opt_str(f"{w}.power_meter.console", pm.get("console")),
            sensor_model=opt_str(f"{w}.power_meter.sensor_model", pm.get("sensor_model")),
            sensor_serial=opt_str(f"{w}.power_meter.sensor_serial", pm.get("sensor_serial")),
        ),
        lasers=tuple(lasers),
    )


def load_profile(path: Path) -> Profile:
    """Load and validate one profile file."""
    data, sha = read_yaml(path)
    return parse_profile(data, source=str(path), sha256=sha)


def load_profiles(config_dir: Path) -> dict[str, Profile]:
    """All profiles in ``config_dir/instruments``, by id."""
    out: dict[str, Profile] = {}
    for path in sorted((config_dir / "instruments").glob("*.y*ml")):
        p = load_profile(path)
        if p.id in out:
            raise ConfigError(
                f"instrument id {p.id!r} is defined twice: {out[p.id].source} and {p.source}"
            )
        out[p.id] = p
    return out
