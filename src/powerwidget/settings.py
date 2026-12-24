"""Facility settings and the configuration bundle (AUT-04, REP-05, REP-09, NFR-10).

``config/settings.yaml`` holds where the database, archive, and outputs go,
the plausibility limits used when validating files (IMP-08), the noise floor
(MET-06), file-name templates (REP-05), and report branding (REP-09).
Relative paths are resolved against the folder that contains ``config/``
(the installation folder), so the app finds its data wherever it is started.
Every key is optional; a missing file means the defaults.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from powerwidget.config_files import check_keys, opt_float, opt_str, read_yaml
from powerwidget.errors import ConfigError
from powerwidget.mappings import Mapping, load_mappings
from powerwidget.methods import Method, load_methods
from powerwidget.profiles import Profile, load_profiles
from powerwidget.report.paths import TemplateError, check_template

DEFAULT_TEMPLATES = {
    "session_report": "{instrument}/{yyyy}/{date}_{hhmm}_power_session",
    "trend_report": "{instrument}/trends/{date}_power_trend",
    "export": "{instrument}/exports/{date}_power_export",
}


@dataclass(frozen=True)
class Branding:
    """Facility branding on every report (REP-09)."""

    facility: str = ""
    logo: Path | None = None
    footer: str = ""


@dataclass(frozen=True)
class Settings:
    """Validated facility settings."""

    database: Path
    archive: bool
    output_root: Path
    backup_dir: Path
    noise_floor_mw: float = 0.001
    max_power_mw: float = 5000.0
    templates: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_TEMPLATES))
    branding: Branding = field(default_factory=Branding)
    source: str = "(defaults)"
    sha256: str = ""

    def analysis(self) -> dict[str, Any]:
        """The settings that change computed results, as stored with each computation."""
        return {"noise_floor_mw": self.noise_floor_mw, "max_power_mw": self.max_power_mw}

    @staticmethod
    def hash_of(analysis: dict[str, Any]) -> str:
        """SHA-256 of analysis settings in canonical JSON (QA-03)."""
        text = json.dumps(analysis, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(text.encode()).hexdigest()

    def describe(self) -> dict[str, str]:
        """Printable summary."""
        d = asdict(self)
        return {k: str(v) for k, v in d.items() if k not in ("templates", "branding")}


def _path(base: Path, value: Any, where: str, default: str) -> Path:
    text = opt_str(where, value) or default
    p = Path(text).expanduser()
    return p if p.is_absolute() else (base / p)


def parse_settings(data: dict[str, Any], *, base: Path, source: str, sha256: str) -> Settings:
    """Validate ``settings.yaml``."""
    w = source
    check_keys(
        w,
        data,
        {
            "version", "database", "archive", "output_root", "backup_dir", "noise_floor_mw",
            "max_power_mw", "templates", "branding",
        },
    )  # fmt: skip
    if data.get("version", 1) != 1:
        raise ConfigError(f"{w}.version: only version 1 is supported")
    archive = data.get("archive", True)
    if not isinstance(archive, bool):
        raise ConfigError(f"{w}.archive: true or false")
    floor = opt_float(f"{w}.noise_floor_mw", data.get("noise_floor_mw", 0.001))
    pmax = opt_float(f"{w}.max_power_mw", data.get("max_power_mw", 5000))
    if floor is None or floor < 0:
        raise ConfigError(f"{w}.noise_floor_mw: a number ≥ 0")
    if pmax is None or pmax <= 0:
        raise ConfigError(f"{w}.max_power_mw: a positive number")
    templates = dict(DEFAULT_TEMPLATES)
    raw_t = data.get("templates") or {}
    if not isinstance(raw_t, dict):
        raise ConfigError(f"{w}.templates: expected a table")
    check_keys(f"{w}.templates", raw_t, set(DEFAULT_TEMPLATES))
    for k, v in raw_t.items():
        text = opt_str(f"{w}.templates.{k}", v) or ""
        try:
            check_template(text)
        except TemplateError as exc:
            raise ConfigError(f"{w}.templates.{k}: {exc}") from None
        templates[k] = text
    raw_b = data.get("branding") or {}
    if not isinstance(raw_b, dict):
        raise ConfigError(f"{w}.branding: expected a table")
    check_keys(f"{w}.branding", raw_b, {"facility", "logo", "footer"})
    logo = opt_str(f"{w}.branding.logo", raw_b.get("logo"))
    logo_path = None
    if logo:
        logo_path = Path(logo) if Path(logo).is_absolute() else base / logo
        if not logo_path.is_file():
            raise ConfigError(f"{w}.branding.logo: {logo_path} not found")
    return Settings(
        database=_path(base, data.get("database"), f"{w}.database", "data/powerwidget.sqlite"),
        archive=archive,
        output_root=_path(base, data.get("output_root"), f"{w}.output_root", "output"),
        backup_dir=_path(base, data.get("backup_dir"), f"{w}.backup_dir", "backups"),
        noise_floor_mw=floor,
        max_power_mw=pmax,
        templates=templates,
        branding=Branding(
            facility=opt_str(f"{w}.branding.facility", raw_b.get("facility")) or "",
            logo=logo_path,
            footer=opt_str(f"{w}.branding.footer", raw_b.get("footer")) or "",
        ),
        source=source,
        sha256=sha256,
    )


def load_settings(config_dir: Path) -> Settings:
    """Load ``settings.yaml`` from ``config_dir`` (defaults when absent)."""
    base = config_dir.resolve().parent
    path = config_dir / "settings.yaml"
    if not path.is_file():
        return parse_settings({}, base=base, source="(defaults)", sha256="")
    data, sha = read_yaml(path)
    return parse_settings(data, base=base, source=str(path), sha256=sha)


@dataclass(frozen=True)
class Config:
    """Everything loaded from a configuration folder."""

    folder: Path
    settings: Settings
    mappings: dict[str, Mapping]
    profiles: dict[str, Profile]
    methods: dict[str, Method]

    def profile(self, instrument: str) -> Profile:
        """The profile of an instrument, or a clear error."""
        if instrument not in self.profiles:
            raise ConfigError(
                f"unknown instrument {instrument!r}; profiles in "
                f"{self.folder / 'instruments'}: {sorted(self.profiles) or 'none'}"
            )
        return self.profiles[instrument]

    def method(self, method_id: str | None) -> Method | None:
        """A method by id (``None`` passes through), or a clear error."""
        if method_id is None:
            return None
        if method_id not in self.methods:
            raise ConfigError(
                f"unknown method {method_id!r}; methods in "
                f"{self.folder / 'methods'}: {sorted(self.methods) or 'none'}"
            )
        return self.methods[method_id]

    def problems(self) -> list[str]:
        """Cross-reference problems between profiles, mappings, and methods."""
        out = []
        for p in self.profiles.values():
            if p.mapping and p.mapping not in self.mappings:
                out.append(f"{p.source}: mapping {p.mapping!r} not found")
            if p.method and p.method not in self.methods:
                out.append(f"{p.source}: method {p.method!r} not found")
            elif p.method and self.methods[p.method].instrument != p.id:
                out.append(f"{p.source}: method {p.method!r} is for another instrument")
        for m in self.methods.values():
            prof = self.profiles.get(m.instrument)
            if prof is None:
                out.append(f"{m.source}: instrument {m.instrument!r} has no profile")
                continue
            for step in m.lasers:
                try:
                    prof.laser(step.laser)
                except KeyError:
                    out.append(f"{m.source}: laser {step.laser!r} is not in profile {prof.id}")
        return out


def load_config(config_dir: Path) -> Config:
    """Load and validate a configuration folder."""
    if not config_dir.is_dir():
        raise ConfigError(f"{config_dir}: configuration folder not found")
    return Config(
        folder=config_dir,
        settings=load_settings(config_dir),
        mappings=load_mappings(config_dir),
        profiles=load_profiles(config_dir),
        methods=load_methods(config_dir),
    )


def default_config_dir(explicit: str | Path | None = None) -> Path:
    """The configuration folder to use.

    In order: ``explicit`` (``--config``), ``$POWERWIDGET_CONFIG``, and then,
    for the packaged application, ``config/`` next to the program (created
    from the shipped ``config.default/`` on first run, so an upgrade never
    overwrites the facility's settings), else ``./config``.
    """
    if explicit:
        return Path(explicit)
    env = os.environ.get("POWERWIDGET_CONFIG")
    if env:
        return Path(env)
    if getattr(sys, "frozen", False):
        home = Path(sys.executable).resolve().parent
        folder = home / "config"
        shipped = home / "config.default"
        if not folder.exists() and shipped.is_dir():
            shutil.copytree(shipped, folder)
        return folder
    return Path("config")
