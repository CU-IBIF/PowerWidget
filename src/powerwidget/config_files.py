"""Helpers for loading YAML configuration files strictly (AUT-04)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import yaml

from powerwidget.errors import ConfigError


def read_yaml(path: Path) -> tuple[dict[str, Any], str]:
    """Return the YAML mapping in ``path`` and the file's SHA-256 (QA-03)."""
    raw = path.read_bytes()
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: not valid YAML ({exc})") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: expected a table of keys at the top level")
    return data, hashlib.sha256(raw).hexdigest()


def check_keys(
    where: str,
    data: dict[str, Any],
    allowed: set[str],
    required: frozenset[str] | set[str] = frozenset(),
) -> None:
    """Refuse unknown keys and report missing required ones, naming the key."""
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ConfigError(f"{where}: unknown key(s) {unknown}; allowed: {sorted(allowed)}")
    missing = sorted(set(required) - set(data))
    if missing:
        raise ConfigError(f"{where}: missing required key(s) {missing}")


def opt_float(where: str, value: Any) -> float | None:
    """A number or null."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ConfigError(f"{where}: expected a number, found {value!r}")
    return float(value)


def opt_str(where: str, value: Any) -> str | None:
    """A string or null; numbers are accepted and written as text (e.g. serials)."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, str | int | float):
        raise ConfigError(f"{where}: expected text, found {value!r}")
    return str(value)
