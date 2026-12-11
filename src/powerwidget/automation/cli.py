"""Command-line interface (UI-02).

Commands available in M0:

``powerwidget inspect FILE``
    Show how a file is read: mapping, header metadata, readings, warnings,
    without storing anything (INPUT_FORMAT §4).
``powerwidget summarize PATH... --instrument ID [--method ID]``
    Read files or folders, group them into sessions, and print per-laser
    power, stability, and checks against the method; optional CSV/JSON.
``powerwidget method sheet METHOD [-o FILE]``
    Write the printable method sheet for data collection days (REP-10).
``powerwidget check-config``
    Load every mapping, instrument profile, and method and check references.

Exit status: 0 success, 1 a file was refused or a check failed, 2 a usage or
configuration error.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import json
import sys
from collections.abc import Iterable, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any, TextIO

from powerwidget.__about__ import __version__
from powerwidget.errors import ConfigError, FileRejected, PowerWidgetError
from powerwidget.io import detect_mapping, read_file
from powerwidget.mappings import Mapping, load_mappings
from powerwidget.methods import Method, load_methods
from powerwidget.methods.sheet import render_method_sheet
from powerwidget.metrics.power import METRIC_VERSION
from powerwidget.model import Capture
from powerwidget.profiles import Profile, load_profiles
from powerwidget.sessions import Session, build_sessions

DATA_SUFFIXES = {".csv", ".txt"}


def _config_dir(arg: str | None) -> Path:
    from powerwidget.settings import default_config_dir

    return default_config_dir(arg)


def _files(paths: Iterable[str]) -> list[Path]:
    out: list[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            out.extend(
                sorted(
                    f for f in p.rglob("*") if f.is_file() and f.suffix.lower() in DATA_SUFFIXES
                )
            )
        elif p.is_file():
            out.append(p)
        else:
            raise FileNotFoundError(f"{p}: no such file or folder")
    return out


def _fmt(v: float | None, digits: int = 4) -> str:
    return "–" if v is None else f"{v:.{digits}g}"


def _mapping_for(path: Path, mappings: dict[str, Mapping], wanted: str | None) -> Mapping:
    if wanted is None:
        return detect_mapping(path, mappings)
    if wanted in mappings:
        return mappings[wanted]
    raise ConfigError(f"unknown mapping {wanted!r}; known: {sorted(mappings)}")


# ---------------------------------------------------------------- inspect
def cmd_inspect(args: argparse.Namespace, out: TextIO) -> int:
    """Show how one file is read."""
    cfg = _config_dir(args.config)
    mappings = load_mappings(cfg if cfg.is_dir() else None)
    path = Path(args.file)
    mapping = _mapping_for(path, mappings, args.mapping)
    cap = read_file(path, mapping, timezone=args.timezone)
    print(
        f"File:     {cap.source.name}  ({cap.source.size} bytes, SHA-256 {cap.source.sha256})",
        file=out,
    )
    print(
        f"Mapping:  {mapping.id} v{mapping.version} ({mapping.source}); encoding {cap.encoding}",
        file=out,
    )
    print(f"Measured: {cap.measured_at.isoformat() if cap.measured_at else 'unknown'}", file=out)
    print("Metadata:", file=out)
    for k, v in cap.metadata.items():
        print(f"  {k:<22} {v}", file=out)
    for k, v in cap.attributes.items():
        print(f"  {k:<22} {v}   (unmapped, kept)", file=out)
    print(f"Readings: {len(cap.readings)}; lasers {', '.join(cap.lasers)}", file=out)
    for r in cap.readings[: args.rows]:
        t = "" if r.elapsed_s is None else f"t={r.elapsed_s:8.3f} s  "
        sp = "" if r.set_point is None else f"set point {r.set_point:g} %  "
        orig = f"({r.original_value:g} {r.original_unit})"
        print(f"  line {r.row:>4}  {t}{sp}laser {r.laser}  {r.power_mw:.6g} mW  {orig}", file=out)
    if len(cap.readings) > args.rows:
        print(f"  … {len(cap.readings) - args.rows} more", file=out)
    for w in cap.warnings:
        print(f"WARNING: {w}", file=out)
    return 0


# ---------------------------------------------------------------- summarize
def _read_all(
    files: Sequence[Path],
    mappings: dict[str, Mapping],
    profile: Profile,
    wanted: str | None,
    err: TextIO,
) -> tuple[list[Capture], list[str]]:
    caps: list[Capture] = []
    refused: list[str] = []
    for f in files:
        try:
            mapping = _mapping_for(f, mappings, wanted or profile.mapping)
            caps.append(read_file(f, mapping, timezone=profile.timezone))
        except FileRejected as exc:
            refused.append(str(exc))
            print(f"REFUSED {exc}", file=err)
    return caps, refused


def session_rows(session: Session) -> list[dict[str, Any]]:
    """Flat rows (one per laser and set point) for CSV export, with provenance (QA-03, QA-04)."""
    method = session.method
    rows = []
    files = {c.source.name: c for c in session.captures}
    for lr in session.lasers:
        base = {
            "instrument": session.profile.id,
            "session_start": session.start.isoformat(),
            "laser": lr.laser.id,
            "wavelength_nm": lr.laser.wavelength_nm,
            "expected": lr.expected,
            "measured": lr.measured,
        }
        prov = {
            "method_id": method.id if method else "",
            "method_revision": method.revision if method else "",
            "method_sha256": method.sha256 if method else "",
            "profile_sha256": session.profile.sha256,
            "metric_version": METRIC_VERSION,
            "software_version": __version__,
        }
        if not lr.points:
            rows.append({**base, "status": "not measured", **prov})
            continue
        for p in lr.points:
            s = p.stats
            caps = [files[f] for f in p.files]
            rows.append(
                {
                    **base,
                    "status": "zero reading" if p.is_zero else "measured",
                    "set_point_pct": p.set_point,
                    "set_point_origin": p.set_point_origin or "",
                    "n": s.n if s else 0,
                    "mean_mw": s.mean_mw if s else None,
                    "sd_mw": s.sd_mw if s else None,
                    "cv_pct": s.cv_pct if s else None,
                    "peak_to_peak_pct": s.peak_to_peak_pct if s else None,
                    "min_mw": s.min_mw if s else None,
                    "max_mw": s.max_mw if s else None,
                    "drift_pct_per_min": s.drift_pct_per_min if s else None,
                    "duration_s": s.duration_s if s else None,
                    "resolution_mw": s.resolution_mw if s else None,
                    "n_warmup_excluded": s.n_warmup if s else 0,
                    "n_below_floor": s.n_below_floor if s else 0,
                    "meter_wavelength_nm": ";".join(
                        sorted({f"{c.metadata.get('meter_wavelength', '')}" for c in caps})
                    ),
                    "sensor_serial": ";".join(
                        sorted({f"{c.metadata.get('sensor_serial', '')}" for c in caps})
                    ),
                    "files": ";".join(p.files),
                    "file_sha256": ";".join(c.source.sha256 for c in caps),
                    "mapping": ";".join(
                        sorted(
                            {
                                f"{c.mapping_id} v{c.mapping_version} {c.mapping_sha256}"
                                for c in caps
                            }
                        )
                    ),
                    **prov,
                }
            )
    return rows


_COLUMNS = (
    "Laser",
    "Set pt %",
    "Mean mW",
    "SD mW",
    "CV %",
    "P-P %",
    "Drift %/min",
    "n",
    "Dur s",
    "Step mW",
)
_WIDTHS = (-6, 8, 10, 9, 7, 7, 11, 4, 6, 8)  # negative: left-aligned


def _row(*cells: str) -> str:
    return "  " + " ".join(
        f"{c:<{-w}}" if w < 0 else f"{c:>{w}}" for c, w in zip(cells, _WIDTHS, strict=True)
    )


def _print_session(i: int, s: Session, out: TextIO) -> None:
    local = "" if s.start.tzinfo else " (local time, zone not set)"
    when = f"{s.start:%Y-%m-%d %H:%M:%S} – {s.end:%H:%M:%S}{local}"
    print(f"\nSession {i}: {s.profile.name} [{s.profile.id}]  {when}", file=out)
    print(
        f"  Files: {len(s.captures)}; sensor serial {', '.join(s.sensor_serials) or 'unknown'}",
        file=out,
    )
    if s.method:
        print(f"  Method: {s.method.label} [{s.method.status}]", file=out)
    else:
        print("  Method: none given (set points and meter settings not checked)", file=out)
    print(_row(*_COLUMNS) + "  File", file=out)
    for lr in s.lasers:
        if not lr.points:
            note = "not measured" + ("" if lr.expected else " (not in method)")
            print(f"  {lr.laser.id:<6} {note}", file=out)
            continue
        for p in lr.points:
            st = p.stats
            sp = (
                "–"
                if p.set_point is None
                else f"{p.set_point:g}" + ("*" if p.set_point_origin == "method" else "")
            )
            if st is None:
                print(f"  {lr.laser.id:<6} {sp:>8} no usable readings", file=out)
                continue
            cells = _row(
                lr.laser.id,
                sp,
                f"{st.mean_mw:.5g}",
                _fmt(st.sd_mw, 3),
                _fmt(st.cv_pct, 3),
                _fmt(st.peak_to_peak_pct, 3),
                _fmt(st.drift_pct_per_min, 3),
                str(st.n),
                _fmt(st.duration_s, 3),
                _fmt(st.resolution_mw, 2),
            )
            zero = "  [zero]" if p.is_zero else ""
            print(f"{cells}  {', '.join(p.files)}{zero}", file=out)
        if lr.linearity:
            li = lr.linearity
            fit = f"{li.slope_mw_per_pct:.4g} mW/%, R² {li.r_squared:.5f}"
            print(
                f"  {'':<6} linearity: {fit}, max deviation {li.max_deviation_pct:.3g} %", file=out
            )
    print(
        "  Step mW: smallest difference between readings (meter digitisation);"
        " a CV near it is at the meter's limit",
        file=out,
    )
    if any(p.set_point_origin == "method" for lr in s.lasers for p in lr.points):
        print("  * set point taken from the method", file=out)
    for w in s.warnings:
        print(f"  WARNING: {w}", file=out)


def _jsonable(s: Session) -> dict[str, Any]:
    return {
        "instrument": s.profile.id,
        "profile_sha256": s.profile.sha256,
        "method": None
        if s.method is None
        else {
            "id": s.method.id,
            "revision": s.method.revision,
            "sha256": s.method.sha256,
            "status": s.method.status,
        },
        "start": s.start.isoformat(),
        "end": s.end.isoformat(),
        "files": [
            {
                "name": c.source.name,
                "sha256": c.source.sha256,
                "mapping": c.mapping_id,
                "metadata": c.metadata,
            }
            for c in s.captures
        ],
        "lasers": [
            {
                "laser": lr.laser.id,
                "measured": lr.measured,
                "expected": lr.expected,
                "zero_mw": lr.zero_mw,
                "linearity": None if lr.linearity is None else asdict(lr.linearity),
                "points": [
                    {
                        "set_point_pct": p.set_point,
                        "set_point_origin": p.set_point_origin,
                        "files": list(p.files),
                        "is_zero": p.is_zero,
                        "stats": None if p.stats is None else asdict(p.stats),
                    }
                    for p in lr.points
                ],
            }
            for lr in s.lasers
        ],
        "warnings": list(s.warnings),
        "software_version": __version__,
        "metric_version": METRIC_VERSION,
    }


def cmd_summarize(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Read files into sessions and print per-laser results."""
    cfg = _config_dir(args.config)
    profiles = load_profiles(cfg)
    if args.instrument not in profiles:
        known = sorted(profiles)
        raise ConfigError(f"unknown instrument {args.instrument!r}; profiles in {cfg}: {known}")
    profile = profiles[args.instrument]
    method: Method | None = None
    if args.method:
        methods = load_methods(cfg)
        if args.method not in methods:
            raise ConfigError(
                f"unknown method {args.method!r}; methods in {cfg / 'methods'}: {sorted(methods)}"
            )
        method = methods[args.method]
        if method.instrument != profile.id:
            raise ConfigError(
                f"method {method.id} is for {method.instrument!r}, not {profile.id!r}"
            )
    mappings = load_mappings(cfg)
    files = _files(args.paths)
    if not files:
        print("No data files found.", file=err)
        return 1
    caps, refused = _read_all(files, mappings, profile, args.mapping, err)
    sessions, problems = build_sessions(caps, profile, method)
    for p in problems:
        print(f"REFUSED {p}", file=err)
    n_refused = len(refused) + len(problems)
    print(
        f"{len(files)} file(s): {len(caps)} read, {n_refused} refused; {len(sessions)} session(s)",
        file=out,
    )
    for i, s in enumerate(sessions, 1):
        _print_session(i, s, out)
    if args.csv:
        rows = [r for s in sessions for r in session_rows(s)]
        fields: list[str] = []
        for r in rows:
            fields.extend(k for k in r if k not in fields)
        Path(args.csv).parent.mkdir(parents=True, exist_ok=True)
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
        print(f"\nWrote {args.csv}", file=out)
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(
            json.dumps([_jsonable(s) for s in sessions], indent=2), encoding="utf-8"
        )
        print(f"Wrote {args.json}", file=out)
    return 1 if refused or problems else 0


# ---------------------------------------------------------------- method sheet
def cmd_method_sheet(args: argparse.Namespace, out: TextIO) -> int:
    """Write the printable method sheet."""
    cfg = _config_dir(args.config)
    methods = load_methods(cfg)
    if args.method not in methods:
        raise ConfigError(
            f"unknown method {args.method!r}; methods in {cfg / 'methods'}: {sorted(methods)}"
        )
    method = methods[args.method]
    profile = load_profiles(cfg).get(method.instrument)
    target = Path(args.output or f"{method.id}_rev{method.revision}_sheet.html")
    if target.exists() and not args.force:
        raise ConfigError(f"{target} exists; use --force to replace it")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_method_sheet(method, profile), encoding="utf-8")
    print(f"Wrote {target} ({method.label}); open it in a browser and print.", file=out)
    return 0


# ---------------------------------------------------------------- check-config
def cmd_check_config(args: argparse.Namespace, out: TextIO) -> int:
    """Load all configuration and check cross-references (AUT-04)."""
    from powerwidget.settings import load_config

    cfg = load_config(_config_dir(args.config))
    problems = cfg.problems()
    print(
        f"Mappings:    {', '.join(f'{k} v{v.version}' for k, v in sorted(cfg.mappings.items()))}",
        file=out,
    )
    print(f"Instruments: {', '.join(sorted(cfg.profiles)) or 'none'}", file=out)
    print(f"Methods:     {', '.join(m.label for m in cfg.methods.values()) or 'none'}", file=out)
    print(f"Settings:    {cfg.settings.source}; database {cfg.settings.database}", file=out)
    from powerwidget.automation.config import load_automation

    auto = load_automation(cfg)
    print(
        f"Automation:  {auto.source}; {len(auto.watch)} watch folder(s); ingest "
        f"{auto.ingest.text}, trend report {auto.trend_report.text}, backup {auto.backup.text}",
        file=out,
    )
    for problem in problems:
        print(f"PROBLEM: {problem}", file=out)
    return 1 if problems else 0


# ---------------------------------------------------------------- main
def build_parser() -> argparse.ArgumentParser:
    """The argument parser."""
    parser = argparse.ArgumentParser(
        prog="powerwidget", description="Laser-power QC for the CU-IBIF QA suite."
    )
    parser.add_argument("--version", action="version", version=f"powerwidget {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def config_arg(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--config", help="configuration folder (default: $POWERWIDGET_CONFIG or ./config)"
        )

    p = sub.add_parser("inspect", help="show how a file is read, without storing it")
    p.add_argument("file")
    p.add_argument("--mapping", help="mapping id (default: detect from the file)")
    p.add_argument("--timezone", help="IANA time zone for local times in the file")
    p.add_argument("--rows", type=int, default=5, help="readings to show (default 5)")
    config_arg(p)

    p = sub.add_parser("summarize", help="group files into sessions and show per-laser power")
    p.add_argument("paths", nargs="+", help="files or folders")
    p.add_argument("--instrument", required=True, help="instrument profile id, e.g. lsm980")
    p.add_argument("--method", help="measurement method id, e.g. lsm980-open-aperture")
    p.add_argument("--mapping", help="mapping id (default: the profile's, else detect)")
    p.add_argument("--csv", help="write per-laser results to this CSV file")
    p.add_argument("--json", help="write sessions to this JSON file")
    config_arg(p)

    p = sub.add_parser("method", help="measurement methods")
    msub = p.add_subparsers(dest="method_command", required=True)
    ps = msub.add_parser("sheet", help="write the printable method sheet (HTML)")
    ps.add_argument("method", help="method id")
    ps.add_argument("-o", "--output", help="output file (default: <id>_rev<N>_sheet.html)")
    ps.add_argument("--force", action="store_true", help="replace an existing file")
    config_arg(ps)

    p = sub.add_parser("check-config", help="load and cross-check mappings, profiles, and methods")
    config_arg(p)

    from powerwidget.automation import db_cli

    db_cli.register(sub)
    db_cli.register_reports(sub)
    from powerwidget.automation import ops_cli

    ops_cli.register_ops(sub)
    p = sub.add_parser("gui", help="open the web interface (this computer only)")
    p.add_argument("--config", help="configuration folder (default: ./config)")
    p.add_argument("--port", type=int, default=8501)
    p.add_argument("--no-browser", action="store_true", help="do not open a browser window")
    p.set_defaults(func=cmd_gui)
    return parser


def cmd_gui(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    """Open the web interface (UI-01)."""
    from powerwidget.gui.launch import ADDRESS, launch
    from powerwidget.settings import load_config

    config = _config_dir(args.config)
    load_config(config)  # fail here, with a clear message, if the configuration is broken
    print(f"PowerWidget web interface on http://{ADDRESS}:{args.port} (Ctrl+C to stop)", file=out)
    return launch(config, args.port, open_browser=not args.no_browser)


def safe_console() -> None:
    """Never fail on a character the console cannot show (e.g. ≤ or · on a cp1252 console)."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            with contextlib.suppress(ValueError, OSError):  # a closed stream
                reconfigure(errors="replace")


def main(
    argv: Sequence[str] | None = None, out: TextIO | None = None, err: TextIO | None = None
) -> int:
    """Run the CLI; returns the exit status."""
    if out is None or err is None:
        safe_console()
    out = out or sys.stdout
    err = err or sys.stderr
    if argv is None and len(sys.argv) == 1 and getattr(sys, "frozen", False):
        argv = ["gui"]  # the packaged program opens the web interface when double-clicked
    args = build_parser().parse_args(argv)
    try:
        if hasattr(args, "func"):
            return int(args.func(args, out, err))
        if args.command == "inspect":
            return cmd_inspect(args, out)
        if args.command == "summarize":
            return cmd_summarize(args, out, err)
        if args.command == "method":
            return cmd_method_sheet(args, out)
        return cmd_check_config(args, out)
    except FileRejected as exc:
        print(f"REFUSED {exc}", file=err)
        return 1
    except (ConfigError, FileNotFoundError, KeyError) as exc:
        msg = exc.args[0] if isinstance(exc, KeyError) and exc.args else exc
        print(f"ERROR: {msg}", file=err)
        return 2
    except PowerWidgetError as exc:
        print(f"ERROR: {exc}", file=err)
        return 2
