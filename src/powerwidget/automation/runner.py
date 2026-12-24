"""Unattended runs: watch folders, reports, backups, and alerts (AUT-01 … AUT-06).

``run_due`` runs the jobs that are due and returns. Operating-system
schedulers (cron, Windows Task Scheduler) call it through ``powerwidget
run``. State is kept in ``<output root>/_powerwidget/``, as in PSFWidget:

* ``state.json``: when each job last ran, and every file already handled
  (by path, size, and modification time), so unchanged files are not read
  again every run. A refused file is tried again when the configuration has
  changed, and a file that could not be opened or archived at every run.
  Files are also recognised by SHA-256 in the database, so a file is never ingested twice (AUT-02).
* ``runs/<time>_<job>.json``: a summary of each run (AUT-03).
* ``powerwidget.log``: a running log.
* ``run.lock``: present while a run is in progress, so two runs never overlap.

After every run, ``status/<instrument>_STATUS.json`` is rewritten and
``<instrument>_ALERT.txt`` exists exactly when something needs attention: a
FAIL or Westgard rejection in a latest session, or an error in the latest run
of any job (AUT-05). The structure follows PSFWidget's ``automation/runner.py``
(commit 44e3689).
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import logging
import os
import socket
import time
import traceback
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from powerwidget import __version__
from powerwidget.automation.config import Automation, WatchFolder
from powerwidget.settings import Config
from powerwidget.tracking.store import Database

JOBS = ("ingest", "trend_report", "backup")
LOCK_STALE_AFTER = timedelta(hours=6)
OPERATOR = "powerwidget-scheduler"

log = logging.getLogger("powerwidget.automation")


def scheduler_identity() -> str:
    """The name scheduled runs record: the scheduler and the OS account (QA-01)."""
    import getpass

    try:
        account = getpass.getuser()
    except (KeyError, OSError):
        account = "unknown"
    return f"{OPERATOR} ({account})"


@dataclass
class RunSummary:
    """What one run of one job did (AUT-03)."""

    job: str
    started_utc: datetime
    finished_utc: datetime | None = None
    ingested: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    reports: list[str] = field(default_factory=list)
    backups: list[str] = field(default_factory=list)
    config_sha256: str = ""

    def error(self, where: str, message: str) -> None:
        """Record an error; the run goes on."""
        self.errors.append({"where": where, "error": message})
        log.error("%s: %s", where, message)

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready form."""
        return {
            "job": self.job,
            "started_utc": self.started_utc.isoformat(),
            "finished_utc": None if self.finished_utc is None else self.finished_utc.isoformat(),
            "software_version": __version__,
            "config_sha256": self.config_sha256,
            "host": socket.gethostname(),
            "account": scheduler_identity(),
            "ingested": self.ingested,
            "skipped": self.skipped,
            "errors": self.errors,
            "reports": self.reports,
            "backups": self.backups,
        }

    def brief(self) -> dict[str, Any]:
        """The short form kept in the status file."""
        return {
            "job": self.job,
            "started_utc": self.started_utc.isoformat(),
            "errors": len(self.errors),
            "error_list": [f"{e['where']}: {e['error']}" for e in self.errors],
            "files": len(self.ingested),
            "reports": len(self.reports),
        }


class RunLockedError(RuntimeError):
    """Another run holds the lock."""


def state_dir(cfg: Config) -> Path:
    """Folder that holds the run state, logs, and summaries."""
    return cfg.settings.output_root / "_powerwidget"


# ------------------------------------------------------------------- state
def load_state(cfg: Config, now: datetime) -> dict[str, Any]:
    """The saved state, created on first use."""
    path = state_dir(cfg) / "state.json"
    state: dict[str, Any] = (
        json.loads(path.read_text("utf-8")) if path.exists() else {"created": now.isoformat()}
    )
    state.setdefault("created", now.isoformat())
    state.setdefault("jobs", {})
    state.setdefault("files", {})
    state.setdefault("last_runs", {})
    return state


def save_state(cfg: Config, state: dict[str, Any]) -> None:
    """Write the state atomically."""
    path = state_dir(cfg) / "state.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def _file_key(path: Path, stat: os.stat_result) -> str:
    return f"{path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}"


def config_fingerprint(cfg: Config, auto: Automation) -> str:
    """Changes when any configuration file that decides whether a file is accepted does."""
    parts = [
        auto.sha256,
        cfg.settings.sha256,
        *sorted(x.sha256 for x in cfg.mappings.values()),
        *sorted(x.sha256 for x in cfg.profiles.values()),
        *sorted(x.sha256 for x in cfg.methods.values()),
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]


def _handled(state: dict[str, Any], key: str, fingerprint: str) -> bool:
    """Whether a file needs no further attempt with this configuration."""
    done = state["files"].get(key)
    if done is None:
        return False
    outcome, _, tried_with = str(done).partition(":")
    return outcome not in ("rejected", "unassigned") or tried_with == fingerprint


class _Lock:
    def __init__(self, path: Path, now: datetime) -> None:
        self.path = path
        self.now = now

    def __enter__(self) -> _Lock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            try:
                taken = datetime.fromisoformat(json.loads(self.path.read_text("utf-8"))["since"])
            except (ValueError, KeyError, json.JSONDecodeError):
                taken = datetime.fromtimestamp(self.path.stat().st_mtime, tz=UTC)
            if self.now - taken < LOCK_STALE_AFTER:
                raise RunLockedError(f"another run has held {self.path} since {taken.isoformat()}")
            log.warning("removing stale lock %s from %s", self.path, taken.isoformat())
            self.path.unlink()
        try:
            handle = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:  # another run took it since the check above
            raise RunLockedError(f"another run has just taken {self.path}") from None
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(
                {"since": self.now.isoformat(), "pid": os.getpid(), "host": socket.gethostname()},
                stream,
            )
        return self

    def __exit__(self, *exc: object) -> None:
        self.path.unlink(missing_ok=True)


# ------------------------------------------------------------------ ingest
def candidates(watch: WatchFolder) -> Iterator[Path]:
    """Files in a watch folder that match its patterns."""
    if not watch.folder.is_dir():
        raise FileNotFoundError(f"watched folder {watch.folder} does not exist")
    files = watch.folder.rglob("*") if watch.recursive else watch.folder.iterdir()
    for path in sorted(files):
        if path.is_file() and any(
            fnmatch.fnmatch(path.name.lower(), p.lower()) for p in watch.patterns
        ):
            yield path


def assign_instrument(path: Path, watch: WatchFolder, cfg: Config) -> str:
    """The instrument of a file: from the watch folder, a name pattern, or the file content.

    Raises
    ------
    ValueError
        If no rule names exactly one instrument.
    """
    if watch.instrument:
        return watch.instrument
    text = str(path).replace("\\", "/").lower()
    for rule in watch.assign:
        if fnmatch.fnmatch(path.name.lower(), rule.pattern.lower()) or fnmatch.fnmatch(
            text, rule.pattern.lower()
        ):
            return rule.instrument
    from powerwidget.io import detect_mapping, read_file

    capture = read_file(path, detect_mapping(path, cfg.mappings))
    serial = capture.metadata.get("sensor_serial")
    found = [
        p.id
        for p in cfg.profiles.values()
        if serial is not None and p.power_meter.sensor_serial == str(serial)
    ]
    if len(found) != 1:
        raise ValueError(
            f"cannot tell the instrument: sensor serial {serial!r} matches "
            f"{len(found)} profiles; set instrument or assign in automation.yaml"
        )
    return found[0]


def run_ingest(
    db: Database, cfg: Config, auto: Automation, state: dict[str, Any], summary: RunSummary
) -> None:
    """Ingest new files from the watch folders; a bad file never stops the run (AUT-01, AUT-03)."""
    from powerwidget.api import issue_session_report
    from powerwidget.ingest import ingest

    wall = time.time()
    touched: set[int] = set()
    fingerprint = config_fingerprint(cfg, auto)
    for watch in auto.watch:
        try:
            files = list(candidates(watch))
        except OSError as exc:
            summary.error(str(watch.folder), str(exc))
            continue
        groups: dict[str, list[Path]] = {}
        keys: dict[Path, str] = {}
        for path in files:
            try:
                st = path.stat()
            except OSError as exc:
                summary.error(str(path), str(exc))
                continue
            key = _file_key(path, st)
            if _handled(state, key, fingerprint):
                continue
            if wall - st.st_mtime < watch.settle_seconds:
                summary.skipped.append({"file": str(path), "reason": "still being written"})
                continue
            try:
                inst = assign_instrument(path, watch, cfg)
            except Exception as exc:  # a file that cannot be read is reported, not fatal
                summary.error(str(path), str(exc))
                if not isinstance(exc, OSError):  # else try again at the next run
                    state["files"][key] = f"unassigned:{fingerprint}"
                continue
            groups.setdefault(inst, []).append(path)
            keys[path.resolve()] = key
        for inst, paths in groups.items():
            try:
                result = ingest(db, cfg, paths, instrument=inst, method_id=watch.method)
            except Exception as exc:
                summary.error(f"{watch.folder} ({inst})", f"{type(exc).__name__}: {exc}")
                continue
            for f in result.files:
                if not f.retry and not result.errors:
                    key = keys.get(Path(f.path).resolve(), str(f.path))
                    state["files"][key] = (
                        f"{f.status}:{fingerprint}" if f.status == "rejected" else f.status
                    )
                entry: dict[str, Any] = {"file": f.path, "instrument": inst, "result": f.status}
                if f.session_id is not None:
                    entry["session"] = f.session_id
                if f.status == "rejected":
                    summary.error(f.path, f.reason)
                else:
                    summary.ingested.append(entry)
            for e in result.errors:
                summary.error(f"{watch.folder} ({inst})", e)
            for w in result.warnings:
                log.warning("%s: %s", inst, w)
            touched.update(result.sessions_created + result.sessions_updated)
    if auto.session_reports:
        for sid in sorted(touched):
            try:
                pub, _ = issue_session_report(db, cfg, sid)
                summary.reports.append(str(pub.main))
            except Exception as exc:
                summary.error(f"session {sid} report", f"{type(exc).__name__}: {exc}")


def run_trend_reports(
    db: Database, cfg: Config, auto: Automation, now: datetime, summary: RunSummary
) -> None:
    """A trend report per instrument with data, over the last ``trend_days`` (REP-02)."""
    from powerwidget.api import issue_trend_report

    start: date = (now - timedelta(days=auto.trend_days)).date()
    for inst in db.instruments():
        if inst not in cfg.profiles:
            continue
        try:
            pub, _ = issue_trend_report(db, cfg, inst, start=start)
            summary.reports.append(str(pub.main))
        except Exception as exc:
            summary.error(f"{inst} trend report", f"{type(exc).__name__}: {exc}")


def run_backup(cfg: Config, auto: Automation, now: datetime, summary: RunSummary) -> None:
    """A verified database backup with retention (AUT-06)."""
    from powerwidget.automation.backup import BackupError, backup_database

    try:
        b = backup_database(cfg.settings.database, cfg.settings.backup_dir, auto.backup_keep, now)
    except (BackupError, OSError) as exc:
        summary.error("backup", str(exc))
        return
    summary.backups.append(str(b.path))
    for old in b.removed:
        log.info("retention removed %s", old)


# --------------------------------------------------------------------- run
def run_due(
    cfg: Config,
    auto: Automation,
    *,
    now: datetime | None = None,
    jobs: tuple[str, ...] | None = None,
    force: bool = False,
) -> list[RunSummary]:
    """Run the jobs that are due (or ``jobs``, with ``force``, whether due or not).

    Raises
    ------
    RunLockedError
        If another run is in progress.
    """
    now = now or datetime.now(UTC).replace(microsecond=0)
    folder = state_dir(cfg)
    folder.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(folder / "powerwidget.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    summaries: list[RunSummary] = []
    try:
        with _Lock(folder / "run.lock", now):
            state = load_state(cfg, now)
            first_seen = datetime.fromisoformat(state["created"])
            wanted = jobs or JOBS
            with Database(cfg.settings.database, scheduler_identity()) as db:
                for job in wanted:
                    last = state["jobs"].get(job)
                    last_run = datetime.fromisoformat(last) if last else None
                    local = now.astimezone()
                    due = auto.schedule(job).is_due(
                        local, last_run.astimezone() if last_run else None, first_seen.astimezone()
                    )
                    if not (force or due):
                        continue
                    summary = RunSummary(job, now, config_sha256=auto.sha256)
                    log.info("run %s started", job)
                    try:
                        if job == "ingest":
                            run_ingest(db, cfg, auto, state, summary)
                        elif job == "trend_report":
                            run_trend_reports(db, cfg, auto, now, summary)
                        else:
                            run_backup(cfg, auto, now, summary)
                    except Exception as exc:  # the run is logged even when it breaks
                        summary.error(job, f"{type(exc).__name__}: {exc}")
                        log.error(traceback.format_exc())
                    summary.finished_utc = datetime.now(UTC).replace(microsecond=0)
                    state["jobs"][job] = now.isoformat()
                    state["last_runs"][job] = summary.brief()
                    _write_summary(folder, summary)
                    log.info(
                        "run %s finished: %d file(s), %d report(s), %d error(s)",
                        job,
                        len(summary.ingested),
                        len(summary.reports),
                        len(summary.errors),
                    )
                    summaries.append(summary)
                save_state(cfg, state)
                if summaries:
                    # The latest run of every job, so that a failed nightly backup is
                    # not cleared from the alert by the next ingest a few minutes later.
                    ran = {s.job for s in summaries}
                    latest = [
                        state["last_runs"][job]
                        for job in JOBS
                        if job in state["last_runs"]
                        and (job in ran or auto.schedule(job).kind != "off")
                    ]
                    _write_status(db, cfg, now, latest)
    finally:
        log.removeHandler(handler)
        handler.close()
    return summaries


def _write_summary(folder: Path, summary: RunSummary) -> Path:
    from powerwidget.report.paths import unique

    runs = folder / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    path = unique(runs / f"{summary.started_utc:%Y%m%dT%H%M%SZ}_{summary.job}.json")
    path.write_text(json.dumps(summary.to_dict(), indent=2), encoding="utf-8")
    return path


def _write_status(
    db: Database, cfg: Config, now: datetime, last_runs: list[dict[str, Any]]
) -> None:
    from powerwidget.api import write_status

    folder = cfg.settings.output_root / "status"
    for inst in sorted(cfg.profiles):
        write_status(db, cfg, inst, folder, now=now, last_runs=last_runs)
