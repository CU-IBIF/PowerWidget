# Status

Updated 2026-12-23 · version 0.0.1.dev0 · milestones **M1 to M5 implemented**; facility steps of M5 open

## Implemented

| Area | What works | Requirements with tests |
|---|---|---|
| Reading files | Thorlabs PM400 / S170C OPM export; strict validation with plain-language refusals; unmapped values kept; mappings with signatures | IMP-01 … IMP-10, QA-03 |
| Instruments and methods | `lsm980` profile (lasers, aliases, sensor serial 1925510, tracking settings); versioned measurement method with printable sheet; profile edits in the web interface saved as new versions | MDA-01 … MDA-09, REP-10 |
| Database | Append-only SQLite (triggers refuse UPDATE/DELETE), audit trail, archive copies verified by hash, duplicates by SHA-256, sessions rebuilt from stored readings, recompute as new computations | IMP-09, NFR-02, NFR-06, QA-01, QA-04 |
| Metrics and status | Power, CV, drift, peak-to-peak, linearity, % of spec and of baseline; PASS / WARNING / FAIL / NOT EVALUATED with reasons | MET-01 … MET-08, REP-07 |
| Tracking | Baselines (in progress, provisional, established, target) cut at re-baseline events; Westgard rules (ported from PSFWidget); trend and projected spec crossing; overdue lasers; exclusions with reasons | TRK-01 … TRK-12 |
| Reports and outputs | Session, trend, and audit reports in HTML and PDF (PSFWidget layout), issue numbers, approvals, never overwritten; CSV / XLSX export; status and alert files; bundles between machines; power lookup at a date | REP-01 … REP-09, QA-02, QA-06, UI-07 |
| Web interface | `powerwidget gui` on 127.0.0.1: Data, Sessions, Trends (interactive LJ chart, PNG/CSV), Lookup, Instruments, Events & audit; operator name for every change | UI-01, UI-03, UI-05, UI-06, NFR-11 |
| Automation and GLP | `automation.yaml` watch folders and schedules; `powerwidget run` with locking, state, run summaries, reports, alerts; verified backups with retention and restore check; `selftest` IQ/OQ record | AUT-01 … AUT-06, QA-05 |
| Packaging | Windows and Linux program (PyInstaller; `config/` created on first run and kept on upgrade); release workflow with self-tests on three platforms; licence check | NFR-04, NFR-09 |
| Engineering | CI on Linux with Python 3.13 for pull requests, and by hand on Windows, macOS, Linux × Python 3.12 / 3.13; ruff, mypy strict, 314 tests, coverage 92 %, traceability check | NFR-05, NFR-08 |

Not covered by tests yet: IMP-11 (Excel input, Could), NFR-03 (performance,
below), NFR-07 (usability dry run with an operator), QA-07 (records
released with each version: the release workflow attaches them).

## Performance (NFR-03)

`python tools/benchmark.py` on the 4-core cloud VM used for development:
a trend report of 8 lasers over 3 years renders in 2 s (limit 30 s);
ingesting 500 files of 10 000 readings takes 72 to 74 s (limit 60 s on a 4-core,
16 GB workstation). The PM400 files of the LSM 980 have 99 readings, so a
real folder ingests far faster; the limit is for the largest files. Measure
on the LSM 980 PC; if it is still over, reading files in parallel is the
next step.

## Results on the 2026-12-07 LSM 980 files

| Laser | Mean mW | CV % | Step mW |
|---|---|---|---|
| 405 | 3.2722 | 0.024 | 0.0018 |
| 445 | 0.43817 | 0.080 | 0.0016 |
| 488 | 0.82139 | 0.076 | 0.0014 |
| 514 | 0.94269 | 0.069 | 0.0014 |
| 561 | not measured | | |
| 639 | 1.3328 | 0.037 | 0.0011 |

The CV of each ~10 s capture is close to the meter's digitisation step, so
short-term stability is at the limit of what these captures can show.

## Waiting on the facility

- ZEN blue experiment export → set points in `config/methods/lsm980-open-aperture.yaml` (Q16)
- Time zone of the LSM 980 PC (Q13)
- Meaning of OPM header fields `100 ms` and `None` (Q14)
- 561 nm laser on the LSM 980 (Q15)
- Which set point the spec minimum applies to: today every measured set point is compared with it, so a laser measured at several set points would FAIL at the low ones
- Spec limits per laser (Q6) and calibration date of the S170C (MDA-04); both can be entered on the Instruments page
- Watch folder, output and backup locations on the network (Q10)
- Approval of the method (status is `draft`), the planning documents, and the validation protocols; usability dry run (NFR-07)

## Decided

- 2026-12-23: the facility agreed to keep the 2026-12-07 LSM 980 golden files in the public repository.
