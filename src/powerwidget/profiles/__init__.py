"""Instrument profiles: installed lasers, aliases, power meter, time zone (MDA-01, MDA-02).

A profile is a YAML file in ``config/instruments``. Instrument IDs follow
PSFWidget's profiles (MDA-06): the LSM 980 is ``lsm980`` in both tools.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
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
    nominal_mw: float | None = None  # nominal maximum output of the laser (MET-02)
    note: str | None = None
    targets: dict[str, tuple[float, float]] = field(default_factory=dict)
    """User-entered control limits per metric: ``metric → (mean, sd)`` (TRK-04)."""


@dataclass(frozen=True)
class PowerMeter:
    """The power meter and sensor expected on this instrument (MDA-03)."""

    console: str | None = None
    sensor_model: str | None = None
    sensor_serial: str | None = None
    calibration_date: date | None = None
    calibration_interval_months: float = 12.0


#: Metrics tracked on LJ charts by default (TRK-03).
DEFAULT_TRACKED = ("power_mw", "pct_of_spec", "cv_pct", "lin_r2", "lin_max_dev_pct")
#: Westgard rules evaluated by default (TRK-06).
DEFAULT_RULES = ("1_2s", "1_3s", "2_2s", "R_4s", "4_1s", "10_x")


@dataclass(frozen=True)
class Tracking:
    """How the instrument's metrics are tracked over time (TRK-03 … TRK-06, TRK-10, TRK-12)."""

    baseline_sessions: int = 20
    provisional: bool = True
    metrics: tuple[str, ...] = DEFAULT_TRACKED
    rules: dict[str, tuple[str, ...]] = field(default_factory=dict)
    trend_sessions: int = 10
    overdue_days: float = 30.0

    def rules_for(self, metric: str) -> tuple[str, ...]:
        """Westgard rules for one metric (the default set unless configured)."""
        return self.rules.get(metric, DEFAULT_RULES)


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
    method: str | None = None
    tracking: Tracking = field(default_factory=Tracking)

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
            "method", "tracking",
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
    check_keys(
        f"{w}.power_meter",
        pm,
        {
            "console", "sensor_model", "sensor_serial", "calibration_date",
            "calibration_interval_months",
        },
    )  # fmt: skip
    cal = pm.get("calibration_date")
    if cal is not None and not isinstance(cal, date):
        try:
            cal = date.fromisoformat(str(cal))
        except ValueError:
            raise ConfigError(
                f"{w}.power_meter.calibration_date: expected a date YYYY-MM-DD, found {cal!r}"
            ) from None
    cal_months = opt_float(
        f"{w}.power_meter.calibration_interval_months", pm.get("calibration_interval_months", 12)
    )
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
            {
                "id",
                "wavelength_nm",
                "aliases",
                "model",
                "spec_min_mw",
                "nominal_mw",
                "note",
                "targets",
            },
            {"id", "wavelength_nm"},
        )
        wl = opt_float(f"{lw}.wavelength_nm", item["wavelength_nm"])
        assert wl is not None
        aliases = item.get("aliases", [])
        if not isinstance(aliases, list):
            raise ConfigError(f"{lw}.aliases: expected a list")
        targets = _targets(f"{lw}.targets", item.get("targets") or {})
        lasers.append(
            Laser(
                id=str(item["id"]),
                wavelength_nm=wl,
                aliases=tuple(str(a) for a in aliases),
                model=opt_str(f"{lw}.model", item.get("model")),
                spec_min_mw=opt_float(f"{lw}.spec_min_mw", item.get("spec_min_mw")),
                nominal_mw=opt_float(f"{lw}.nominal_mw", item.get("nominal_mw")),
                note=opt_str(f"{lw}.note", item.get("note")),
                targets=targets,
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
            calibration_date=cal,
            calibration_interval_months=cal_months if cal_months is not None else 12.0,
        ),
        lasers=tuple(lasers),
        method=opt_str(f"{w}.method", data.get("method")),
        tracking=parse_tracking(f"{w}.tracking", data.get("tracking") or {}),
    )


def _targets(w: str, data: Any) -> dict[str, tuple[float, float]]:
    """``metric: {mean: x, sd: y}`` entries (TRK-04)."""
    from powerwidget.tracking.metrics import METRICS

    if not isinstance(data, dict):
        raise ConfigError(f"{w}: expected a table of metric: {{mean, sd}}")
    out = {}
    for metric, v in data.items():
        if metric not in METRICS:
            raise ConfigError(f"{w}: unknown metric {metric!r}")
        if not isinstance(v, dict):
            raise ConfigError(f"{w}.{metric}: expected {{mean: …, sd: …}}")
        check_keys(f"{w}.{metric}", v, {"mean", "sd"}, {"mean", "sd"})
        mean = opt_float(f"{w}.{metric}.mean", v["mean"])
        sd = opt_float(f"{w}.{metric}.sd", v["sd"])
        if mean is None or sd is None or sd <= 0:
            raise ConfigError(f"{w}.{metric}: mean and a positive sd are needed")
        out[metric] = (mean, sd)
    return out


def parse_tracking(w: str, data: Any) -> Tracking:
    """Validate the ``tracking`` table of a profile."""
    from powerwidget.tracking.metrics import METRICS
    from powerwidget.tracking.westgard import parse_rules

    if not isinstance(data, dict):
        raise ConfigError(f"{w}: expected a table")
    check_keys(
        w,
        data,
        {"baseline_sessions", "provisional", "metrics", "rules", "trend_sessions", "overdue_days"},
    )
    n = data.get("baseline_sessions", 20)
    if not isinstance(n, int) or isinstance(n, bool) or n < 5:
        raise ConfigError(f"{w}.baseline_sessions: a whole number of at least 5 (TRK-04)")
    provisional = data.get("provisional", True)
    if not isinstance(provisional, bool):
        raise ConfigError(f"{w}.provisional: true or false")
    metrics = data.get("metrics", list(DEFAULT_TRACKED))
    if not isinstance(metrics, list) or not metrics:
        raise ConfigError(f"{w}.metrics: give a list of metric names")
    for m in metrics:
        if m not in METRICS:
            raise ConfigError(f"{w}.metrics: unknown metric {m!r}; known: {sorted(METRICS)}")
    rules_raw = data.get("rules", {})
    if not isinstance(rules_raw, dict):
        raise ConfigError(f"{w}.rules: expected a table of metric: [rules]")
    rules: dict[str, tuple[str, ...]] = {}
    for metric, names in rules_raw.items():
        if metric not in METRICS:
            raise ConfigError(f"{w}.rules: unknown metric {metric!r}")
        if not isinstance(names, list):
            raise ConfigError(f"{w}.rules.{metric}: expected a list of rule names")
        try:
            rules[metric] = tuple(r.value for r in parse_rules(names))
        except ValueError as exc:
            raise ConfigError(f"{w}.rules.{metric}: {exc}") from None
    trend = data.get("trend_sessions", 10)
    if not isinstance(trend, int) or isinstance(trend, bool) or trend < 3:
        raise ConfigError(f"{w}.trend_sessions: a whole number of at least 3 (TRK-10)")
    overdue = opt_float(f"{w}.overdue_days", data.get("overdue_days", 30))
    if overdue is None or overdue <= 0:
        raise ConfigError(f"{w}.overdue_days: a positive number of days (TRK-12)")
    return Tracking(
        baseline_sessions=n,
        provisional=provisional,
        metrics=tuple(metrics),
        rules=rules,
        trend_sessions=trend,
        overdue_days=overdue,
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
