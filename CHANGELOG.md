# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Python package scaffold (src layout, hatchling), CI matrix, ruff, mypy
  strict, pytest with coverage, pre-commit, and the traceability check.
- Reader and built-in mapping for the Thorlabs PM400 / S170C OPM export, with
  golden files from the LSM 980 (2026-12-07).
- `lsm980` instrument profile and the draft `lsm980-open-aperture`
  measurement method, with a printable method sheet.
- Per-laser power statistics, session grouping, and the `inspect`,
  `summarize`, `method sheet`, and `check-config` commands.
- Requirements MDA-08, MDA-09, REP-10 and user need UN-15 (measurement
  method).
- M1: append-only SQLite results database with audit trail, folder ingest
  with archive copies and duplicate detection, metadata, exclusions, events,
  and recompute (`ingest`, `sessions`, `show`, `metadata`, `exclude`,
  `include`, `event`, `recompute`).
- M2: session reports in HTML and PDF (status, power, metadata, figures,
  warnings, provenance), never overwritten and versioned with approvals;
  CSV / XLSX export; status file and alert file per instrument.
- M3: baselines (in progress, provisional, established, target) cut at
  rebaseline events, Levey-Jennings charts, Westgard rules (ported from
  PSFWidget), trend reports, overdue checks, lookup of the power at a date,
  and bundles to move results between machines.
- M4: local web interface (`powerwidget gui`, 127.0.0.1 only) with the pages
  Data, Sessions, Trends (interactive LJ chart, PNG and CSV download),
  Lookup, Instruments (spec limits and meter data saved as a new profile
  version), and Events & audit (events, approvals, audit trail).
- M5: `config/automation.yaml` with watch folders (instrument by folder,
  file-name pattern, or sensor serial) and schedules; `powerwidget run`
  with job state, locking, run logs and summaries, session and trend
  reports, and alert files; verified database backups with retention and a
  restore check (`backup`); `selftest` IQ/OQ record for sign-off. Schedule
  words and the backup design are ported from PSFWidget.
- Ready-to-run Windows and Linux program (PyInstaller), release workflow,
  licence check, NFR-03 benchmark, install guide, user manual, and release
  checklist. Faster ingest of large files.

### Changed

- Pull requests are tested on Linux with Python 3.13 only, and nothing runs
  after a merge. The CI workflow started by hand tests every platform and
  Python version. The traceability check is now part of CI.

### Fixed

- Sessions stored by an interrupted ingest are computed at the next one
  instead of staying invisible.
- Unattended runs try locked or unarchived files again, and refused files
  again after a configuration change. A backup error stays in the alert file
  until a backup succeeds.
- Setting an instrument's time zone after its first sessions no longer stops
  ingest; date ranges, lookups, report names, and new baselines use the date
  at the instrument instead of the UTC date.
- A laser removed from a profile, a nearly flat trend, identical baseline
  values, and a linearity that cannot be computed no longer stop or distort
  tracking. Charts of a date range shade the real baseline sessions.
- Exports get a new name instead of replacing an earlier export of the day.
- `backup --keep` refuses values below 1, and `run` and `backup` use the
  database given with `--database`.
- Importing a bundle twice adds nothing twice, and a refused file no longer
  stops the import.
