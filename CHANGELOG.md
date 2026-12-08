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
