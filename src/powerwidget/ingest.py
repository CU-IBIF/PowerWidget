"""Folder ingest: discover → read → validate → de-duplicate → store → compute (IMP-01 … IMP-09).

A file is stored whole or not at all (IMP-08). A file already in the database
(same SHA-256) is skipped as a duplicate (IMP-07). Each stored file joins the
session of its instrument whose files are within the profile's session gap,
or starts a new one, so a session can be completed by files that arrive in
later batches (one file per laser). Every session that gained files is
computed again, and the new computation is appended (NFR-06).
"""

from __future__ import annotations

import hashlib
import shutil
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from powerwidget.errors import ConfigError, FileRejected
from powerwidget.io import detect_mapping, read_file
from powerwidget.model import Capture
from powerwidget.profiles import Profile
from powerwidget.sessions import build_session
from powerwidget.settings import Config, Settings
from powerwidget.tracking.store import Database

DATA_SUFFIXES = {".csv", ".txt"}

Progress = Callable[[int, int, str], None]
"""Called as ``progress(done, total, file_name)`` (UI-03)."""


@dataclass
class FileOutcome:
    """What happened to one file."""

    path: str
    status: str  # loaded, duplicate, rejected
    reason: str = ""
    session_id: int | None = None
    retry: bool = False
    """Rejected for a passing cause (locked file, network), not for its content."""


@dataclass
class IngestSummary:
    """The result of one ingest batch (IMP-09)."""

    instrument: str
    files: list[FileOutcome] = field(default_factory=list)
    sessions_created: list[int] = field(default_factory=list)
    sessions_updated: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    """Sessions that could not be computed; the next ingest tries them again."""

    def count(self, status: str) -> int:
        """Number of files with this outcome."""
        return sum(1 for f in self.files if f.status == status)

    @property
    def rejected(self) -> list[FileOutcome]:
        """Rejected files with their reasons."""
        return [f for f in self.files if f.status == "rejected"]

    def lines(self) -> list[str]:
        """A printable summary."""
        out = [
            f"{len(self.files)} file(s) found: {self.count('loaded')} loaded, "
            f"{self.count('duplicate')} duplicate, {self.count('rejected')} rejected; "
            f"{len(self.sessions_created)} session(s) created, "
            f"{len(self.sessions_updated)} updated"
        ]
        out += [f"REJECTED {f.path}: {f.reason}" for f in self.rejected]
        out += [f"ERROR: {e}" for e in self.errors]
        out += [f"WARNING: {w}" for w in self.warnings]
        return out

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready form, for run summaries (AUT-03)."""
        return {
            "instrument": self.instrument,
            "found": len(self.files),
            "loaded": self.count("loaded"),
            "duplicate": self.count("duplicate"),
            "rejected": [{"file": f.path, "reason": f.reason} for f in self.rejected],
            "sessions_created": self.sessions_created,
            "sessions_updated": self.sessions_updated,
            "warnings": self.warnings,
            "errors": self.errors,
        }


def find_files(paths: Iterable[Path | str], *, recursive: bool = True) -> list[Path]:
    """Data files in the given files and folders (IMP-01)."""
    out: list[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            found = p.rglob("*") if recursive else p.glob("*")
            out.extend(
                sorted(f for f in found if f.is_file() and f.suffix.lower() in DATA_SUFFIXES)
            )
        elif p.is_file():
            out.append(p)
        else:
            raise FileNotFoundError(f"{p}: no such file or folder")
    return list(dict.fromkeys(out))


def sha256_of(path: Path) -> str:
    """SHA-256 of a file."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def validate(capture: Capture, profile: Profile, settings: Settings) -> list[str]:
    """Map each reading's laser to the profile and check plausibility (IMP-08).

    Returns the profile laser id of each reading. Raises :class:`FileRejected`
    for the first problem, naming the line and field.
    """
    name = str(capture.source.path)
    if capture.measured_at is None:
        raise FileRejected(name, "no measurement time in the file", field="measured_at")
    ids = []
    known: dict[str, str] = {}  # one match per distinct label, not per reading
    for r in capture.readings:
        assert r.laser is not None
        try:
            if r.laser not in known:
                known[r.laser] = profile.match_laser(r.laser).id
            ids.append(known[r.laser])
        except KeyError as exc:
            raise FileRejected(name, str(exc.args[0]), line=r.row, field="laser") from None
        if not 0 <= r.power_mw <= settings.max_power_mw:
            raise FileRejected(
                name,
                f"power {r.power_mw:g} mW is outside 0 … {settings.max_power_mw:g} mW",
                line=r.row,
                field="power",
            )
        if r.set_point is not None and not 0 <= r.set_point <= 100:
            raise FileRejected(
                name,
                f"set point {r.set_point:g} % is outside 0 … 100 %",
                line=r.row,
                field="set_point",
            )
    return ids


def rejection_text(exc: FileRejected) -> str:
    """The reason with its line and field, without the path."""
    where = " ".join(
        x
        for x in (f"line {exc.line}" if exc.line else "", f"[{exc.field}]" if exc.field else "")
        if x
    )
    return f"{where}: {exc.reason}" if where else exc.reason


def archive_file(path: Path, sha256: str, database: Path) -> Path:
    """Copy a source file next to the database, verified by hash (QA-04)."""
    folder = database.parent / "archive" / sha256[:2]
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{sha256[:16]}_{path.name}"
    if not target.exists():
        tmp = target.with_suffix(target.suffix + ".part")
        shutil.copyfile(path, tmp)
        if sha256_of(tmp) != sha256:
            tmp.unlink()
            raise OSError(f"archived copy of {path.name} does not match its SHA-256")
        tmp.replace(target)
    elif sha256_of(target) != sha256:
        raise OSError(f"{target} exists with different content")
    return target


def _assign(db: Database, profile: Profile, when: datetime) -> int | None:
    """The session whose files are within the gap of ``when``, nearest first."""
    gap = profile.session_gap_minutes * 60
    best: tuple[float, int] | None = None
    for sid, t in db.file_times(profile.id):
        try:
            d = abs((t - when).total_seconds())
        except TypeError:  # one time has a zone and the other not
            continue
        if d <= gap and (best is None or d < best[0]):
            best = (d, sid)
    return None if best is None else best[1]


def compute_session(db: Database, cfg: Config, session_id: int, reason: str) -> int:
    """Compute a session from its stored files and append the computation."""
    row = db.conn.execute(
        "SELECT instrument, method_id FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()
    profile = cfg.profile(row["instrument"])
    extra: list[str] = []
    method = None
    if row["method_id"]:
        method = cfg.methods.get(row["method_id"])
        if method is None:
            extra.append(f"method {row['method_id']!r} is no longer in the configuration")
    session = build_session(
        db.captures(session_id), profile, method, noise_floor_mw=cfg.settings.noise_floor_mw
    )
    prior = db.computations(session_id)
    if prior and method is not None and prior[-1]["method_sha256"] not in (None, method.sha256):
        extra.append(
            f"method file changed since the previous computation "
            f"({prior[-1]['method_sha256'][:12]} → {method.sha256[:12]})"
        )
    # Sensor change since the previous session (MDA-07).
    serials = session.sensor_serials
    earlier = [s for s in db.sessions(profile.id, end=session.start) if s.id != session_id]
    if earlier and serials:
        before = db.metadata(earlier[-1].id).get("sensor_serial", (None, "", ""))[0]
        if before and before not in serials:
            extra.append(
                f"sensor serial changed from {before} to {', '.join(serials)} since session "
                f"{earlier[-1].id}: record an event and re-baseline if the readings shift (MDA-07)"
            )
    analysis = cfg.settings.analysis() | {"warmup_s": method.warmup_s if method else 0.0}
    cid = db.add_computation(
        session_id,
        session,
        analysis=analysis,
        settings_sha256=cfg.settings.hash_of(analysis),
        reason=reason,
        extra_warnings=extra,
    )
    # Metadata from files and profile (MDA-03, MDA-05); user values are never replaced.
    current = db.metadata(session_id)
    found: dict[str, tuple[str | None, str]] = {
        "sensor_model": (_joined(session, "sensor_model"), "file"),
        "sensor_serial": (", ".join(serials) or None, "file"),
        "power_meter": (profile.power_meter.console, "profile"),
        "calibration_date": (
            profile.power_meter.calibration_date.isoformat()
            if profile.power_meter.calibration_date
            else None,
            "profile",
        ),
        "measurement_plane": (
            method.measurement_plane if method and method.measurement_plane else None,
            "profile",
        ),
    }
    for fld, (value, origin) in found.items():
        have = current.get(fld)
        if have is not None and have[1] == "user":
            continue
        if value is not None and (have is None or have[0] != value):
            db.add_metadata(session_id, fld, value, origin)
    return cid


def _joined(session: Any, key: str) -> str | None:
    vals = sorted({str(c.metadata[key]) for c in session.captures if c.metadata.get(key)})
    return ", ".join(vals) or None


def ingest(
    db: Database,
    cfg: Config,
    paths: Sequence[Path | str],
    *,
    instrument: str,
    method_id: str | None = None,
    mapping_id: str | None = None,
    recursive: bool = True,
    progress: Progress | None = None,
) -> IngestSummary:
    """Ingest files and folders for one instrument; never stops on a bad file (NFR-05)."""
    profile = cfg.profile(instrument)
    method = cfg.method(method_id or profile.method)
    if method is not None and method.instrument != profile.id:
        raise ConfigError(f"method {method.id!r} is for instrument {method.instrument!r}")
    wanted = mapping_id or profile.mapping
    if wanted is not None and wanted not in cfg.mappings:
        raise ConfigError(f"unknown mapping {wanted!r}; known: {sorted(cfg.mappings)}")
    files = find_files(paths, recursive=recursive)
    summary = IngestSummary(instrument=instrument)
    touched: dict[int, None] = {}
    staged: list[tuple[Path, Capture, list[str]]] = []
    for i, path in enumerate(files):
        if progress:
            progress(i, len(files), path.name)
        try:
            sha = sha256_of(path)
            if db.has_file(sha) is not None:
                summary.files.append(
                    FileOutcome(str(path), "duplicate", "already in the database")
                )
                continue
            mapping = cfg.mappings[wanted] if wanted else detect_mapping(path, cfg.mappings)
            cap = read_file(path, mapping, timezone=profile.timezone)
            if cap.source.sha256 != sha:
                raise OSError("the file changed while it was being read")
            if any(c.source.sha256 == sha for _, c, _ in staged):
                summary.files.append(
                    FileOutcome(str(path), "duplicate", "same file twice in batch")
                )
                continue
            ids = validate(cap, profile, cfg.settings)
            staged.append((path, cap, ids))
        except FileRejected as exc:
            summary.files.append(FileOutcome(str(path), "rejected", rejection_text(exc)))
        except (OSError, UnicodeError, ValueError) as exc:  # NFR-05: never stop the batch
            retry = isinstance(exc, OSError)
            summary.files.append(
                FileOutcome(str(path), "rejected", f"cannot read: {exc}", retry=retry)
            )
    staged.sort(key=lambda s: (s[1].measured_at or datetime.min.replace(tzinfo=UTC), s[0].name))
    for path, cap, ids in staged:
        assert cap.measured_at is not None
        archived = None
        try:
            if cfg.settings.archive:
                archived = archive_file(path, cap.source.sha256, db.path)
        except OSError as exc:
            summary.files.append(
                FileOutcome(str(path), "rejected", f"archive failed: {exc}", retry=True)
            )
            continue
        with db.transaction():
            fid = db.add_file(
                cap, profile.id, ids, timezone=profile.timezone, archived_path=archived
            )
            sid = _assign(db, profile, cap.measured_at)
            if sid is None:
                sid = db.create_session(profile.id, method.id if method else None)
                summary.sessions_created.append(sid)
            db.link_file(sid, fid)
        touched[sid] = None
        summary.files.append(FileOutcome(str(path), "loaded", session_id=sid))
    # Also sessions an interrupted earlier run stored but did not compute.
    touched.update(dict.fromkeys(db.uncomputed_sessions(profile.id)))
    for sid in touched:
        try:
            compute_session(db, cfg, sid, reason="files added")
        except Exception as exc:  # the other sessions are still computed (NFR-05)
            summary.errors.append(
                f"session {sid} could not be computed: {type(exc).__name__}: {exc}"
            )
            if sid in summary.sessions_created:
                summary.sessions_created.remove(sid)
            continue
        if sid not in summary.sessions_created:
            summary.sessions_updated.append(sid)
        for w in db.session(sid).warnings:
            if w not in summary.warnings:
                summary.warnings.append(f"session {sid}: {w}")
    if progress:
        progress(len(files), len(files), "")
    # Keep the outcome list in the order files were found.
    order = {str(p): i for i, p in enumerate(files)}
    summary.files.sort(key=lambda f: order.get(f.path, len(order)))
    return summary


def recompute(
    db: Database, cfg: Config, instrument: str | None = None, reason: str = ""
) -> list[int]:
    """Compute every session again (e.g. after a settings change); returns their ids."""
    ids = [s.id for s in db.sessions(instrument)]
    for sid in ids:
        compute_session(db, cfg, sid, reason=reason or "recompute")
    return ids
