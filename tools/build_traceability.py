"""Build docs/traceability.csv from docs/REQUIREMENTS.md and docs/VV_PLAN.md.

Usage:
    python tools/build_traceability.py          # rewrite docs/traceability.csv
    python tools/build_traceability.py --check  # exit 1 if out of date or coverage is incomplete

Checks (see docs/VV_PLAN.md §4):
- requirement IDs are unique, and every requirement has a priority, needs, and V&V methods;
- every need in docs/NEEDS.md is served by at least one requirement;
- every need is covered by at least one validation activity (VAL-xx);
- every need a requirement or activity cites exists.
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import sys
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
METHODS = {"U", "I", "S", "V", "R"}
PRIORITIES = {"M", "S", "C"}

ROW = re.compile(r"^\|\s*(?P<id>[A-Z]+-\d+)\s*\|(?P<rest>.*)\|\s*$")
NEED_ID = re.compile(r"UN-\d+")


def cells(rest: str) -> list[str]:
    return [c.strip() for c in rest.split("|")]


def read_needs() -> dict[str, str]:
    needs = {}
    for line in (DOCS / "NEEDS.md").read_text(encoding="utf-8").splitlines():
        m = ROW.match(line)
        if m and m["id"].startswith("UN-"):
            needs[m["id"]] = cells(m["rest"])[0]
    return needs


def read_requirements() -> list[dict[str, str]]:
    reqs = []
    for line in (DOCS / "REQUIREMENTS.md").read_text(encoding="utf-8").splitlines():
        m = ROW.match(line)
        if not m:
            continue
        c = cells(m["rest"])
        if len(c) != 4:
            continue
        text, pri, needs, methods = c
        reqs.append(
            {
                "id": m["id"],
                "priority": pri,
                "requirement": text,
                "needs": needs,
                "methods": methods,
            }
        )
    return reqs


def read_validation() -> dict[str, list[str]]:
    """Map each VAL activity to the needs in its last column."""
    acts = {}
    for line in (DOCS / "VV_PLAN.md").read_text(encoding="utf-8").splitlines():
        m = ROW.match(line)
        if m and m["id"].startswith("VAL-"):
            acts[m["id"]] = NEED_ID.findall(cells(m["rest"])[-1])
    return acts


def build() -> tuple[str, list[str]]:
    needs = read_needs()
    reqs = read_requirements()
    acts = read_validation()
    problems: list[str] = []

    need_to_val: dict[str, list[str]] = {}
    for val, val_needs in acts.items():
        for n in val_needs:
            if n not in needs:
                problems.append(f"{val} cites unknown need {n}")
            need_to_val.setdefault(n, []).append(val)

    seen: set[str] = set()
    served: set[str] = set()
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["id", "priority", "requirement", "needs", "methods", "validation"])
    for r in reqs:
        rid = r["id"]
        if rid in seen:
            problems.append(f"duplicate requirement ID {rid}")
        seen.add(rid)
        if r["priority"] not in PRIORITIES:
            problems.append(f"{rid}: priority {r['priority']!r} is not M, S or C")
        rneeds = NEED_ID.findall(r["needs"])
        if not rneeds:
            problems.append(f"{rid}: no need given")
        for n in rneeds:
            if n not in needs:
                problems.append(f"{rid}: unknown need {n}")
        served.update(rneeds)
        methods = [x.strip() for x in r["methods"].split(",") if x.strip()]
        if not methods or not set(methods) <= METHODS:
            problems.append(f"{rid}: V&V methods {r['methods']!r} must be from {sorted(METHODS)}")
        vals = sorted({v for n in rneeds for v in need_to_val.get(n, [])})
        w.writerow(
            [
                rid,
                r["priority"],
                r["requirement"],
                ", ".join(rneeds),
                ", ".join(methods),
                ", ".join(vals),
            ]
        )

    for n in needs:
        if n not in served:
            problems.append(f"{n} is not served by any requirement")
        if n not in need_to_val:
            problems.append(f"{n} is not covered by any validation activity")
    return out.getvalue(), problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail if the CSV is out of date or coverage is incomplete",
    )
    args = parser.parse_args()
    text, problems = build()
    target = DOCS / "traceability.csv"
    for p in problems:
        print(f"problem: {p}", file=sys.stderr)
    if args.check:
        current = target.read_text(encoding="utf-8") if target.exists() else ""
        if current != text:
            print(
                "problem: docs/traceability.csv is out of date; run tools/build_traceability.py",
                file=sys.stderr,
            )
            return 1
        return 1 if problems else 0
    target.write_text(text, encoding="utf-8")
    print(f"wrote {target.relative_to(DOCS.parent)} ({text.count(chr(10)) - 1} requirements)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
