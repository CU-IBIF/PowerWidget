"""Performance check for NFR-03 (system test, run by hand on the target PC).

NFR-03: ingesting 500 typical files (≤ 10 000 readings each) takes ≤ 60 s,
and a trend report for one microscope with 8 lasers over 3 years renders in
≤ 30 s on a 4-core, 16 GB workstation.

Usage::

    python tools/benchmark.py                 # full size
    python tools/benchmark.py --files 50      # quicker
    python tools/benchmark.py --json out.json # also write the results
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

PROFILE = """\
version: 1
id: bench
name: Benchmark microscope (8 lasers)
timezone: UTC
mapping: thorlabs_pm400_opm
power_meter: {sensor_serial: "BENCH"}
lasers:
{lasers}
"""
LINES = (405, 445, 488, 514, 561, 594, 639, 730)


def main(argv: list[str] | None = None) -> int:
    """Run the benchmark; exit 1 if a limit is missed."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--files", type=int, default=500)
    parser.add_argument("--readings", type=int, default=10_000)
    parser.add_argument("--years", type=float, default=3.0)
    parser.add_argument("--json")
    args = parser.parse_args(argv)

    from powerwidget.api import issue_trend_report
    from powerwidget.ingest import ingest
    from powerwidget.settings import load_config
    from powerwidget.synthetic import write_opm_csv
    from powerwidget.tracking.store import Database

    with tempfile.TemporaryDirectory(prefix="powerwidget-bench-") as temp:
        root = Path(temp)
        config = root / "config" / "instruments"
        config.mkdir(parents=True)
        lasers = "\n".join(f'  - {{id: "{w}", wavelength_nm: {w}}}' for w in LINES)
        (config / "bench.yaml").write_text(PROFILE.replace("{lasers}", lasers), encoding="utf-8")
        (root / "config" / "settings.yaml").write_text("version: 1\narchive: false\n", "utf-8")
        cfg = load_config(root / "config")

        # 1. Ingest: many large files (8 lasers per session, sessions a day apart).
        big = root / "big"
        big.mkdir()
        t0 = datetime(2024, 1, 1, 9, 0)
        for i in range(args.files):
            wl = LINES[i % len(LINES)]
            t = t0 + timedelta(days=i // len(LINES), minutes=i % len(LINES))
            write_opm_csv(
                big / f"f{i:04d}.csv",
                wavelength_nm=wl,
                start=t,
                power_w=1e-3,
                n=args.readings,
                noise_w=1e-6,
                seed=i,
                sensor_serial="BENCH",
            )
        with Database(root / "ingest.sqlite", "benchmark") as db:
            began = time.perf_counter()
            summary = ingest(db, cfg, [big], instrument="bench")
            ingest_s = time.perf_counter() - began
        assert summary.count("loaded") == args.files, summary.lines()

        # 2. Trend report: weekly sessions of 8 lasers over the years asked.
        weeks = int(args.years * 52)
        hist = root / "hist"
        hist.mkdir()
        for k in range(weeks):
            for j, wl in enumerate(LINES):
                t = t0 + timedelta(weeks=k, minutes=j)
                write_opm_csv(
                    hist / f"w{k:03d}_{wl}.csv",
                    wavelength_nm=wl,
                    start=t,
                    power_w=1e-3 * (1 + 0.01 * ((k * 7 + j) % 5 - 2)),
                    n=99,
                    sensor_serial="BENCH",
                )
        cfg = load_config(root / "config")
        with Database(root / "trend.sqlite", "benchmark") as db:
            ingest(db, cfg, [hist], instrument="bench")
            began = time.perf_counter()
            issue_trend_report(db, cfg, "bench")
            trend_s = time.perf_counter() - began
        shutil.rmtree(big, ignore_errors=True)

    result = {
        "files": args.files,
        "readings_per_file": args.readings,
        "ingest_seconds": round(ingest_s, 1),
        "ingest_limit_seconds": 60 * args.files / 500,
        "trend_sessions": weeks,
        "trend_lasers": len(LINES),
        "trend_report_seconds": round(trend_s, 1),
        "trend_limit_seconds": 30,
        "cpus": os.cpu_count(),
        "python": sys.version.split()[0],
        "os": platform.platform(),
    }
    passed = (
        result["ingest_seconds"] <= result["ingest_limit_seconds"]
        and result["trend_report_seconds"] <= 30
    )
    result["result"] = "PASS" if passed else "FAIL"
    print(json.dumps(result, indent=2))
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2), encoding="utf-8")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
