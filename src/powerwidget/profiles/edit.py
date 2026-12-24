"""Edit an instrument profile as a new version (UI-01 Instruments page, QA-03).

The edited profile is validated before anything is written. The previous
file is kept unchanged in ``config/instruments/history`` as
``<id>.v<version>.yaml``, and the new file gets the next version number, so
results computed with the old profile still point to a file with their
recorded SHA-256. YAML comments in the edited file are not kept; the old
file keeps them.
"""

from __future__ import annotations

import copy
import hashlib
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from powerwidget.config_files import read_yaml
from powerwidget.errors import ConfigError
from powerwidget.profiles import Profile, parse_profile


def history_dir(profile_path: Path) -> Path:
    """Folder that keeps the earlier versions of profiles."""
    return profile_path.parent / "history"


def edited(data: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of ``data`` with ``changes`` applied.

    ``changes`` keys are top-level keys, ``power_meter.<key>``, or
    ``lasers.<id>.<key>``.
    """
    out = copy.deepcopy(data)
    for key, value in changes.items():
        parts = key.split(".")
        if parts[0] == "lasers" and len(parts) == 3:
            laser = next((x for x in out["lasers"] if str(x.get("id")) == parts[1]), None)
            if laser is None:
                raise ConfigError(f"laser {parts[1]!r} is not in the profile")
            laser[parts[2]] = value
        elif parts[0] == "power_meter" and len(parts) == 2:
            out.setdefault("power_meter", {})[parts[1]] = value
        elif len(parts) == 1:
            out[key] = value
        else:
            raise ConfigError(f"cannot edit {key!r}")
    return out


def update_profile(
    path: Path, changes: dict[str, Any], actor: str, note: str = ""
) -> tuple[Profile, Path]:
    """Write ``changes`` to the profile at ``path`` as its next version.

    Returns the new profile and where the previous version was kept.

    Raises
    ------
    ConfigError
        If the edited profile is not valid; nothing is written then.
    """
    data, _ = read_yaml(path)
    old_version = data.get("version")
    new = edited(data, changes)
    if new == data:
        raise ConfigError("nothing changed")
    new["version"] = int(old_version) + 1 if isinstance(old_version, int) else 1
    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    header = (
        f"# Version {new['version']}, edited in PowerWidget by {actor} on {stamp}.\n"
        + (f"# Reason: {note}\n" if note else "")
        + f"# Version {old_version} is kept in history/{path.stem}.v{old_version}{path.suffix}.\n"
    )
    text = header + yaml.safe_dump(new, sort_keys=False, allow_unicode=True)
    parse_profile(yaml.safe_load(text), source=str(path), sha256="")  # validate first
    keep = history_dir(path) / f"{path.stem}.v{old_version}{path.suffix}"
    keep.parent.mkdir(parents=True, exist_ok=True)
    if keep.exists():
        raise ConfigError(f"{keep} already exists; the profile history is not consistent")
    shutil.copy2(path, keep)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    raw = path.read_bytes()
    return parse_profile(
        yaml.safe_load(raw), source=str(path), sha256=hashlib.sha256(raw).hexdigest()
    ), keep
