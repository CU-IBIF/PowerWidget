"""The automation configuration, ``config/automation.yaml`` (AUT-01 … AUT-06).

Paths (database, output root, backup folder) come from ``settings.yaml``;
this file says what to watch and when to run. Example::

    version: 1
    watch:
      - folder: //server/power/lsm980     # relative paths: to the folder holding config/
        instrument: lsm980                # or leave out: then `assign`, then file content
        patterns: ["*.csv"]
        recursive: true
        settle_seconds: 120               # a file must be unchanged this long
      - folder: //server/power/incoming
        assign:                           # by file or folder name (first match wins)
          - { pattern: "*lsm980*", instrument: lsm980 }
    schedule:
      ingest: every 15 minutes
      session_reports: true               # issue a report for every new or changed session
      trend_report: weekly monday 07:30
      trend_days: 365                     # period of the scheduled trend report
      backup: daily 02:00
      low_priority: true
    backup:
      keep: 30                            # newest backups kept

A file in a watch folder without ``instrument`` or a matching ``assign``
pattern is assigned by content: the sensor serial number in the file must
match the ``power_meter.sensor_serial`` of exactly one instrument profile.
Schedule words are those of :mod:`powerwidget.automation.schedule`.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from powerwidget.automation.schedule import Schedule, ScheduleError, parse_schedule
from powerwidget.config_files import check_keys
from powerwidget.errors import ConfigError
from powerwidget.settings import Config


@dataclass(frozen=True)
class Assign:
    """A file-name pattern that names the instrument."""

    pattern: str
    instrument: str


@dataclass(frozen=True)
class WatchFolder:
    """A folder scanned for new files (AUT-01)."""

    folder: Path
    instrument: str | None = None
    method: str | None = None
    patterns: tuple[str, ...] = ("*.csv",)
    recursive: bool = True
    settle_seconds: float = 120.0
    assign: tuple[Assign, ...] = ()


@dataclass(frozen=True)
class Automation:
    """A validated automation configuration."""

    watch: tuple[WatchFolder, ...] = ()
    ingest: Schedule = field(default_factory=lambda: parse_schedule("every 15 minutes"))
    session_reports: bool = True
    trend_report: Schedule = field(default_factory=lambda: parse_schedule("weekly monday 07:30"))
    trend_days: int = 365
    backup: Schedule = field(default_factory=lambda: parse_schedule("daily 02:00"))
    backup_keep: int = 30
    low_priority: bool = True
    source: str = "defaults"
    sha256: str = ""

    def schedule(self, job: str) -> Schedule:
        """The schedule of a job."""
        return {"ingest": self.ingest, "trend_report": self.trend_report, "backup": self.backup}[
            job
        ]


def _schedule(where: str, value: Any, default: str) -> Schedule:
    try:
        return parse_schedule(default if value is None else str(value))
    except ScheduleError as exc:
        raise ConfigError(f"{where}: {exc}") from None


def _bool(where: str, value: Any, default: bool) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ConfigError(f"{where}: must be true or false")
    return value


def _positive(where: str, value: Any, default: float) -> float:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int | float) or value < 0:
        raise ConfigError(f"{where}: must be a number of 0 or more")
    return float(value)


def parse_automation(data: dict[str, Any], *, source: str, base: Path, cfg: Config) -> Automation:
    """Validate the automation file's content (AUT-04)."""
    check_keys(source, data, {"version", "watch", "schedule", "backup"}, {"version"})
    if data["version"] != 1:
        raise ConfigError(f"{source}.version: only version 1 is supported")
    watches = []
    for i, w in enumerate(data.get("watch") or []):
        where = f"{source}.watch[{i}]"
        if not isinstance(w, dict):
            raise ConfigError(f"{where}: expected a table with a folder")
        check_keys(
            where,
            w,
            {
                "folder",
                "instrument",
                "method",
                "patterns",
                "recursive",
                "settle_seconds",
                "assign",
            },
            {"folder"},
        )
        inst = w.get("instrument")
        if inst is not None and inst not in cfg.profiles:
            raise ConfigError(f"{where}.instrument: unknown instrument {inst!r}")
        if w.get("method") is not None and cfg.method(w["method"]) is None:
            raise ConfigError(f"{where}.method: unknown method {w['method']!r}")
        assign = []
        for j, a in enumerate(w.get("assign") or []):
            if not isinstance(a, dict) or set(a) != {"pattern", "instrument"}:
                raise ConfigError(f"{where}.assign[{j}]: needs pattern and instrument")
            if a["instrument"] not in cfg.profiles:
                raise ConfigError(
                    f"{where}.assign[{j}].instrument: unknown instrument {a['instrument']!r}"
                )
            assign.append(Assign(str(a["pattern"]), str(a["instrument"])))
        patterns = w.get("patterns") or ["*.csv"]
        if not isinstance(patterns, list) or not all(isinstance(p, str) for p in patterns):
            raise ConfigError(f"{where}.patterns: must be a list of file patterns")
        folder = Path(str(w["folder"]))
        watches.append(
            WatchFolder(
                folder=folder if folder.is_absolute() or str(folder).startswith(("\\\\", "//"))
                else base / folder,
                instrument=inst,
                method=w.get("method"),
                patterns=tuple(patterns),
                recursive=_bool(f"{where}.recursive", w.get("recursive"), True),
                settle_seconds=_positive(f"{where}.settle_seconds", w.get("settle_seconds"), 120),
                assign=tuple(assign),
            )
        )  # fmt: skip
    sched = data.get("schedule") or {}
    check_keys(
        f"{source}.schedule",
        sched,
        {"ingest", "session_reports", "trend_report", "trend_days", "backup", "low_priority"},
        set(),
    )
    trend_days = sched.get("trend_days", 365)
    if isinstance(trend_days, bool) or not isinstance(trend_days, int) or trend_days < 1:
        raise ConfigError(f"{source}.schedule.trend_days: must be a whole number of days ≥ 1")
    backup = data.get("backup") or {}
    check_keys(f"{source}.backup", backup, {"keep"}, set())
    keep = backup.get("keep", 30)
    if isinstance(keep, bool) or not isinstance(keep, int) or keep < 1:
        raise ConfigError(f"{source}.backup.keep: must be a whole number ≥ 1")
    return Automation(
        watch=tuple(watches),
        ingest=_schedule(f"{source}.schedule.ingest", sched.get("ingest"), "every 15 minutes"),
        session_reports=_bool(
            f"{source}.schedule.session_reports", sched.get("session_reports"), True
        ),
        trend_report=_schedule(
            f"{source}.schedule.trend_report", sched.get("trend_report"), "weekly monday 07:30"
        ),
        trend_days=trend_days,
        backup=_schedule(f"{source}.schedule.backup", sched.get("backup"), "daily 02:00"),
        backup_keep=keep,
        low_priority=_bool(f"{source}.schedule.low_priority", sched.get("low_priority"), True),
        source=source,
    )


def load_automation(cfg: Config, path: Path | None = None) -> Automation:
    """Load ``automation.yaml`` from the configuration folder (defaults if it is missing)."""
    path = path or cfg.folder / "automation.yaml"
    if not path.exists():
        return Automation()
    raw = path.read_bytes()
    try:
        data = yaml.safe_load(raw) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: not valid YAML ({exc})") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: expected a table of keys at the top level")
    auto = parse_automation(data, source=str(path), base=cfg.folder.resolve().parent, cfg=cfg)
    from dataclasses import replace

    return replace(auto, sha256=hashlib.sha256(raw).hexdigest())
