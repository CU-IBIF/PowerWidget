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
        print(f"Session {s.id}: {s.instrument}  {local(s.start, s.timezone)} – "
              f"{local(s.end, s.timezone)}", file=out)  # fmt: skip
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
