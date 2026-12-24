"""Read a power file through a mapping into a :class:`~powerwidget.model.Capture`.

Validation is strict: a file that lacks a required field, has an unparseable
row, or uses an unknown unit is rejected with the file, line, and field named
(IMP-08), rather than guessed at.
"""

from __future__ import annotations

import csv
from datetime import date, datetime, timedelta
from pathlib import Path

from powerwidget.errors import FileRejected
from powerwidget.io.text import decode, source_of
from powerwidget.io.values import (
    combine_time,
    parse_date,
    parse_datetime,
    parse_number,
    parse_quantity,
    power_to_mw,
    zone,
)
from powerwidget.mappings import FieldSpec, Mapping
from powerwidget.model import Capture, Reading

Value = str | float | datetime | date | None


def _transform(text: str, spec: FieldSpec) -> str:
    for t in spec.transform:
        if t == "trim":
            text = text.strip()
        elif t == "upper":
            text = text.upper()
        else:
            text = text.lower()
    return text


def _convert(text: str, spec: FieldSpec, mapping: Mapping) -> Value:
    """Convert raw text to the field's type. Raises ValueError with a reason."""
    text = _transform(text, spec)
    bare = text.strip()
    if not bare or bare in spec.missing:
        return None
    if spec.type == "number":
        return parse_number(text, mapping.decimal)
    if spec.type == "quantity":
        return parse_quantity(text, spec.unit, mapping.decimal)
    if spec.type == "datetime":
        return parse_datetime(text, mapping.datetime_formats)
    if spec.type == "date":
        return parse_date(text, mapping.datetime_formats)
    return bare


def _split(line: str, delimiter: str) -> list[str]:
    if '"' not in line:  # the common case; same result as the csv module, much faster
        return line.split(delimiter)
    return next(csv.reader([line], delimiter=delimiter))


def _sniff(line: str) -> str:
    counts = {d: line.count(d) for d in (",", ";", "\t")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] else ","


def _header_line_values(
    path: str, lines: list[str], mapping: Mapping, delimiter: str
) -> tuple[dict[str, Value], dict[str, str]]:
    values: dict[str, Value] = {}
    attributes: dict[str, str] = {}
    if mapping.header_line is None:
        return values, attributes
    n = mapping.header_line
    if n > len(lines):
        raise FileRejected(path, "the header line is missing", line=n)
    parts = [p.strip() for p in _split(lines[n - 1], delimiter)]
    used = set()
    for spec in mapping.header_line_fields:
        if spec.fixed is not None:
            values[spec.name] = spec.fixed
            continue
        assert spec.index is not None
        used.add(spec.index)
        if spec.index >= len(parts):
            raise FileRejected(
                path,
                f"header has {len(parts)} fields, expected position {spec.index}",
                line=n,
                field=spec.name,
            )
        try:
            values[spec.name] = _convert(parts[spec.index], spec, mapping)
        except ValueError as exc:
            raise FileRejected(path, str(exc), line=n, field=spec.name) from None
    for i, part in enumerate(parts):
        if i not in used:
            attributes[f"header_line[{i}]"] = part  # kept verbatim (IMP-10)
    return values, attributes


def _header_block_values(
    path: str, lines: list[str], mapping: Mapping
) -> tuple[dict[str, Value], dict[str, str], int]:
    """Parse a key-value block; returns values, unmapped keys, and the table's line index."""
    values: dict[str, Value] = {}
    attributes: dict[str, str] = {}
    assert mapping.header_block_until is not None
    raw: dict[str, tuple[str, int]] = {}
    end = None
    for i, line in enumerate(lines):
        if mapping.header_block_until.search(line):
            end = i
            break
        if mapping.header_block_separator in line:
            k, v = line.split(mapping.header_block_separator, 1)
            raw[k.strip()] = (v.strip(), i + 1)
    if end is None:
        raise FileRejected(
            path,
            f"no line matches {mapping.header_block_until.pattern!r}; the table was not found",
        )
    used = set()
    for spec in mapping.header_block_fields:
        if spec.fixed is not None:
            values[spec.name] = spec.fixed
            continue
        assert spec.key is not None
        if spec.key not in raw:
            values[spec.name] = None
            continue
        used.add(spec.key)
        text, lineno = raw[spec.key]
        try:
            values[spec.name] = _convert(text, spec, mapping)
        except ValueError as exc:
            raise FileRejected(path, str(exc), line=lineno, field=spec.name) from None
    attributes.update({k: v for k, (v, _) in raw.items() if k not in used})
    return values, attributes, end


def _localise(value: datetime | None, tz: str | None) -> datetime | None:
    if value is None or tz is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=zone(tz))


def read_file(path: Path, mapping: Mapping, *, timezone: str | None = None) -> Capture:
    """Read ``path`` with ``mapping``.

    Parameters
    ----------
    path
        The data file.
    mapping
        The layout; see :func:`powerwidget.mappings.load_mappings`.
    timezone
        IANA zone for local times in the file (from the instrument profile).
        Overrides the mapping's own ``timezone``. With neither, times stay
        naive and a warning is added.

    Raises
    ------
    FileRejected
        If the file does not fit the mapping or fails validation.
    """
    p = str(path)
    data = path.read_bytes()
    source = source_of(path, data)
    text, encoding = decode(path, data, mapping.encodings)
    lines = text.split("\n")
    while lines and lines[-1].strip() == "":
        lines.pop()
    warnings: list[str] = []
    tz = timezone or mapping.timezone

    # Table position and delimiter.
    if mapping.header_block_until is not None:
        block, block_attrs, table_idx = _header_block_values(p, lines, mapping)
    else:
        block, block_attrs, table_idx = {}, {}, (mapping.table_start_line or 1) - 1
        if mapping.table_header_row and mapping.table_start_line is None:
            table_idx = 0
    if mapping.table_start_line is not None and mapping.header_block_until is None:
        table_idx = mapping.table_start_line - 1
    delimiter = mapping.delimiter
    if delimiter == "auto":
        delimiter = _sniff(lines[table_idx] if table_idx < len(lines) else lines[0])

    table_header = None
    if mapping.table_header_row and table_idx < len(lines):
        table_header = [h.strip() for h in _split(lines[table_idx], delimiter)]
    if not mapping.matches(lines, table_header):
        raise FileRejected(p, f"does not match the layout of mapping {mapping.id!r}")

    line_vals, line_attrs = _header_line_values(p, lines, mapping, delimiter)
    meta: dict[str, Value] = {**block, **line_vals}
    attributes = {**block_attrs, **line_attrs}

    measured_raw = meta.get("measured_at")
    measured_at = measured_raw if isinstance(measured_raw, datetime) else None
    session_day = measured_at.date() if measured_at else None
    measured_at = _localise(measured_at, tz)
    if measured_at is not None and measured_at.tzinfo is None:
        warnings.append("no time zone configured: times are local and not converted to UTC")

    # Column positions.
    first_row = table_idx + (1 if mapping.table_header_row else 0)
    positions: dict[str, int] = {}
    for spec in mapping.table_fields:
        if spec.fixed is not None:
            continue
        if spec.column is not None:
            assert table_header is not None
            if spec.column not in table_header:
                if spec.required:
                    raise FileRejected(
                        p, f"no column {spec.column!r}", line=table_idx + 1, field=spec.name
                    )
                continue
            positions[spec.name] = table_header.index(spec.column)
        else:
            assert spec.index is not None
            positions[spec.name] = spec.index

    # Units line ("[ms];[W];...") gives column units; check against the header unit.
    column_units: dict[int, str] = {}
    if mapping.units_line is not None:
        cells = _split(lines[mapping.units_line - 1], delimiter)
        column_units = {i: c.strip().strip("[]") for i, c in enumerate(cells)}

    power_spec = mapping.table_field("power")
    assert power_spec is not None
    header_unit = meta.get("unit") if isinstance(meta.get("unit"), str) else None
    units_line_unit = column_units.get(positions.get("power", -1))
    if header_unit and units_line_unit and header_unit != units_line_unit:
        raise FileRejected(
            p,
            f"header unit {header_unit!r} differs from column unit {units_line_unit!r}",
            field="unit",
        )
    file_power_unit = power_spec.unit or header_unit or units_line_unit

    laser_default: str | None = None
    if mapping.laser_from is not None:
        v = meta.get(mapping.laser_from)
        laser_default = None if v is None else (f"{v:g}" if isinstance(v, float) else str(v))
    elif isinstance(meta.get("laser"), str):
        laser_default = str(meta["laser"])
    mw = meta.get("meter_wavelength")
    meter_wl = float(mw) if isinstance(mw, float) else None
    sp = meta.get("set_point")
    set_point_default = float(sp) if isinstance(sp, float) else None

    elapsed_spec = mapping.table_field("elapsed")
    elapsed_factor = {"ms": 1e-3, "s": 1.0, "min": 60.0}.get(
        (elapsed_spec.unit if elapsed_spec else None) or "s"
    )
    if elapsed_factor is None:
        raise FileRejected(p, "elapsed time unit must be ms, s or min", field="elapsed")

    readings: list[Reading] = []
    mapped_positions = set(positions.values())
    for i in range(first_row, len(lines)):
        lineno = i + 1
        if not lines[i].strip():
            continue
        cells = _split(lines[i], delimiter)
        row: dict[str, Value] = {}
        extra: dict[str, str] = {}
        for spec in mapping.table_fields:
            if spec.fixed is not None:
                row[spec.name] = spec.fixed
                continue
            if spec.name not in positions:
                row[spec.name] = None
                continue
            pos = positions[spec.name]
            if pos >= len(cells):
                if spec.required:
                    raise FileRejected(
                        p,
                        f"row has {len(cells)} fields; {spec.name} is missing (truncated?)",
                        line=lineno,
                        field=spec.name,
                    )
                row[spec.name] = None
                continue
            try:
                row[spec.name] = _convert(cells[pos], spec, mapping)
            except ValueError as exc:
                raise FileRejected(p, str(exc), line=lineno, field=spec.name) from None
            if spec.required and row[spec.name] is None:
                raise FileRejected(p, "required value is empty", line=lineno, field=spec.name)
        for j, c in enumerate(cells):
            if j not in mapped_positions:
                name = (
                    table_header[j] if table_header and j < len(table_header) else f"column[{j}]"
                )
                extra[name] = c.strip()

        value = row.get("power")
        if not isinstance(value, float):
            raise FileRejected(p, "no power value", line=lineno, field="power")
        unit = row.get("unit") if isinstance(row.get("unit"), str) else file_power_unit
        if not unit:
            raise FileRejected(
                p,
                "no unit for the power value (map 'unit' or fix it in the mapping)",
                line=lineno,
                field="unit",
            )
        try:
            power_mw = power_to_mw(value, str(unit))
        except ValueError as exc:
            raise FileRejected(p, str(exc), line=lineno, field="unit") from None

        elapsed = row.get("elapsed")
        elapsed_s = float(elapsed) * elapsed_factor if isinstance(elapsed, float) else None
        ts = row.get("timestamp")
        timestamp: datetime | None = None
        if isinstance(ts, datetime):
            timestamp = _localise(combine_time(ts, session_day), tz)
        elif elapsed_s is not None and measured_at is not None:
            timestamp = measured_at + timedelta(seconds=elapsed_s)
        laser = row.get("laser")
        set_point = row.get("set_point")
        rwl = row.get("meter_wavelength")
        temp = row.get("sensor_temperature")
        if temp is not None:
            extra["sensor_temperature"] = f"{temp}"
        if isinstance(row.get("status"), str):
            extra["status"] = str(row["status"])
        readings.append(
            Reading(
                row=lineno,
                power_mw=power_mw,
                original_value=value,
                original_unit=str(unit),
                elapsed_s=elapsed_s,
                timestamp=timestamp,
                laser=str(laser) if laser is not None else laser_default,
                set_point=float(set_point) if isinstance(set_point, float) else set_point_default,
                meter_wavelength_nm=float(rwl) if isinstance(rwl, float) else meter_wl,
                attributes=extra,
            )
        )

    if not readings:
        raise FileRejected(p, "the file has no readings")
    if any(r.laser is None for r in readings):
        raise FileRejected(p, "a reading has no laser", field="laser")

    metadata: dict[str, str | float | None] = {}
    for k, v in meta.items():
        if isinstance(v, datetime | date):
            metadata[k] = v.isoformat()
        else:
            metadata[k] = v
    return Capture(
        source=source,
        mapping_id=mapping.id,
        mapping_version=mapping.version,
        mapping_sha256=mapping.sha256,
        encoding=encoding,
        metadata=metadata,
        measured_at=measured_at,
        readings=tuple(readings),
        attributes=attributes,
        warnings=tuple(warnings),
    )


def detect_mapping(path: Path, mappings: dict[str, Mapping]) -> Mapping:
    """Find the one mapping whose signature fits the file (IMP-03)."""
    data = path.read_bytes()
    hits = []
    for m in mappings.values():
        try:
            text, _ = decode(path, data, m.encodings)
        except FileRejected:
            continue
        lines = text.split("\n")
        header = None
        if m.table_header_row:
            if m.header_block_until is not None:
                idx = next(
                    (i for i, ln in enumerate(lines) if m.header_block_until.search(ln)), None
                )
            else:
                idx = (m.table_start_line or 1) - 1
            if idx is not None and idx < len(lines):
                d = m.delimiter if m.delimiter != "auto" else _sniff(lines[idx])
                header = [h.strip() for h in _split(lines[idx], d)]
        if m.matches(lines, header):
            hits.append(m)
    if not hits:
        raise FileRejected(
            str(path),
            "no mapping recognises this layout; add one in config/mappings (INPUT_FORMAT §4)",
        )
    if len(hits) > 1:
        raise FileRejected(
            str(path), f"several mappings match: {[m.id for m in hits]}; give --mapping"
        )
    return hits[0]
