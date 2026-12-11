"""Exports of readings and metrics, and bundles to move results between machines (REP-04, TRK-11).

* :func:`export_tables` writes the readings and the current metrics of a
  selection (instrument, lasers, date range) as CSV files or one XLSX
  workbook, with provenance columns.
* :func:`export_bundle` copies the archived source files with a manifest of
  sessions, methods, events, exclusions, and user metadata;
  :func:`import_bundle` loads such a bundle into another database by
  ingesting the original files again (so every result is recomputed from
  the raw data and keeps its hash), then replays the events, exclusions, and
  metadata, attributed to the person importing and naming the original
  author.
"""

from __future__ import annotations

import csv
import json
import shutil
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any

from powerwidget.__about__ import __version__
from powerwidget.ingest import ingest, sha256_of
from powerwidget.settings import Config
from powerwidget.tracking.store import Database, parse_time

READING_COLUMNS = (
    "instrument", "session", "session_start", "file", "file_sha256", "row", "laser",
    "laser_label", "set_point_pct", "power_mw", "original_value", "original_unit", "elapsed_s",
    "timestamp", "meter_wavelength_nm",
)  # fmt: skip
METRIC_COLUMNS = (
    "instrument", "session", "session_start", "laser", "set_point_pct", "plane", "metric", "value",
    "unit", "n", "excluded", "method", "method_revision", "method_sha256", "profile_sha256",
    "settings_sha256", "computation", "software_version",
)  # fmt: skip


def _selected(db: Database, instrument: str, start: date | None, end: date | None) -> list[Any]:
    return [
        s
        for s in db.sessions(instrument)
        if (start is None or s.start.date() >= start) and (end is None or s.start.date() <= end)
    ]


def table_rows(
    db: Database,
    instrument: str,
    *,
    lasers: Sequence[str] | None = None,
    start: date | None = None,
    end: date | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Readings and current metrics of a selection, as rows."""
    wanted = set(lasers) if lasers else None
    readings: list[dict[str, Any]] = []
    metrics: list[dict[str, Any]] = []
    excluded = db.exclusions()
    for s in _selected(db, instrument, start, end):
        for f in db.session_files(s.id):
            for r in db.conn.execute(
                "SELECT * FROM readings WHERE file_id = ? ORDER BY id", (f.id,)
            ):
                if wanted and r["laser"] not in wanted:
                    continue
                readings.append(
                    {
                        "instrument": instrument,
                        "session": s.id,
                        "session_start": s.start.isoformat(),
                        "file": f.name,
                        "file_sha256": f.sha256,
                        "row": r["row"],
                        "laser": r["laser"],
                        "laser_label": r["laser_label"],
                        "set_point_pct": r["set_point"],
                        "power_mw": r["power_mw"],
                        "original_value": r["original_value"],
                        "original_unit": r["original_unit"],
                        "elapsed_s": r["elapsed_s"],
                        "timestamp": r["timestamp"],
                        "meter_wavelength_nm": r["meter_wavelength_nm"],
                    }
                )
        for m in db.metrics(s.id):
            if wanted and m.laser not in wanted:
                continue
            reason = excluded.get((s.id, None)) or excluded.get((s.id, m.laser)) or ""
            metrics.append(
                {
                    "instrument": instrument,
                    "session": s.id,
                    "session_start": s.start.isoformat(),
                    "laser": m.laser,
                    "set_point_pct": m.set_point,
                    "plane": s.plane,
                    "metric": m.metric,
                    "value": m.value,
                    "unit": m.unit,
                    "n": m.n,
                    "excluded": reason,
                    "method": s.method_id or "",
                    "method_revision": s.method_revision or "",
                    "method_sha256": s.method_sha256 or "",
                    "profile_sha256": s.profile_sha256,
                    "settings_sha256": s.settings_sha256,
                    "computation": s.computation_id,
                    "software_version": s.software_version,
                }
            )
    return readings, metrics


def _write_csv(path: Path, columns: Sequence[str], rows: Sequence[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(columns))
        w.writeheader()
        w.writerows(rows)
    return path


def _write_xlsx(
    path: Path, sheets: dict[str, tuple[Sequence[str], Sequence[dict[str, Any]]]]
) -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)  # type: ignore[arg-type]
    for name, (columns, rows) in sheets.items():
        ws = wb.create_sheet(name)
        ws.append(list(columns))
        for r in rows:
            ws.append([r.get(c) for c in columns])
        ws.freeze_panes = "A2"
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def export_tables(
    db: Database,
    instrument: str,
    base: Path,
    *,
    fmt: str = "csv",
    lasers: Sequence[str] | None = None,
    start: date | None = None,
    end: date | None = None,
) -> list[Path]:
    """Write readings and metrics as ``<base>_readings.csv`` and ``_metrics.csv``, or ``.xlsx``."""
    readings, metrics = table_rows(db, instrument, lasers=lasers, start=start, end=end)
    if fmt == "csv":
        return [
            _write_csv(base.with_name(base.name + "_readings.csv"), READING_COLUMNS, readings),
            _write_csv(base.with_name(base.name + "_metrics.csv"), METRIC_COLUMNS, metrics),
        ]
    if fmt == "xlsx":
        return [
            _write_xlsx(
                base.with_name(base.name + ".xlsx"),
                {"Metrics": (METRIC_COLUMNS, metrics), "Readings": (READING_COLUMNS, readings)},
            )
        ]
    raise ValueError("format must be csv or xlsx")


# ------------------------------------------------------------------ bundles (TRK-11)
def export_bundle(db: Database, folder: Path, instrument: str | None = None) -> Path:
    """Copy the source files and a manifest into ``folder``; returns the manifest path."""
    folder.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "format": "powerwidget-bundle",
        "version": 1,
        "software_version": __version__,
        "exported_by": db.actor,
        "exported_from": db.host,
        "sessions": [],
        "events": [],
    }
    for s in db.sessions(instrument):
        files = []
        for f in db.session_files(s.id):
            src = Path(f.archived_path) if f.archived_path else Path(f.path)
            if not src.is_file() or sha256_of(src) != f.sha256:
                raise OSError(f"{f.name}: no verified copy of the source file to export")
            dst = folder / "files" / f.sha256[:2] / f"{f.sha256[:16]}_{f.name}"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            files.append(
                {"name": f.name, "sha256": f.sha256, "path": str(dst.relative_to(folder))}
            )
        manifest["sessions"].append(
            {
                "instrument": s.instrument,
                "method": s.method_id,
                "files": files,
                "exclusions": [
                    {k: h[k] for k in ("laser", "action", "reason", "entered_by", "entered_at")}
                    for h in db.exclusion_history(s.id)
                ],
                "metadata": {
                    k: {"value": v, "entered_by": who}
                    for k, (v, origin, who) in db.metadata(s.id).items()
                    if origin == "user"
                },
            }
        )
    for inst in [instrument] if instrument else db.instruments():
        for e in db.events(inst):
            manifest["events"].append(
                {
                    "instrument": e.instrument,
                    "laser": e.laser,
                    "kind": e.kind,
                    "occurred_at": e.occurred_at.isoformat(),
                    "description": e.description,
                    "rebaseline": e.rebaseline,
                    "entered_by": e.entered_by,
                }
            )
    path = folder / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return path


def import_bundle(db: Database, cfg: Config, folder: Path) -> dict[str, int]:
    """Load a bundle written by :func:`export_bundle`; returns counts."""
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("format") != "powerwidget-bundle" or manifest.get("version") != 1:
        raise ValueError(f"{folder}: not a PowerWidget bundle (version 1)")
    counts = {"files": 0, "duplicates": 0, "events": 0, "exclusions": 0, "metadata": 0}
    by_sha: dict[str, int] = {}
    for entry in manifest["sessions"]:
        paths = []
        for f in entry["files"]:
            p = folder / f["path"]
            if sha256_of(p) != f["sha256"]:
                raise OSError(f"{p}: does not match the SHA-256 in the manifest")
            paths.append(p)
        summary = ingest(db, cfg, paths, instrument=entry["instrument"], method_id=entry["method"])
        counts["files"] += summary.count("loaded")
        counts["duplicates"] += summary.count("duplicate")
        for f in entry["files"]:
            fid = db.has_file(f["sha256"])
            row = db.conn.execute(
                "SELECT session_id FROM session_files WHERE file_id = ?", (fid,)
            ).fetchone()
            by_sha[f["sha256"]] = int(row[0])
        if not entry["files"]:
            continue
        sid = by_sha[entry["files"][0]["sha256"]]
        for x in entry["exclusions"]:
            db.set_excluded(
                sid,
                x["action"] == "exclude",
                f"{x['reason']} (by {x['entered_by']}, {x['entered_at']}; imported)",
                laser=x["laser"],
            )
            counts["exclusions"] += 1
        for fld, v in entry["metadata"].items():
            db.add_metadata(sid, fld, v["value"], "user")
            counts["metadata"] += 1
    existing = {
        (e.instrument, e.laser, e.kind, e.occurred_at.isoformat(), e.description)
        for inst in db.instruments()
        for e in db.events(inst)
    }
    for e in manifest["events"]:
        when = parse_time(e["occurred_at"])
        assert when is not None
        desc = f"{e['description']} (entered by {e['entered_by']}; imported)"
        if (e["instrument"], e["laser"], e["kind"], when.isoformat(), desc) in existing:
            continue
        db.add_event(
            e["instrument"], e["kind"], when, desc, laser=e["laser"], rebaseline=e["rebaseline"]
        )
        counts["events"] += 1
    return counts


def parse_day(text: str | None) -> date | None:
    """A ``YYYY-MM-DD`` option value."""
    return None if not text else datetime.strptime(text, "%Y-%m-%d").date()
