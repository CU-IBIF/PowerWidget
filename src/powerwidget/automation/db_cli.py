"""Command-line commands that use the results database (UI-02).

Each command opens the database named in ``settings.yaml`` (or
``--database``) as the operator given by ``--operator``, the
``POWERWIDGET_OPERATOR`` environment variable, or the logged-in account
(QA-01).
"""

from __future__ import annotations

import argparse
import getpass
import os
from datetime import datetime
from pathlib import Path
from typing import TextIO

from powerwidget.errors import ConfigError
from powerwidget.ingest import ingest, recompute
from powerwidget.settings import Config, load_config
from powerwidget.tracking.metrics import METRICS
from powerwidget.tracking.store import EVENT_KINDS, Database


def config_of(args: argparse.Namespace) -> Config:
    """The configuration folder from ``--config``, ``POWERWIDGET_CONFIG``, or ``./config``."""
    return load_config(Path(args.config or os.environ.get("POWERWIDGET_CONFIG") or "config"))


def operator_of(args: argparse.Namespace) -> str:
    """Who acts (QA-01)."""
    return (
        getattr(args, "operator", None)
        or os.environ.get("POWERWIDGET_OPERATOR")
        or getpass.getuser()
    )


def open_db(args: argparse.Namespace, cfg: Config) -> Database:
    """Open the database for this command."""
    path = Path(args.database) if getattr(args, "database", None) else cfg.settings.database
    return Database(path, operator_of(args))


def local(t: datetime, tz: str | None) -> str:
    """A stored time as shown to people: in the instrument's zone when known."""
    if t.tzinfo is None:
        return t.strftime("%Y-%m-%d %H:%M:%S")
    if tz:
        from powerwidget.io.values import zone

        return t.astimezone(zone(tz)).strftime("%Y-%m-%d %H:%M:%S %Z")
    return t.strftime("%Y-%m-%d %H:%M:%S UTC")


# ------------------------------------------------------------------ commands
def cmd_ingest(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Ingest files and folders into the database (IMP-01, IMP-09)."""
    cfg = config_of(args)
    with open_db(args, cfg) as db:

        def progress(done: int, total: int, name: str) -> None:
            if args.progress and name:
                print(f"[{done + 1}/{total}] {name}", file=err)

        summary = ingest(
            db,
            cfg,
            args.paths,
            instrument=args.instrument,
            method_id=args.method,
            mapping_id=args.mapping,
            recursive=not args.no_recursive,
            progress=progress,
        )
    for line in summary.lines():
        print(line, file=out)
    return 1 if summary.rejected else 0


def cmd_sessions(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """List sessions."""
    cfg = config_of(args)
    with open_db(args, cfg) as db:
        rows = db.sessions(args.instrument)
        excluded = db.exclusions()
        print(f"{'ID':>4}  {'Instrument':<10} {'Start':<23} Files  Lasers  Method", file=out)
        for s in rows:
            measured = sum(1 for v in s.lasers.values() if v["measured"])
            method = f"{s.method_id} rev {s.method_revision}" if s.method_id else "-"
            flag = "  [excluded]" if (s.id, None) in excluded else ""
            print(
                f"{s.id:>4}  {s.instrument:<10} {local(s.start, s.timezone):<23} "
                f"{len(db.session_files(s.id)):>5}  {measured:>2}/{len(s.lasers):<3}  "
                f"{method}{flag}",
                file=out,
            )
    return 0


def cmd_show(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Show one session: metadata, files, metrics, warnings."""
    cfg = config_of(args)
    with open_db(args, cfg) as db:
        s = db.session(args.session)
        print(
            f"Session {s.id}: {s.instrument}  {local(s.start, s.timezone)} – "
            f"{local(s.end, s.timezone)}",
            file=out,
        )
        method = (
            f"{s.method_id} rev {s.method_revision} ({(s.method_sha256 or '')[:12]}) "
            f"[{s.method_status}]"
            if s.method_id
            else "none"
        )
        print(f"Method: {method}; plane {s.plane}", file=out)
        print(
            f"Computation {s.computation_id} by {s.software_version} on "
            f"{s.computed_at:%Y-%m-%d %H:%M} UTC; settings {s.settings_sha256[:12]}",
            file=out,
        )
        print("Metadata:", file=out)
        for k, (v, origin, who) in db.metadata(s.id).items():
            print(f"  {k:<20} {v}  ({origin}{', ' + who if origin == 'user' else ''})", file=out)
        print("Files:", file=out)
        for f in db.session_files(s.id):
            print(f"  {f.name}  {f.sha256[:16]}  {f.mapping}", file=out)
        print("Metrics:", file=out)
        for m in db.metrics(s.id):
            sp = "" if m.set_point is None else f" @ {m.set_point:g} %"
            label = METRICS[m.metric].label
            print(
                f"  {m.laser:<5}{sp:<10} {label:<28} {m.value:.6g} {m.unit}  (n={m.n})", file=out
            )
        for lid, info in s.lasers.items():
            if not info["measured"]:
                note = "not measured" if info["expected"] else "not measured (not in method)"
                print(f"  {lid:<5} {note}", file=out)
        for (sid, laser), reason in db.exclusions().items():
            if sid == s.id:
                print(
                    f"EXCLUDED {'session' if laser is None else 'laser ' + laser}: {reason}",
                    file=out,
                )
        for w in s.warnings:
            print(f"WARNING: {w}", file=out)
    return 0


def cmd_recompute(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Compute sessions again from their stored readings."""
    cfg = config_of(args)
    with open_db(args, cfg) as db:
        ids = recompute(db, cfg, args.instrument, reason=args.reason)
    print(f"Recomputed {len(ids)} session(s)", file=out)
    return 0


def cmd_metadata(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Enter or override a session metadata value (MDA-05)."""
    cfg = config_of(args)
    with open_db(args, cfg) as db:
        db.session(args.session)
        db.add_metadata(args.session, args.field, args.value, "user")
    print(
        f"Session {args.session}: {args.field} = {args.value} (user, {operator_of(args)})",
        file=out,
    )
    return 0


def cmd_exclude(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Exclude or re-include a session or one laser of it (TRK-08)."""
    cfg = config_of(args)
    exclude = args.command == "exclude"
    with open_db(args, cfg) as db:
        db.set_excluded(args.session, exclude, args.reason, laser=args.laser)
    what = (
        f"laser {args.laser} of session {args.session}"
        if args.laser
        else f"session {args.session}"
    )
    print(f"{'Excluded' if exclude else 'Re-included'} {what}", file=out)
    return 0


def cmd_event(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Add or list events (TRK-07)."""
    cfg = config_of(args)
    profile = cfg.profile(args.instrument)
    with open_db(args, cfg) as db:
        if args.event_command == "add":
            laser = profile.laser(args.laser).id if args.laser else None
            try:
                when = datetime.fromisoformat(args.date)
            except ValueError:
                raise ConfigError(
                    f"--date: expected YYYY-MM-DD[THH:MM], found {args.date!r}"
                ) from None
            eid = db.add_event(
                profile.id,
                args.kind,
                when,
                args.description,
                laser=laser,
                rebaseline=args.rebaseline,
            )
            print(
                f"Event {eid} recorded" + (" (new baseline)" if args.rebaseline else ""), file=out
            )
            return 0
        for e in db.events(profile.id):
            print(
                f"{e.id:>4}  {e.occurred_at:%Y-%m-%d}  {e.kind:<26} "
                f"{'laser ' + e.laser if e.laser else 'all lasers':<12} "
                f"{'REBASELINE ' if e.rebaseline else ''}{e.description}  ({e.entered_by})",
                file=out,
            )
    return 0


# ------------------------------------------------------------------ parser
def add_common(p: argparse.ArgumentParser) -> None:
    """Options shared by every database command."""
    p.add_argument(
        "--config", help="configuration folder (default: $POWERWIDGET_CONFIG or ./config)"
    )
    p.add_argument("--database", help="database file (default: from settings.yaml)")
    p.add_argument(
        "--operator", help="who acts (default: $POWERWIDGET_OPERATOR or the login name)"
    )


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the database commands to the CLI."""
    p = sub.add_parser("ingest", help="load files and folders into the database")
    p.add_argument("paths", nargs="+", help="files or folders")
    p.add_argument("--instrument", required=True, help="instrument profile id, e.g. lsm980")
    p.add_argument("--method", help="method id (default: the profile's)")
    p.add_argument("--mapping", help="mapping id (default: the profile's, else detect)")
    p.add_argument("--no-recursive", action="store_true", help="do not look in sub-folders")
    p.add_argument("--progress", action="store_true", help="print each file as it is read")
    add_common(p)
    p.set_defaults(func=cmd_ingest)

    p = sub.add_parser("sessions", help="list sessions")
    p.add_argument("--instrument")
    add_common(p)
    p.set_defaults(func=cmd_sessions)

    p = sub.add_parser("show", help="show one session")
    p.add_argument("session", type=int)
    add_common(p)
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("recompute", help="compute sessions again (after a settings change)")
    p.add_argument("--instrument")
    p.add_argument("--reason", required=True, help="why, recorded with each computation")
    add_common(p)
    p.set_defaults(func=cmd_recompute)

    p = sub.add_parser("metadata", help="enter or override a session metadata value")
    p.add_argument("session", type=int)
    p.add_argument("field", help="e.g. operator, objective, sensor_serial")
    p.add_argument("value")
    add_common(p)
    p.set_defaults(func=cmd_metadata)

    for name, text in (("exclude", "exclude a session or laser"), ("include", "re-include it")):
        p = sub.add_parser(name, help=f"{text} from statistics")
        p.add_argument("session", type=int)
        p.add_argument("--laser", help="one laser only")
        p.add_argument("--reason", required=True)
        add_common(p)
        p.set_defaults(func=cmd_exclude)

    p = sub.add_parser("event", help="record or list events (service, laser change, …)")
    esub = p.add_subparsers(dest="event_command", required=True)
    pa = esub.add_parser("add", help="record an event")
    pa.add_argument("--instrument", required=True)
    pa.add_argument("--kind", required=True, choices=EVENT_KINDS)
    pa.add_argument("--date", required=True, help="YYYY-MM-DD or YYYY-MM-DDTHH:MM")
    pa.add_argument("--description", required=True)
    pa.add_argument("--laser", help="one laser (default: the whole instrument)")
    pa.add_argument("--rebaseline", action="store_true", help="start a new baseline here")
    add_common(pa)
    pa.set_defaults(func=cmd_event)
    pl = esub.add_parser("list", help="list events")
    pl.add_argument("--instrument", required=True)
    add_common(pl)
    pl.set_defaults(func=cmd_event)


# ------------------------------------------------------------------ reports and exports (M2/M3)
def cmd_report(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Issue a session or trend report (REP-01, REP-02)."""
    from powerwidget.exports import parse_day
    from powerwidget.report.publish import publish
    from powerwidget.report.session import build_session_report, session_json
    from powerwidget.report.trend import build_trend_report
    from powerwidget.tracking.store import utc_now

    cfg = config_of(args)
    formats = tuple(f.strip() for f in args.format.split(","))
    with open_db(args, cfg) as db:
        if args.report_command == "session":
            s = db.session(args.session)
            rep, _ = build_session_report(db, cfg, args.session)
            pub = publish(
                db,
                cfg,
                rep,
                kind="session",
                subject=f"{s.instrument}/{s.id}",
                template="session_report",
                when=s.start,
                instrument=s.instrument,
                session=s.id,
                formats=formats,
                extra={"json": session_json(db, cfg, s.id)},
            )
        else:
            profile = cfg.profile(args.instrument)
            rep, _ = build_trend_report(
                db,
                cfg,
                profile.id,
                laser=args.laser,
                start=parse_day(args.start),
                end=parse_day(args.end),
            )
            subject = profile.id + (f"/{args.laser}" if args.laser else "")
            pub = publish(
                db,
                cfg,
                rep,
                kind="trend",
                subject=subject,
                template="trend_report",
                when=utc_now(),
                instrument=profile.id,
                laser=args.laser,
                formats=formats,
            )
    status = rep.status.value if rep.status else "-"
    print(f"Report {pub.report_id} (issue {pub.version}), status {status}:", file=out)
    for p in pub.files.values():
        print(f"  {p}", file=out)
    return 0


def cmd_export(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Export readings and metrics as CSV or XLSX (REP-04)."""
    from powerwidget.exports import export_tables, parse_day
    from powerwidget.report.paths import render, token_values
    from powerwidget.tracking.store import utc_now

    cfg = config_of(args)
    profile = cfg.profile(args.instrument)
    lasers = [profile.laser(x).id for x in args.laser] if args.laser else None
    if args.output:
        base = Path(args.output)
    else:
        values = token_values(instrument=profile.id, when=utc_now(), kind="export")
        base = render(cfg.settings.templates["export"], cfg.settings.output_root, values)
    with open_db(args, cfg) as db:
        written = export_tables(
            db,
            profile.id,
            base,
            fmt=args.format,
            lasers=lasers,
            start=parse_day(args.start),
            end=parse_day(args.end),
        )
    for p in written:
        print(f"Wrote {p}", file=out)
    return 0


def cmd_bundle(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Export or import a bundle to move results between machines (TRK-11)."""
    from powerwidget.exports import export_bundle, import_bundle

    cfg = config_of(args)
    with open_db(args, cfg) as db:
        if args.bundle_command == "export":
            path = export_bundle(db, Path(args.folder), args.instrument)
            print(f"Wrote {path}", file=out)
        else:
            counts = import_bundle(db, cfg, Path(args.folder))
            print(", ".join(f"{k}: {v}" for k, v in counts.items()), file=out)
    return 0


def cmd_status(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Write the QA status file (REP-08) and print it."""
    from powerwidget.api import write_status

    cfg = config_of(args)
    instruments = [args.instrument] if args.instrument else sorted(cfg.profiles)
    folder = Path(args.folder) if args.folder else cfg.settings.output_root / "status"
    worst = 0
    with open_db(args, cfg) as db:
        for inst in instruments:
            path, alert = write_status(db, cfg, inst, folder)
            import json as _json

            data = _json.loads(path.read_text(encoding="utf-8"))
            print(f"{inst}: {data['overall']}  ({path})", file=out)
            for c in data["configurations"]:
                print(f"  {c['laser']:<5} {c['status']:<14} {'; '.join(c['reasons'])}", file=out)
            if alert:
                print(f"  ALERT written: {alert}", file=out)
                worst = 1
    return worst


def cmd_reports(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """List issued reports, or approve or reject one (QA-02)."""
    cfg = config_of(args)
    with open_db(args, cfg) as db:
        if args.command == "approve":
            db.approve(args.report, args.decision, args.meaning, args.comment or "")
            print(f"Report {args.report} {args.decision} by {db.actor}", file=out)
            return 0
        for r in db.reports(args.kind):
            decision = f"{r['decision']} by {r['signed_by']}" if r["decision"] else "not reviewed"
            print(
                f"{r['id']:>4}  {r['kind']:<8} {r['subject']:<14} issue {r['version']:<3} "
                f"{r['status']:<14} {decision:<28} {r['path']}",
                file=out,
            )
    return 0


def cmd_audit(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Export the audit trail for a date range (QA-06)."""
    import csv

    from powerwidget.exports import parse_day

    cfg = config_of(args)
    with open_db(args, cfg) as db:
        rows = db.audit_log(parse_day(args.start), parse_day(args.end))
        if args.output:
            path = Path(args.output)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(
                    fh,
                    fieldnames=["id", "at", "actor", "host", "action", "tbl", "row_id", "details"],
                )
                w.writeheader()
                w.writerows(rows)
            print(f"Wrote {len(rows)} entries to {path}", file=out)
        if args.report:
            from powerwidget.report import document as doc
            from powerwidget.report.publish import publish
            from powerwidget.report.session import branding
            from powerwidget.tracking.store import utc_now

            rep = doc.Report(
                title="PowerWidget audit trail",
                subtitle=f"{args.start or 'start'} to {args.end or 'latest'}; {len(rows)} entries",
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
            pub = publish(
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
            print(f"Wrote {pub.main}", file=out)
        if not args.output and not args.report:
            for r in rows:
                print(
                    f"{r['at']}  {r['actor']:<16} {r['action']:<20} "
                    f"{r['tbl']} {r['row_id'] or ''}",
                    file=out,
                )
    return 0


def cmd_lookup(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Look up the measured power of a laser (UI-07, MET-05)."""
    from powerwidget.api import latest_table, lookup

    cfg = config_of(args)
    with open_db(args, cfg) as db:
        if args.laser is None:
            for r in latest_table(db, cfg, args.instrument):
                sp = "–" if r["set_point_pct"] is None else f"{r['set_point_pct']:g} %"
                print(
                    f"{r['laser']:<5} {sp:>7}  {r['power_mw']:.5g} mW  session {r['session']} "
                    f"({local(r['measured_at'], cfg.profile(args.instrument).timezone)})",
                    file=out,
                )
            return 0
        at = datetime.fromisoformat(args.at) if args.at else None
        res = lookup(db, cfg, args.instrument, args.laser, args.set_point, at)
    if res is None:
        print("No valid measurement found", file=out)
        return 1
    sp = "" if res.set_point is None else f" at {res.set_point:g} %"
    print(
        f"{res.instrument} laser {res.laser}{sp}: {res.power_mw:.5g} mW, session {res.session_id} "
        f"({res.measured_at:%Y-%m-%d}), {res.status.value}",
        file=out,
    )
    return 0


def register_reports(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add report, export, status, approval, audit, and lookup commands."""
    p = sub.add_parser("report", help="issue a session or trend report (HTML and PDF)")
    rsub = p.add_subparsers(dest="report_command", required=True)
    ps = rsub.add_parser("session", help="report of one session")
    ps.add_argument("session", type=int)
    pt = rsub.add_parser("trend", help="trend report of an instrument")
    pt.add_argument("--instrument", required=True)
    pt.add_argument("--laser")
    pt.add_argument("--from", dest="start", help="YYYY-MM-DD")
    pt.add_argument("--to", dest="end", help="YYYY-MM-DD")
    for q in (ps, pt):
        q.add_argument("--format", default="html,pdf", help="html, pdf, or both (default)")
        add_common(q)
        q.set_defaults(func=cmd_report)

    p = sub.add_parser("export", help="export readings and metrics (CSV or XLSX)")
    p.add_argument("--instrument", required=True)
    p.add_argument("--laser", action="append", help="repeat for several lasers (default: all)")
    p.add_argument("--from", dest="start")
    p.add_argument("--to", dest="end")
    p.add_argument("--format", choices=("csv", "xlsx"), default="csv")
    p.add_argument("-o", "--output", help="file name without extension (default: template)")
    add_common(p)
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("bundle", help="move results between machines")
    bsub = p.add_subparsers(dest="bundle_command", required=True)
    pe = bsub.add_parser("export", help="write source files and a manifest to a folder")
    pe.add_argument("folder")
    pe.add_argument("--instrument")
    pi = bsub.add_parser("import", help="load a bundle written by 'bundle export'")
    pi.add_argument("folder")
    for q in (pe, pi):
        add_common(q)
        q.set_defaults(func=cmd_bundle)

    p = sub.add_parser("status", help="write and show the QA status file per instrument")
    p.add_argument("--instrument")
    p.add_argument("--folder", help="default: <output_root>/status")
    add_common(p)
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("reports", help="list issued reports")
    p.add_argument("--kind", choices=("session", "trend", "audit"))
    add_common(p)
    p.set_defaults(func=cmd_reports)
    p = sub.add_parser("approve", help="approve or reject an issued report")
    p.add_argument("report", type=int)
    p.add_argument("--decision", choices=("approved", "rejected"), required=True)
    p.add_argument("--meaning", required=True, help="e.g. 'reviewed and approved'")
    p.add_argument("--comment")
    add_common(p)
    p.set_defaults(func=cmd_reports)

    p = sub.add_parser("audit", help="show or export the audit trail")
    p.add_argument("--from", dest="start")
    p.add_argument("--to", dest="end")
    p.add_argument("-o", "--output", help="write CSV here")
    p.add_argument("--report", action="store_true", help="also issue an HTML/PDF report")
    add_common(p)
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("lookup", help="measured power of a laser (latest, or at a date)")
    p.add_argument("--instrument", required=True)
    p.add_argument("--laser", help="omit for the latest value of every laser")
    p.add_argument("--set-point", type=float)
    p.add_argument("--at", help="YYYY-MM-DD[THH:MM]: latest valid session on or before")
    add_common(p)
    p.set_defaults(func=cmd_lookup)
