"""The results database: an append-only, audited SQLite store (TRK-01, NFR-06, QA-01).

Open it with :class:`Database` as a context manager, naming the person (or
service account) who acts. Every write goes through a method here, inside a
transaction, and adds an ``audit_log`` row with the actor, host, and UTC time.
Nothing is ever updated or deleted: the schema's triggers refuse it.
"""

from __future__ import annotations

import json
import socket
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from types import TracebackType
from typing import Any

from powerwidget.__about__ import __version__
from powerwidget.errors import PowerWidgetError
from powerwidget.metrics.power import METRIC_VERSION
from powerwidget.model import Capture, Reading, SourceFile
from powerwidget.sessions import Session
from powerwidget.tracking.metrics import session_metric_rows
from powerwidget.tracking.schema import DDL, SCHEMA_VERSION, triggers

EVENT_KINDS = (
    "service",
    "laser replacement",
    "fiber or alignment",
    "power meter recalibration",
    "power meter replacement",
    "profile change",
    "other",
)


class StoreError(PowerWidgetError):
    """The database cannot be opened or a write is not allowed."""


def utc_now() -> datetime:
    """Current UTC time, to the second."""
    return datetime.now(UTC).replace(microsecond=0)


def iso(t: datetime | None) -> str | None:
    """ISO text for storage: UTC when the time has a zone, else local as given."""
    if t is None:
        return None
    if t.tzinfo is not None:
        t = t.astimezone(UTC)
    return t.isoformat()


def parse_time(text: str | None) -> datetime | None:
    """Inverse of :func:`iso`."""
    return None if text is None else datetime.fromisoformat(text)


@dataclass(frozen=True)
class SessionRow:
    """A session and its current computation."""

    id: int
    instrument: str
    method_id: str | None
    start: datetime
    end: datetime
    timezone: str | None
    computation_id: int
    method_revision: int | None
    method_sha256: str | None
    method_status: str | None
    plane: str
    profile_sha256: str
    settings_sha256: str
    software_version: str
    lasers: dict[str, dict[str, Any]]
    warnings: tuple[str, ...]
    computed_at: datetime
    created_by: str


@dataclass(frozen=True)
class MetricValue:
    """One stored metric of a session's current computation."""

    session_id: int
    computation_id: int
    start: datetime
    laser: str
    set_point: float | None
    metric: str
    value: float
    unit: str
    n: int


@dataclass(frozen=True)
class Event:
    """An event on an instrument or laser (TRK-07)."""

    id: int
    instrument: str
    laser: str | None
    kind: str
    occurred_at: datetime
    description: str
    rebaseline: bool
    entered_by: str
    entered_at: datetime


@dataclass(frozen=True)
class FileRow:
    """A stored source file."""

    id: int
    sha256: str
    name: str
    path: str
    size: int
    instrument: str
    mapping: str
    measured_at: datetime
    archived_path: str | None
    ingested_by: str
    ingested_at: datetime


class Database:
    """The results database.

    Parameters
    ----------
    path
        SQLite file; created with the current schema if it does not exist.
    actor
        Who performs the writes (QA-01): an operator name, or a service
        account for scheduled runs.
    """

    def __init__(self, path: Path, actor: str, *, host: str | None = None) -> None:
        if not actor.strip():
            raise StoreError("an operator name is needed to write records (QA-01)")
        self.path = Path(path)
        self.actor = actor.strip()
        self.host = host or socket.gethostname()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = not self.path.exists()
        self.conn = sqlite3.connect(self.path, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        if new:
            self._create()
        self._check_version()

    # ------------------------------------------------------------ lifecycle
    def __enter__(self) -> Database:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Close the connection."""
        self.conn.close()

    def _create(self) -> None:
        # executescript commits on its own, so the schema is one script.
        self.conn.executescript("BEGIN;\n" + DDL + triggers() + "\nCOMMIT;")
        with self.transaction():
            self.conn.execute(
                "INSERT INTO schema_version VALUES (?, ?, ?)",
                (SCHEMA_VERSION, iso(utc_now()), self.actor),
            )
            self._audit("create database", "schema_version", None, {"version": SCHEMA_VERSION})

    def _check_version(self) -> None:
        try:
            row = self.conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
        except sqlite3.DatabaseError as exc:
            raise StoreError(f"{self.path}: not a PowerWidget database ({exc})") from None
        if row[0] != SCHEMA_VERSION:
            raise StoreError(
                f"{self.path}: database schema version {row[0]}, this software needs "
                f"{SCHEMA_VERSION}"
            )

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """One atomic write; nested calls join the outer transaction."""
        if self.conn.in_transaction:
            yield
            return
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")

    def _audit(self, action: str, table: str, row_id: int | None, details: dict[str, Any]) -> None:
        self.conn.execute(
            "INSERT INTO audit_log (actor, host, at, action, tbl, row_id, details) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                self.actor,
                self.host,
                iso(utc_now()),
                action,
                table,
                row_id,
                json.dumps(details, sort_keys=True, default=str),
            ),
        )

    def _insert(self, table: str, values: dict[str, Any], action: str) -> int:
        cols = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        with self.transaction():
            cur = self.conn.execute(
                f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(values.values())
            )
            row_id = cur.lastrowid
            assert row_id is not None
            summary = {k: v for k, v in values.items() if not k.endswith("_json")}
            self._audit(action, table, row_id, summary)
        return row_id

    # ------------------------------------------------------------ files
    def has_file(self, sha256: str) -> int | None:
        """The id of a stored file with this hash, if any (IMP-07)."""
        row = self.conn.execute(
            "SELECT id FROM source_files WHERE sha256 = ?", (sha256,)
        ).fetchone()
        return None if row is None else int(row[0])

    def add_file(
        self,
        capture: Capture,
        instrument: str,
        laser_ids: Sequence[str],
        *,
        timezone: str | None,
        archived_path: Path | None,
    ) -> int:
        """Store a file and its readings; ``laser_ids`` gives each reading's profile laser."""
        assert capture.measured_at is not None
        with self.transaction():
            file_id = self._insert(
                "source_files",
                {
                    "sha256": capture.source.sha256,
                    "name": capture.source.name,
                    "path": str(capture.source.path),
                    "size": capture.source.size,
                    "instrument": instrument,
                    "mapping_id": capture.mapping_id,
                    "mapping_version": capture.mapping_version,
                    "mapping_sha256": capture.mapping_sha256,
                    "encoding": capture.encoding,
                    "measured_at": iso(capture.measured_at),
                    "timezone": timezone,
                    "metadata_json": json.dumps(capture.metadata, sort_keys=True),
                    "attributes_json": json.dumps(capture.attributes, sort_keys=True),
                    "warnings_json": json.dumps(list(capture.warnings)),
                    "archived_path": None if archived_path is None else str(archived_path),
                    "ingested_by": self.actor,
                    "ingested_at": iso(utc_now()),
                    "host": self.host,
                },
                "ingest file",
            )
            self.conn.executemany(
                "INSERT INTO readings (file_id, row, laser, laser_label, set_point, power_mw, "
                "original_value, original_unit, elapsed_s, timestamp, meter_wavelength_nm, "
                "attributes_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        file_id,
                        r.row,
                        lid,
                        r.laser or lid,
                        r.set_point,
                        r.power_mw,
                        r.original_value,
                        r.original_unit,
                        r.elapsed_s,
                        iso(r.timestamp),
                        r.meter_wavelength_nm,
                        json.dumps(r.attributes, sort_keys=True) if r.attributes else "{}",
                    )
                    for r, lid in zip(capture.readings, laser_ids, strict=True)
                ],
            )
            self._audit(
                "store readings", "readings", file_id, {"file_id": file_id, "n": len(laser_ids)}
            )
        return file_id

    def file(self, file_id: int) -> FileRow:
        """A stored file."""
        r = self.conn.execute("SELECT * FROM source_files WHERE id = ?", (file_id,)).fetchone()
        if r is None:
            raise StoreError(f"no file {file_id}")
        return self._file_row(r)

    @staticmethod
    def _file_row(r: sqlite3.Row) -> FileRow:
        mt = parse_time(r["measured_at"])
        it = parse_time(r["ingested_at"])
        assert mt is not None and it is not None
        return FileRow(
            id=r["id"],
            sha256=r["sha256"],
            name=r["name"],
            path=r["path"],
            size=r["size"],
            instrument=r["instrument"],
            mapping=f"{r['mapping_id']} v{r['mapping_version']}",
            measured_at=mt,
            archived_path=r["archived_path"],
            ingested_by=r["ingested_by"],
            ingested_at=it,
        )

    def session_files(self, session_id: int) -> list[FileRow]:
        """Files of a session in measurement order."""
        rows = self.conn.execute(
            "SELECT f.* FROM source_files f JOIN session_files s ON s.file_id = f.id "
            "WHERE s.session_id = ? ORDER BY f.measured_at, f.name",
            (session_id,),
        ).fetchall()
        return [self._file_row(r) for r in rows]

    def captures(self, session_id: int) -> list[Capture]:
        """Rebuild the captures of a session from stored files and readings (NFR-02)."""
        out = []
        files = self.conn.execute(
            "SELECT f.* FROM source_files f JOIN session_files s ON s.file_id = f.id "
            "WHERE s.session_id = ? ORDER BY f.measured_at, f.name",
            (session_id,),
        ).fetchall()
        cols = (
            "row, power_mw, original_value, original_unit, elapsed_s, timestamp, laser, "
            "set_point, meter_wavelength_nm, attributes_json"
        )
        for f in files:
            cur = self.conn.cursor()
            cur.row_factory = None  # plain tuples: much faster for many readings
            rows = cur.execute(
                f"SELECT {cols} FROM readings WHERE file_id = ? ORDER BY id", (f["id"],)
            ).fetchall()
            fromiso = datetime.fromisoformat
            readings = tuple(
                Reading(
                    row,
                    power,
                    value,
                    unit,
                    el,
                    None if ts is None else fromiso(ts),
                    laser,
                    sp,
                    wl,
                    json.loads(attrs) if attrs != "{}" else {},
                )
                for row, power, value, unit, el, ts, laser, sp, wl, attrs in rows
            )
            out.append(
                Capture(
                    source=SourceFile(Path(f["path"]), f["name"], f["size"], f["sha256"]),
                    mapping_id=f["mapping_id"],
                    mapping_version=f["mapping_version"],
                    mapping_sha256=f["mapping_sha256"],
                    encoding=f["encoding"],
                    metadata=json.loads(f["metadata_json"]),
                    measured_at=parse_time(f["measured_at"]),
                    readings=readings,
                    attributes=json.loads(f["attributes_json"]),
                    warnings=tuple(json.loads(f["warnings_json"])),
                )
            )
        return out

    # ------------------------------------------------------------ sessions
    def create_session(self, instrument: str, method_id: str | None) -> int:
        """A new, empty session."""
        return self._insert(
            "sessions",
            {
                "instrument": instrument,
                "method_id": method_id,
                "created_by": self.actor,
                "created_at": iso(utc_now()),
                "host": self.host,
            },
            "create session",
        )

    def link_file(self, session_id: int, file_id: int) -> None:
        """Assign a file to a session (once; a file belongs to one session)."""
        with self.transaction():
            self.conn.execute(
                "INSERT INTO session_files VALUES (?, ?, ?, ?)",
                (session_id, file_id, self.actor, iso(utc_now())),
            )
            self._audit(
                "add file to session",
                "session_files",
                session_id,
                {"session_id": session_id, "file_id": file_id},
            )

    def file_times(self, instrument: str) -> list[tuple[int, datetime]]:
        """``(session_id, measured_at)`` of every file of an instrument."""
        rows = self.conn.execute(
            "SELECT s.session_id, f.measured_at FROM session_files s "
            "JOIN source_files f ON f.id = s.file_id WHERE f.instrument = ?",
            (instrument,),
        ).fetchall()
        out = []
        for r in rows:
            t = parse_time(r[1])
            assert t is not None
            out.append((int(r[0]), t))
        return out

    def uncomputed_sessions(self, instrument: str) -> list[int]:
        """Sessions that gained files after their last computation, or have none.

        They remain when a run stops between storing files and computing. The
        audit trail gives the order: its times are only to the second.
        """
        rows = self.conn.execute(
            "SELECT s.id FROM sessions s "
            "JOIN (SELECT row_id AS sid, MAX(id) AS at FROM audit_log "
            "      WHERE tbl = 'session_files' GROUP BY row_id) f ON f.sid = s.id "
            "LEFT JOIN (SELECT c.session_id AS sid, MAX(a.id) AS at FROM audit_log a "
            "      JOIN computations c ON c.id = a.row_id "
            "      WHERE a.tbl = 'computations' GROUP BY c.session_id) k ON k.sid = s.id "
            "WHERE s.instrument = ? AND f.at > COALESCE(k.at, 0) ORDER BY s.id",
            (instrument,),
        ).fetchall()
        return [int(r[0]) for r in rows]

    def add_computation(
        self,
        session_id: int,
        session: Session,
        *,
        analysis: dict[str, Any],
        settings_sha256: str,
        reason: str,
        extra_warnings: Sequence[str] = (),
    ) -> int:
        """Append a computation of a session and its metrics (MET-08, QA-03)."""
        m = session.method
        lasers = {
            lr.laser.id: {
                "measured": lr.measured,
                "expected": lr.expected,
                "set_points": [p.set_point for p in lr.points if not p.is_zero],
                "set_point_origins": [p.set_point_origin for p in lr.points if not p.is_zero],
                "files": sorted({f for p in lr.points for f in p.files}),
                "zero_mw": lr.zero_mw,
            }
            for lr in session.lasers
        }
        warnings = list(dict.fromkeys([*session.warnings, *extra_warnings]))
        with self.transaction():
            cid = self._insert(
                "computations",
                {
                    "session_id": session_id,
                    "start": iso(session.start),
                    "end": iso(session.end),
                    "timezone": session.profile.timezone,
                    "method_id": m.id if m else None,
                    "method_revision": m.revision if m else None,
                    "method_sha256": m.sha256 if m else None,
                    "method_status": m.status if m else None,
                    "plane": (m.measurement_plane if m and m.measurement_plane else "unspecified"),
                    "profile_version": session.profile.version,
                    "profile_sha256": session.profile.sha256,
                    "settings_json": json.dumps(analysis, sort_keys=True),
                    "settings_sha256": settings_sha256,
                    "software_version": __version__,
                    "metric_version": METRIC_VERSION,
                    "lasers_json": json.dumps(lasers, sort_keys=True),
                    "warnings_json": json.dumps(warnings),
                    "reason": reason,
                    "computed_by": self.actor,
                    "computed_at": iso(utc_now()),
                    "host": self.host,
                },
                "compute session",
            )
            rows = session_metric_rows(session)
            self.conn.executemany(
                "INSERT INTO metrics (computation_id, laser, set_point, metric, value, unit, n) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(cid, r.laser, r.set_point, r.metric, r.value, r.unit, r.n) for r in rows],
            )
            self._audit("store metrics", "metrics", cid, {"computation_id": cid, "n": len(rows)})
        return cid

    @staticmethod
    def _session_row(r: sqlite3.Row) -> SessionRow:
        start, end, at = parse_time(r["start"]), parse_time(r["end"]), parse_time(r["computed_at"])
        assert start is not None and end is not None and at is not None
        return SessionRow(
            id=r["session_id"],
            instrument=r["instrument"],
            method_id=r["method_id"],
            start=start,
            end=end,
            timezone=r["timezone"],
            computation_id=r["id"],
            method_revision=r["method_revision"],
            method_sha256=r["method_sha256"],
            method_status=r["method_status"],
            plane=r["plane"],
            profile_sha256=r["profile_sha256"],
            settings_sha256=r["settings_sha256"],
            software_version=r["software_version"],
            lasers=json.loads(r["lasers_json"]),
            warnings=tuple(json.loads(r["warnings_json"])),
            computed_at=at,
            created_by=r["created_by"],
        )

    _SESSION_SQL = (
        "SELECT c.*, s.instrument, s.created_by FROM current_computations c "
        "JOIN sessions s ON s.id = c.session_id"
    )

    def sessions(
        self,
        instrument: str | None = None,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[SessionRow]:
        """Sessions with their current computation, oldest first."""
        sql = self._SESSION_SQL
        where, args = [], []
        if instrument is not None:
            where.append("s.instrument = ?")
            args.append(instrument)
        rows = [
            self._session_row(r)
            for r in self.conn.execute(
                sql + (" WHERE " + " AND ".join(where) if where else ""), args
            )
        ]
        if start is not None:
            rows = [r for r in rows if _cmp(r.start) >= _cmp(start)]
        if end is not None:
            rows = [r for r in rows if _cmp(r.start) <= _cmp(end)]
        return sorted(rows, key=lambda r: (_cmp(r.start), r.id))

    def session(self, session_id: int) -> SessionRow:
        """One session with its current computation."""
        r = self.conn.execute(
            self._SESSION_SQL + " WHERE c.session_id = ?", (session_id,)
        ).fetchone()
        if r is None:
            raise StoreError(f"no session {session_id}")
        return self._session_row(r)

    def computations(self, session_id: int) -> list[dict[str, Any]]:
        """All computations of a session, oldest first."""
        return [
            dict(r)
            for r in self.conn.execute(
                "SELECT * FROM computations WHERE session_id = ? ORDER BY id", (session_id,)
            )
        ]

    def metrics(self, session_id: int) -> list[MetricValue]:
        """Metrics of a session's current computation."""
        s = self.session(session_id)
        return [
            MetricValue(
                session_id,
                s.computation_id,
                s.start,
                r["laser"],
                r["set_point"],
                r["metric"],
                r["value"],
                r["unit"],
                r["n"],
            )
            for r in self.conn.execute(
                "SELECT * FROM metrics WHERE computation_id = ? ORDER BY id", (s.computation_id,)
            )
        ]

    def series(
        self, instrument: str, laser: str, set_point: float | None, metric: str, plane: str
    ) -> list[MetricValue]:
        """A metric over time for one configuration (TRK-02), from current computations."""
        sp_clause = "m.set_point IS NULL" if set_point is None else "m.set_point = ?"
        args: list[Any] = [instrument, plane, laser, metric]
        if set_point is not None:
            args.append(set_point)
        rows = self.conn.execute(
            "SELECT c.session_id, c.id AS cid, c.start, m.* FROM current_computations c "
            "JOIN sessions s ON s.id = c.session_id JOIN metrics m ON m.computation_id = c.id "
            "WHERE s.instrument = ? AND c.plane = ? AND m.laser = ? AND m.metric = ? "
            f"AND {sp_clause}",
            args,
        ).fetchall()
        out = []
        for r in rows:
            t = parse_time(r["start"])
            assert t is not None
            out.append(
                MetricValue(
                    r["session_id"],
                    r["cid"],
                    t,
                    r["laser"],
                    r["set_point"],
                    r["metric"],
                    r["value"],
                    r["unit"],
                    r["n"],
                )
            )
        return sorted(out, key=lambda v: (_cmp(v.start), v.session_id))

    def configurations(self, instrument: str) -> list[tuple[str, float | None, str]]:
        """``(laser, set_point, plane)`` keys with any metric, for an instrument (TRK-02)."""
        rows = self.conn.execute(
            "SELECT DISTINCT m.laser, m.set_point, c.plane FROM current_computations c "
            "JOIN sessions s ON s.id = c.session_id JOIN metrics m ON m.computation_id = c.id "
            "WHERE s.instrument = ?",
            (instrument,),
        ).fetchall()
        return sorted(
            ((r[0], r[1], r[2]) for r in rows),
            key=lambda k: (k[0], k[1] is None, k[1] or 0.0, k[2]),
        )

    def metric_keys(self, instrument: str) -> list[tuple[str, float | None, str, str]]:
        """Distinct ``(laser, set_point, plane, metric)`` with values, for an instrument."""
        rows = self.conn.execute(
            "SELECT DISTINCT m.laser, m.set_point, c.plane, m.metric FROM current_computations c "
            "JOIN sessions s ON s.id = c.session_id JOIN metrics m ON m.computation_id = c.id "
            "WHERE s.instrument = ?",
            (instrument,),
        ).fetchall()
        return [(r[0], r[1], r[2], r[3]) for r in rows]

    def instruments(self) -> list[str]:
        """Instruments with sessions."""
        return [
            r[0] for r in self.conn.execute("SELECT DISTINCT instrument FROM sessions ORDER BY 1")
        ]

    # ------------------------------------------------------------ metadata (MDA-05)
    def add_metadata(self, session_id: int, fld: str, value: str | None, origin: str) -> int:
        """Record a metadata value with its origin (file, profile, or user)."""
        return self._insert(
            "metadata_values",
            {
                "session_id": session_id,
                "field": fld,
                "value": value,
                "origin": origin,
                "entered_by": self.actor,
                "entered_at": iso(utc_now()),
            },
            "set metadata" if origin == "user" else "record metadata",
        )

    def metadata(self, session_id: int) -> dict[str, tuple[str | None, str, str]]:
        """Current metadata: field → (value, origin, entered_by)."""
        return {
            r["field"]: (r["value"], r["origin"], r["entered_by"])
            for r in self.conn.execute(
                "SELECT * FROM current_metadata WHERE session_id = ? ORDER BY field", (session_id,)
            )
        }

    # ------------------------------------------------------------ events (TRK-07)
    def add_event(
        self,
        instrument: str,
        kind: str,
        occurred_at: datetime,
        description: str,
        *,
        laser: str | None = None,
        rebaseline: bool = False,
    ) -> int:
        """Record an event."""
        if kind not in EVENT_KINDS:
            raise StoreError(f"event kind must be one of {', '.join(EVENT_KINDS)}")
        if not description.strip():
            raise StoreError("describe the event")
        return self._insert(
            "events",
            {
                "instrument": instrument,
                "laser": laser,
                "kind": kind,
                "occurred_at": iso(occurred_at),
                "description": description.strip(),
                "rebaseline": int(rebaseline),
                "entered_by": self.actor,
                "entered_at": iso(utc_now()),
            },
            "add event",
        )

    def events(self, instrument: str, laser: str | None = None) -> list[Event]:
        """Events of an instrument (and those of one laser, when given), oldest first."""
        rows = self.conn.execute(
            "SELECT * FROM events WHERE instrument = ? ORDER BY occurred_at, id", (instrument,)
        ).fetchall()
        out = []
        for r in rows:
            if laser is not None and r["laser"] not in (None, laser):
                continue
            t, at = parse_time(r["occurred_at"]), parse_time(r["entered_at"])
            assert t is not None and at is not None
            out.append(
                Event(
                    r["id"],
                    r["instrument"],
                    r["laser"],
                    r["kind"],
                    t,
                    r["description"],
                    bool(r["rebaseline"]),
                    r["entered_by"],
                    at,
                )
            )
        return out

    # ------------------------------------------------------------ exclusions (TRK-08)
    def set_excluded(
        self, session_id: int, excluded: bool, reason: str, *, laser: str | None = None
    ) -> int:
        """Exclude a session (or one laser of it) from statistics, or include it again."""
        if not reason.strip():
            raise StoreError("give a reason for the exclusion or re-inclusion")
        self.session(session_id)
        return self._insert(
            "exclusions",
            {
                "session_id": session_id,
                "laser": laser,
                "action": "exclude" if excluded else "include",
                "reason": reason.strip(),
                "entered_by": self.actor,
                "entered_at": iso(utc_now()),
            },
            "exclude" if excluded else "re-include",
        )

    def exclusions(self) -> dict[tuple[int, str | None], str]:
        """Current exclusions: (session, laser or None for the whole session) → reason."""
        return {
            (r["session_id"], r["laser"]): r["reason"]
            for r in self.conn.execute("SELECT * FROM current_exclusions")
        }

    def exclusion_history(self, session_id: int) -> list[dict[str, Any]]:
        """Every exclusion and re-inclusion of a session."""
        return [
            dict(r)
            for r in self.conn.execute(
                "SELECT * FROM exclusions WHERE session_id = ? ORDER BY id", (session_id,)
            )
        ]

    def is_excluded(self, session_id: int, laser: str) -> str | None:
        """The reason a laser of a session is excluded, or ``None``."""
        ex = self.exclusions()
        return ex.get((session_id, None)) or ex.get((session_id, laser))

    # ------------------------------------------------------------ reports and approvals (QA-02)
    def add_report(
        self, kind: str, subject: str, status: str, path: Path, sha256: str
    ) -> tuple[int, int]:
        """Register an issued report; returns ``(id, version)``. Re-issues get a new version."""
        prev = self.conn.execute(
            "SELECT id, version FROM reports WHERE kind = ? AND subject = ? ORDER BY version DESC",
            (kind, subject),
        ).fetchone()
        version = 1 if prev is None else prev["version"] + 1
        rid = self._insert(
            "reports",
            {
                "kind": kind,
                "subject": subject,
                "version": version,
                "replaces": None if prev is None else prev["id"],
                "status": status,
                "path": str(path),
                "sha256": sha256,
                "created_by": self.actor,
                "created_at": iso(utc_now()),
            },
            "issue report",
        )
        return rid, version

    def reports(self, kind: str | None = None) -> list[dict[str, Any]]:
        """Issued reports with their latest approval decision, newest first."""
        rows = self.conn.execute(
            "SELECT r.*, (SELECT decision FROM approvals a WHERE a.report_id = r.id "
            "ORDER BY a.id DESC LIMIT 1) AS decision, (SELECT signed_by FROM approvals a "
            "WHERE a.report_id = r.id ORDER BY a.id DESC LIMIT 1) AS signed_by "
            "FROM reports r" + (" WHERE kind = ?" if kind else "") + " ORDER BY r.id DESC",
            (kind,) if kind else (),
        ).fetchall()
        return [dict(r) for r in rows]

    def report_version(self, kind: str, subject: str) -> dict[str, Any] | None:
        """The latest issued version of a report, with its decision, or ``None``."""
        for r in self.reports(kind):
            if r["subject"] == subject:
                return r
        return None

    def approve(self, report_id: int, decision: str, meaning: str, comment: str = "") -> int:
        """Approve or reject an issued report with the meaning of the signature (QA-02)."""
        if decision not in ("approved", "rejected"):
            raise StoreError("decision must be 'approved' or 'rejected'")
        if not meaning.strip():
            raise StoreError("state the meaning of the signature (e.g. 'reviewed and approved')")
        if (
            self.conn.execute("SELECT 1 FROM reports WHERE id = ?", (report_id,)).fetchone()
            is None
        ):
            raise StoreError(f"no report {report_id}")
        return self._insert(
            "approvals",
            {
                "report_id": report_id,
                "decision": decision,
                "meaning": meaning.strip(),
                "comment": comment.strip(),
                "signed_by": self.actor,
                "signed_at": iso(utc_now()),
            },
            f"report {decision}",
        )

    def approvals(self, report_id: int) -> list[dict[str, Any]]:
        """Decisions on a report, oldest first."""
        return [
            dict(r)
            for r in self.conn.execute(
                "SELECT * FROM approvals WHERE report_id = ? ORDER BY id", (report_id,)
            )
        ]

    # ------------------------------------------------------------ audit (QA-06)
    def audit_log(
        self, start: date | None = None, end: date | None = None
    ) -> list[dict[str, Any]]:
        """Audit entries between two dates (inclusive, UTC), oldest first."""
        rows = [dict(r) for r in self.conn.execute("SELECT * FROM audit_log ORDER BY id")]
        if start is not None:
            rows = [r for r in rows if r["at"][:10] >= start.isoformat()]
        if end is not None:
            rows = [r for r in rows if r["at"][:10] <= end.isoformat()]
        return rows

    def counts(self) -> dict[str, int]:
        """Row counts per table, for the status bar and self-test."""
        return {
            t: int(self.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])
            for t in ("source_files", "readings", "sessions", "computations", "metrics", "events")
        }


def _cmp(t: datetime) -> datetime:
    """Comparable form of stored times: aware times in UTC, naive ones as local wall time."""
    return t.astimezone(UTC).replace(tzinfo=None) if t.tzinfo is not None else t
