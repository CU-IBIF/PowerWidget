"""Commands for unattended operation and GLP: ``run``, ``backup``, ``selftest`` (UI-02)."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

from powerwidget.automation.db_cli import add_common, config_of


def cmd_run(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Run the jobs that are due (AUT-01 … AUT-06); exit 1 if any job reported errors."""
    from powerwidget.automation.backup import is_network_path, lower_priority
    from powerwidget.automation.config import load_automation
    from powerwidget.automation.runner import JOBS, RunLockedError, run_due

    cfg = config_of(args)
    auto = load_automation(cfg, Path(args.automation) if args.automation else None)
    if is_network_path(cfg.settings.database):
        print(
            f"The database {cfg.settings.database} is on a network share; keep it on a local "
            "disk (NFR-10).",
            file=err,
        )
        return 2
    if auto.low_priority and not args.normal_priority:
        lower_priority()
    jobs = tuple(args.job) if args.job else None
    if jobs and not set(jobs) <= set(JOBS):
        print(f"unknown job; choose from {', '.join(JOBS)}", file=err)
        return 2
    try:
        summaries = run_due(cfg, auto, jobs=jobs, force=args.force)
    except RunLockedError as exc:
        print(f"Not run: {exc}", file=err)
        return 3
    if not summaries:
        print("Nothing due.", file=out)
    for s in summaries:
        print(
            f"{s.job}: {len(s.ingested)} file(s), {len(s.reports)} report(s), "
            f"{len(s.backups)} backup(s), {len(s.errors)} error(s)",
            file=out,
        )
        for e in s.errors:
            print(f"  ERROR {e['where']}: {e['error']}", file=out)
    return 1 if any(s.errors for s in summaries) else 0


def cmd_backup(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Make, verify, or test-restore a database backup (AUT-06)."""
    from powerwidget.automation.backup import BackupError, backup_database, restore_check, verify
    from powerwidget.automation.config import load_automation

    cfg = config_of(args)
    try:
        if args.backup_command == "verify":
            digest = verify(Path(args.file))
            print(f"{args.file}: OK (SHA-256 {digest})", file=out)
            return 0
        if args.backup_command == "restore-check":
            check = restore_check(Path(args.file), against=cfg.settings.database)
            print(json.dumps(check.counts, indent=2), file=out)
            for d in check.differences:
                print(f"DIFFERENCE {d}", file=out)
            print("Restore check passed" if check.passed else "Restore check FAILED", file=out)
            return 0 if check.passed else 1
        folder = Path(args.folder) if args.folder else cfg.settings.backup_dir
        keep = load_automation(cfg).backup_keep if args.keep is None else args.keep
        b = backup_database(cfg.settings.database, folder, keep, datetime.now(UTC))
    except BackupError as exc:
        print(f"Backup error: {exc}", file=err)
        return 1
    print(f"Wrote {b.path} (SHA-256 {b.sha256}, verified)", file=out)
    for old in b.removed:
        print(f"  removed by retention: {old.name}", file=out)
    return 0


def cmd_selftest(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Run the IQ/OQ self-test and write its record (QA-05)."""
    from powerwidget.automation.selftest import selftest

    if args.output:
        folder: Path | None = Path(args.output)
    else:
        try:
            folder = config_of(args).settings.output_root / "selftest"
        except Exception:  # no configuration: write next to where it was run
            folder = Path("selftest")
    passed, record, files = selftest(folder)
    for c in record["checks"]:
        print(f"{'PASS' if c['passed'] else 'FAIL'}  {c['name']}: {c['detail']}", file=out)
    print(f"Self-test {record['result']}", file=out)
    for p in files.values():
        print(f"  {p}", file=out)
    return 0 if passed else 1


def register_ops(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the run, backup, and selftest commands."""
    p = sub.add_parser(
        "run", help="run the scheduled jobs that are due (for cron / Task Scheduler)"
    )
    p.add_argument("--automation", help="automation file (default: config/automation.yaml)")
    p.add_argument(
        "--job", action="append", help="ingest, trend_report, or backup (repeatable; default: all)"
    )
    p.add_argument("--force", action="store_true", help="run the jobs even if they are not due")
    p.add_argument("--normal-priority", action="store_true", help="do not lower the priority")
    add_common(p)
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("backup", help="back up the database (verified, with retention)")
    p.add_argument("--folder", help="default: backup_dir in settings.yaml")
    p.add_argument("--keep", type=int, help="newest backups kept (default: automation.yaml)")
    bsub = p.add_subparsers(dest="backup_command")
    pv = bsub.add_parser("verify", help="check a backup's integrity and SHA-256")
    pv.add_argument("file")
    pr = bsub.add_parser("restore-check", help="restore a backup to a temporary copy and compare")
    pr.add_argument("file")
    for q in (p, pv, pr):
        add_common(q)
        q.set_defaults(func=cmd_backup)

    p = sub.add_parser("selftest", help="installation and operational qualification (IQ/OQ)")
    p.add_argument(
        "-o", "--output", help="folder for the record (default: <output_root>/selftest)"
    )
    add_common(p)
    p.set_defaults(func=cmd_selftest)
