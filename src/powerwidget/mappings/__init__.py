"""Mappings: how a vendor's file layout maps onto the canonical fields (IMP-03).

A mapping is a YAML file (schema in ``docs/INPUT_FORMAT.md`` §2). Built-in
mappings ship in ``powerwidget/mappings/builtin``; a facility can add more in
``config/mappings``. Every mapping is identified by ``id`` and ``version``,
and its SHA-256 is recorded with every file it reads (QA-03).

Header metadata comes either from a **key-value block** above the table
(``header_block``) or from **positional fields** on one line
(``header_line``), as in the Thorlabs Optical Power Monitor export. Table
columns are named (when the table has a header row) or given by index.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from powerwidget.errors import ConfigError

#: Canonical session-level fields (INPUT_FORMAT §1). Others are allowed and
#: kept as metadata; these get type checks.
SESSION_FIELDS = {
    "microscope",
    "measured_at",
    "operator",
    "meter_model",
    "meter_serial",
    "sensor_model",
    "sensor_serial",
    "sensor_type",
    "meter_calibration_date",
    "meter_wavelength",
    "measurement_plane",
    "software",
    "software_version",
    "unit",
    "range_mode",
    "attenuation",
    "sample_interval",
    "temperature_unit",
    "laser",
    "set_point",
}

#: Canonical reading-level fields.
READING_FIELDS = {
    "laser",
    "set_point",
    "power",
    "unit",
    "timestamp",
    "elapsed",
    "meter_wavelength",
    "status",
    "repeat",
    "sensor_temperature",
}

FIELD_TYPES = {"text", "number", "quantity", "datetime", "date"}
TRANSFORMS = {"trim", "upper", "lower"}


@dataclass(frozen=True)
class FieldSpec:
    """Where one canonical field is found and how it is parsed."""

    name: str
    type: str = "text"
    index: int | None = None
    key: str | None = None
    column: str | None = None
    fixed: str | None = None
    unit: str | None = None
    missing: tuple[str, ...] = ()
    transform: tuple[str, ...] = ()
    required: bool = False


@dataclass(frozen=True)
class Mapping:
    """A validated mapping."""

    id: str
    version: int
    description: str
    source: str
    sha256: str
    encodings: tuple[str, ...]
    delimiter: str  # "auto" sniffs , ; or tab from the table's first line
    decimal: str
    signature_columns: tuple[str, ...]
    signature_lines: tuple[tuple[int, re.Pattern[str]], ...]
    header_line: int | None
    header_line_fields: tuple[FieldSpec, ...]
    header_block_until: re.Pattern[str] | None
    header_block_separator: str
    header_block_fields: tuple[FieldSpec, ...]
    datetime_formats: tuple[str, ...]
    timezone: str | None
    table_start_line: int | None
    table_header_row: bool
    units_line: int | None
    table_fields: tuple[FieldSpec, ...]
    laser_from: str | None
    zero_set_point: float | None
    zero_subtract: bool

    def table_field(self, name: str) -> FieldSpec | None:
        """The table field called ``name``, if mapped."""
        return next((f for f in self.table_fields if f.name == name), None)

    def matches(self, lines: list[str], table_header: list[str] | None) -> bool:
        """Whether a file's first lines fit this mapping's signature."""
        for number, pattern in self.signature_lines:
            if number > len(lines) or not pattern.search(lines[number - 1]):
                return False
        if self.signature_columns:
            if table_header is None:
                return False
            names = {h.strip() for h in table_header}
            if not set(self.signature_columns) <= names:
                return False
        return True


def _check_keys(where: str, data: dict[str, Any], allowed: set[str]) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ConfigError(f"{where}: unknown key(s) {unknown}; allowed: {sorted(allowed)}")


def _as_dict(where: str, value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{where}: expected a table of keys, found {type(value).__name__}")
    return value


def _field(where: str, name: str, spec: Any, *, kind: str) -> FieldSpec:
    """Parse one field spec. ``kind`` is 'line', 'block', or 'table'."""
    if isinstance(spec, int) and not isinstance(spec, bool) and kind in {"line", "table"}:
        spec = {"index": spec}
    spec = _as_dict(f"{where}.{name}", spec)
    allowed = {"type", "unit", "missing", "transform", "fixed"}
    allowed |= {"index"} if kind == "line" else set()
    allowed |= {"key"} if kind == "block" else set()
    allowed |= {"index", "column", "key"} if kind == "table" else set()
    _check_keys(f"{where}.{name}", spec, allowed)
    ftype = spec.get("type", "text")
    if ftype not in FIELD_TYPES:
        raise ConfigError(f"{where}.{name}.type: {ftype!r} is not one of {sorted(FIELD_TYPES)}")
    transform = tuple(spec.get("transform", ()))
    if not set(transform) <= TRANSFORMS:
        raise ConfigError(f"{where}.{name}.transform: allowed {sorted(TRANSFORMS)}")
    missing = spec.get("missing", ())
    missing = (missing,) if isinstance(missing, str) else tuple(str(m) for m in missing)
    fixed = spec.get("fixed")
    index = spec.get("index")
    if index is not None and (not isinstance(index, int) or isinstance(index, bool) or index < 0):
        raise ConfigError(f"{where}.{name}.index: must be a whole number ≥ 0")
    key = spec.get("key")
    required = False
    if kind == "table":
        # In a table, ``key: true`` marks a field every row must have (INPUT_FORMAT §2).
        if key is not None and not isinstance(key, bool):
            raise ConfigError(f"{where}.{name}.key: must be true or false in a table")
        required, key = bool(key), None
        column = spec.get("column")
        if fixed is None and (column is None) == (index is None):
            raise ConfigError(f"{where}.{name}: give exactly one of 'column', 'index', or 'fixed'")
    else:
        column = None
        if kind == "block" and fixed is None and not isinstance(key, str):
            raise ConfigError(f"{where}.{name}: 'key' (the header name) is required")
        if kind == "line" and fixed is None and index is None:
            raise ConfigError(
                f"{where}.{name}: 'index' (0-based position on the line) is required"
            )
    return FieldSpec(
        name=name,
        type=ftype,
        index=index,
        key=key,
        column=column,
        fixed=None if fixed is None else str(fixed),
        unit=spec.get("unit"),
        missing=missing,
        transform=transform,
        required=required,
    )


def _regex(where: str, text: Any) -> re.Pattern[str]:
    try:
        return re.compile(str(text))
    except re.error as exc:
        raise ConfigError(f"{where}: invalid regular expression ({exc})") from None


def parse_mapping(data: Any, *, source: str, sha256: str) -> Mapping:
    """Validate a mapping read from YAML (unknown keys and wrong types are errors)."""
    where = source
    data = _as_dict(where, data)
    _check_keys(
        where,
        data,
        {
            "version", "id", "description", "encodings", "delimiter", "decimal", "signature",
            "header_line", "header_block", "datetime_formats", "timezone", "table", "laser_from",
            "zero_reading",
        },
    )  # fmt: skip
    for req in ("version", "id", "table"):
        if req not in data:
            raise ConfigError(f"{where}: missing required key {req!r}")
    if not isinstance(data["version"], int) or isinstance(data["version"], bool):
        raise ConfigError(f"{where}.version: must be a whole number")
    if not isinstance(data["id"], str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", data["id"]):
        raise ConfigError(f"{where}.id: use letters, digits, '_', '-', '.'")

    sig = _as_dict(f"{where}.signature", data.get("signature", {}))
    _check_keys(f"{where}.signature", sig, {"columns", "lines"})
    sig_lines = tuple(
        (int(k), _regex(f"{where}.signature.lines.{k}", v))
        for k, v in _as_dict(f"{where}.signature.lines", sig.get("lines", {})).items()
    )
    sig_cols = tuple(str(c) for c in sig.get("columns", ()))
    if not sig_lines and not sig_cols:
        raise ConfigError(f"{where}.signature: give 'columns' and/or 'lines' to recognise files")

    hl = _as_dict(f"{where}.header_line", data.get("header_line", {}))
    _check_keys(f"{where}.header_line", hl, {"line", "fields"})
    hl_fields = tuple(
        _field(f"{where}.header_line.fields", k, v, kind="line")
        for k, v in _as_dict(f"{where}.header_line.fields", hl.get("fields", {})).items()
    )
    if hl_fields and "line" not in hl:
        raise ConfigError(f"{where}.header_line: 'line' (1-based) is required")

    hb = _as_dict(f"{where}.header_block", data.get("header_block", {}))
    _check_keys(f"{where}.header_block", hb, {"until_line_matching", "separator", "fields"})
    hb_fields = tuple(
        _field(f"{where}.header_block.fields", k, v, kind="block")
        for k, v in _as_dict(f"{where}.header_block.fields", hb.get("fields", {})).items()
    )
    until = hb.get("until_line_matching")
    if hb and until is None:
        raise ConfigError(f"{where}.header_block: 'until_line_matching' is required")

    tb = _as_dict(f"{where}.table", data["table"])
    _check_keys(f"{where}.table", tb, {"start_line", "header_row", "units_line", "fields"})
    t_fields = tuple(
        _field(f"{where}.table.fields", k, v, kind="table")
        for k, v in _as_dict(f"{where}.table.fields", tb.get("fields", {})).items()
    )
    names = {f.name for f in t_fields}
    if "power" not in names:
        raise ConfigError(f"{where}.table.fields: 'power' must be mapped")
    unknown = sorted(names - READING_FIELDS)
    if unknown:
        raise ConfigError(
            f"{where}.table.fields: unknown field(s) {unknown}; allowed {sorted(READING_FIELDS)}"
        )
    header_row = bool(tb.get("header_row", True))
    if not header_row and any(f.column for f in t_fields):
        raise ConfigError(f"{where}.table: 'column' needs header_row: true; use 'index'")

    laser_from = data.get("laser_from")
    if laser_from is not None and laser_from not in {f.name for f in (*hl_fields, *hb_fields)}:
        raise ConfigError(f"{where}.laser_from: {laser_from!r} is not a header field")
    if (
        laser_from is None
        and "laser" not in names
        and "laser" not in {f.name for f in (*hl_fields, *hb_fields)}
    ):
        raise ConfigError(f"{where}: map 'laser' in the table or header, or set 'laser_from'")

    zr = _as_dict(f"{where}.zero_reading", data.get("zero_reading", {}))
    _check_keys(f"{where}.zero_reading", zr, {"set_point", "subtract"})

    encodings = data.get("encodings", ["utf-8-sig", "cp1252"])
    encodings = [encodings] if isinstance(encodings, str) else list(encodings)
    for enc in encodings:
        try:
            "".encode(enc)
        except LookupError:
            raise ConfigError(f"{where}.encodings: unknown encoding {enc!r}") from None
    decimal = str(data.get("decimal", "."))
    if decimal not in {".", ","}:
        raise ConfigError(f"{where}.decimal: must be '.' or ','")
    delimiter = str(data.get("delimiter", "auto"))
    if delimiter not in {"auto", ",", ";", "\t"}:
        raise ConfigError(f"{where}.delimiter: must be 'auto', ',', ';' or a tab")

    return Mapping(
        id=data["id"],
        version=data["version"],
        description=str(data.get("description", "")),
        source=source,
        sha256=sha256,
        encodings=tuple(encodings),
        delimiter=delimiter,
        decimal=decimal,
        signature_columns=sig_cols,
        signature_lines=sig_lines,
        header_line=hl.get("line"),
        header_line_fields=hl_fields,
        header_block_until=None if until is None else _regex(f"{where}.header_block", until),
        header_block_separator=str(hb.get("separator", ":")),
        header_block_fields=hb_fields,
        datetime_formats=tuple(data.get("datetime_formats", ("%Y-%m-%d %H:%M:%S",))),
        timezone=data.get("timezone"),
        table_start_line=tb.get("start_line"),
        table_header_row=header_row,
        units_line=tb.get("units_line"),
        table_fields=t_fields,
        laser_from=laser_from,
        zero_set_point=None if "set_point" not in zr else float(zr["set_point"]),
        zero_subtract=bool(zr.get("subtract", False)),
    )


def load_mapping(path: Path) -> Mapping:
    """Load and validate one mapping file."""
    raw = path.read_bytes()
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: not valid YAML ({exc})") from None
    return parse_mapping(data, source=str(path), sha256=hashlib.sha256(raw).hexdigest())


def builtin_mappings() -> list[Mapping]:
    """The mappings shipped with PowerWidget."""
    out = []
    for entry in sorted(
        resources.files("powerwidget.mappings").joinpath("builtin").iterdir(), key=str
    ):
        if entry.name.endswith((".yaml", ".yml")):
            raw = entry.read_bytes()
            data = yaml.safe_load(raw)
            out.append(
                parse_mapping(
                    data, source=f"builtin:{entry.name}", sha256=hashlib.sha256(raw).hexdigest()
                )
            )
    return out


def load_mappings(config_dir: Path | None) -> dict[str, Mapping]:
    """Built-in mappings plus those in ``config_dir/mappings``; ids must be unique."""
    found: dict[str, Mapping] = {}
    extra: list[Mapping] = []
    if config_dir is not None and (config_dir / "mappings").is_dir():
        extra = [load_mapping(p) for p in sorted((config_dir / "mappings").glob("*.y*ml"))]
    for m in (*builtin_mappings(), *extra):
        if m.id in found:
            raise ConfigError(
                f"mapping id {m.id!r} is defined twice: {found[m.id].source} and {m.source}"
            )
        found[m.id] = m
    return found
