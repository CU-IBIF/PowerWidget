"""Python API: headless operations behind the CLI and web interface (UI-04, UI-07, MET-05, REP-08).

Typical use::

    from pathlib import Path
    from powerwidget.api import open_workspace, lookup

    cfg, db = open_workspace(Path("config"), operator="J. Smith")
    with db:
        result = lookup(db, cfg, "lsm980", "488")
        print(result.power_mw, result.session_id, result.status)

Everything the web interface does is available here or in the modules it
names: :mod:`powerwidget.ingest`, :mod:`powerwidget.report.session`,
:mod:`powerwidget.report.trend`, :mod:`powerwidget.exports`,
:mod:`powerwidget.tracking.control`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from powerwidget.io.values import at_or_before, wall_time
from powerwidget.report.document import Status
from powerwidget.report.publish import Published
from powerwidget.settings import Config, load_config
from powerwidget.status import laser_status, session_status
from powerwidget.tracking.control import all_series, overdue
from powerwidget.tracking.store import Database


def open_workspace(config_dir: Path, operator: str) -> tuple[Config, Database]:
    """Load the configuration and open its database as ``operator``."""
    cfg = load_config(config_dir)
    return cfg, Database(cfg.settings.database, operator)


@dataclass(frozen=True)
class Lookup:
    """The measured power of a laser at a set point at a given date (UI-07)."""

    instrument: str
    laser: str
    set_point: float | None
    power_mw: float
    session_id: int
    measured_at: datetime
    status: Status
    method: str | None


def lookup(
    db: Database,
    cfg: Config,
    instrument: str,
    laser: str,
    set_point: float | None = None,
    at: datetime | None = None,
) -> Lookup | None:
    """The latest valid power on or before ``at`` (default: now), or ``None``.

    With no ``set_point``, the laser's only (or highest) recorded set point
    is used. Excluded sessions and lasers are skipped. A naive ``at`` is
    wall-clock time in the instrument's zone.
    """
    profile = cfg.profile(instrument)
    lid = profile.laser(re.sub(r"\s*nm$", "", laser.strip())).id
    excluded = db.exclusions()
    best = None
    for s in db.sessions(instrument):
        if at is not None and not at_or_before(s.start, at, profile.timezone):
            continue
        if (s.id, None) in excluded or (s.id, lid) in excluded:
            continue
        values = [m for m in db.metrics(s.id) if m.laser == lid and m.metric == "power_mw"]
        if set_point is not None:
            values = [m for m in values if m.set_point == set_point]
        if values:
            best = (s, max(values, key=lambda m: m.set_point or 0.0))
    if best is None:
        return None
    s, m = best
    status = laser_status(db, profile, s, lid, all_series(db, profile)).status
    return Lookup(instrument, lid, m.set_point, m.value, s.id, s.start, status, s.method_id)


def latest_table(db: Database, cfg: Config, instrument: str) -> list[dict[str, Any]]:
    """Latest valid power per laser and set point, for the quick reference (MET-05)."""
    profile = cfg.profile(instrument)
    excluded = db.exclusions()
    latest: dict[tuple[str, float | None], dict[str, Any]] = {}
    for s in db.sessions(instrument):
        if (s.id, None) in excluded:
            continue
        for m in db.metrics(s.id):
            if m.metric != "power_mw" or (s.id, m.laser) in excluded:
                continue
            latest[(m.laser, m.set_point)] = {
                "laser": m.laser,
                "set_point_pct": m.set_point,
                "power_mw": m.value,
                "session": s.id,
                "measured_at": s.start,
            }
    order = {laser.id: i for i, laser in enumerate(profile.lasers)}
    return sorted(
        latest.values(),
        key=lambda r: (
            order.get(r["laser"], 99),
            r["set_point_pct"] is None,
            r["set_point_pct"] or 0,
        ),
    )


# ------------------------------------------------------------------ status file (REP-08, AUT-05)
def status_document(
    db: Database,
    cfg: Config,
    instrument: str,
    *,
    now: datetime | None = None,
    last_runs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The QA status of an instrument in PSFWidget's status-file schema, plus overdue lasers."""
    now = now or datetime.now(UTC)
    profile = cfg.profile(instrument)
    series = all_series(db, profile)
    sessions = db.sessions(instrument)
    configurations = []
    statuses: list[Status] = []
    late = {o.laser: o for o in overdue(db, profile, now)}
    for laser in profile.lasers:
        last = None
        for s in sessions:
            if s.lasers.get(laser.id, {}).get("measured") and not db.is_excluded(s.id, laser.id):
                last = s
        if last is None:
            st, reasons, sid = Status.NOT_EVALUATED, ["never measured"], None
        else:
            ls = laser_status(db, profile, last, laser.id, series)
            st, reasons, sid = ls.status, list(ls.reasons), last.id
        if laser.id in late and last is not None:
            reasons.append(
                f"overdue: last valid session {late[laser.id].days:.0f} days ago (TRK-12)"
            )
            if st is Status.PASS:
                st = Status.WARNING
        statuses.append(st)
        configurations.append(
            {
                "configuration": f"{instrument} · {laser.id}",
                "laser": laser.id,
                "latest_session": sid,
                "status": st.value,
                "reasons": reasons,
                "overdue": laser.id in late,
            }
        )
    from powerwidget.report.document import worst

    runs = last_runs or []
    return {
        "tool": "powerwidget",
        "instrument": instrument,
        "updated_utc": now.isoformat(),
        "overall": worst(statuses).value,
        "run_errors": sum(int(r.get("errors", 0)) for r in runs),
        "configurations": configurations,
        "last_runs": runs,
    }


def write_status(
    db: Database,
    cfg: Config,
    instrument: str,
    folder: Path,
    *,
    now: datetime | None = None,
    last_runs: list[dict[str, Any]] | None = None,
) -> tuple[Path, Path | None]:
    """Write ``<instrument>_STATUS.json`` and, on a FAIL or run error, ``<instrument>_ALERT.txt``.

    The alert file is removed when the cause is gone. Returns both paths
    (the second ``None`` when there is no alert).
    """
    now = now or datetime.now(UTC)
    doc = status_document(db, cfg, instrument, now=now, last_runs=last_runs)
    folder.mkdir(parents=True, exist_ok=True)
    status_path = folder / f"{instrument}_STATUS.json"
    status_path.write_text(json.dumps(doc, indent=2, default=str), encoding="utf-8")
    alert_path = folder / f"{instrument}_ALERT.txt"
    failing = [c for c in doc["configurations"] if c["status"] == Status.FAIL.value]
    if not failing and not doc["run_errors"]:
        alert_path.unlink(missing_ok=True)
        return status_path, None
    lines = [f"PowerWidget alert, {instrument}, {now:%Y-%m-%d %H:%M UTC}", ""]
    for c in failing:
        lines.append(
            f"FAIL  {c['configuration']} (session {c['latest_session']}): "
            + "; ".join(c["reasons"])
        )
    for r in doc["last_runs"]:
        for e in r.get("error_list", []):
            lines.append(f"ERROR {e}")
    lines += ["", f"Details: {status_path}"]
    alert_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return status_path, alert_path


__all__ = [
    "Lookup",
    "latest_table",
    "lookup",
    "open_workspace",
    "session_status",
    "status_document",
    "write_status",
]


# ------------------------------------------------------------ issue outputs
def issue_session_report(
    db: Database, cfg: Config, session_id: int, formats: tuple[str, ...] = ("html", "pdf")
) -> tuple[Published, Status | None]:
    """Build and publish the report of one session (REP-01, QA-02)."""
    from powerwidget.report.publish import publish
    from powerwidget.report.session import build_session_report, session_json

    s = db.session(session_id)
    rep, _ = build_session_report(db, cfg, session_id)
    pub = publish(
        db,
        cfg,
        rep,
        kind="session",
        subject=f"{s.instrument}/{s.id}",
        template="session_report",
        when=wall_time(s.start, s.timezone),
        instrument=s.instrument,
        session=s.id,
        formats=formats,
        extra={"json": session_json(db, cfg, s.id)},
    )
    return pub, rep.status


def issue_trend_report(
    db: Database,
    cfg: Config,
    instrument: str,
    *,
    laser: str | None = None,
    start: date | None = None,
    end: date | None = None,
    formats: tuple[str, ...] = ("html", "pdf"),
) -> tuple[Published, Status | None]:
    """Build and publish a trend report (REP-02)."""
    from powerwidget.report.publish import publish
    from powerwidget.report.trend import build_trend_report
    from powerwidget.tracking.store import utc_now

    profile = cfg.profile(instrument)
    lid = profile.laser(laser).id if laser else None
    rep, _ = build_trend_report(db, cfg, profile.id, laser=lid, start=start, end=end)
    pub = publish(
        db,
        cfg,
        rep,
        kind="trend",
        subject=profile.id + (f"/{lid}" if lid else ""),
        template="trend_report",
        when=utc_now(),
        instrument=profile.id,
        laser=lid,
        formats=formats,
    )
    return pub, rep.status


def export_base(cfg: Config, instrument: str) -> Path:
    """Default export file name (without extension) from the ``export`` template.

    A free name is used, so an earlier export is never overwritten (REP-05).
    """
    from powerwidget.exports import EXPORT_ENDINGS
    from powerwidget.report.paths import render, token_values
    from powerwidget.tracking.store import utc_now

    values = token_values(instrument=instrument, when=utc_now(), kind="export")
    base = render(cfg.settings.templates["export"], cfg.settings.output_root, values)
    free, n = base, 1
    while any(free.with_name(free.name + end).exists() for end in EXPORT_ENDINGS):
        n += 1
        free = base.with_name(f"{base.name}_{n}")
    return free


AUDIT_COLUMNS = ("id", "at", "actor", "host", "action", "tbl", "row_id", "details")


def write_audit_csv(rows: list[dict[str, Any]], path: Path) -> Path:
    """Write audit entries as CSV (QA-06)."""
    import csv

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(AUDIT_COLUMNS), extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return path


def issue_audit_report(
    db: Database, cfg: Config, start: date | None = None, end: date | None = None
) -> Published:
    """Publish the audit trail for a date range as HTML and PDF (QA-06)."""
    from powerwidget.report import document as doc
    from powerwidget.report.publish import publish
    from powerwidget.report.session import branding
    from powerwidget.tracking.store import utc_now

    rows = db.audit_log(start, end)
    rep = doc.Report(
        title="PowerWidget audit trail",
        subtitle=f"{start or 'start'} to {end or 'latest'}; {len(rows)} entries",
        status=None,
        generated_utc=utc_now(),
        blocks=(
            doc.Table(
                ("When (UTC)", "Who", "Host", "Action", "Record"),
                tuple(
                    (
                        r["at"],
                        r["actor"],
                        r["host"],
                        r["action"],
                        f"{r['tbl']} {r['row_id'] or ''}",
                    )
                    for r in rows
                ),
            ),
        ),
        branding=branding(cfg),
    )
    return publish(
        db,
        cfg,
        rep,
        kind="audit",
        subject="audit",
        template="export",
        when=utc_now(),
        instrument="all",
        formats=("html", "pdf"),
    )
