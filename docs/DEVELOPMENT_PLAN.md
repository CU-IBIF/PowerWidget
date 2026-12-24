# PowerWidget: Development Plan

**Status:** Draft v0.1, for review
**Date:** 2026-12-07
**Companion documents:** [Needs](NEEDS.md) · [Requirements](REQUIREMENTS.md) · [V&V Plan](VV_PLAN.md) · [Input format](INPUT_FORMAT.md)

---

## 1. Purpose and scope

PowerWidget ingests folders of laser-power CSV files from a microscope,
stores every reading and its metadata in a QC database, computes power,
linearity, and stability metrics for each installed laser, tracks them over
time with Levey-Jennings (LJ) charts and Westgard rules, and produces session
and trend reports. It is the illumination-power member of the CU-IBIF QA
suite, alongside PSFWidget and MicrotubuleWidget.

### 1.1 In scope (v1.0)

- Ingest of CSV (and optionally XLSX) power files from the first supported
  microscope, with a mapping layer for further layouts.
- Instrument profiles with installed lasers, aliases, set points, and spec
  limits.
- Power, relative power, linearity, and stability metrics; metadata checks.
- An append-only, audited SQLite database.
- LJ charts with Westgard rules, available once a baseline exists, with an
  interim chart before then.
- Session and trend reports (HTML, PDF), CSV/XLSX exports, and a shared QA
  status file.
- A local web interface (Streamlit), a CLI, and a Python API.
- Watch-folder and scheduled runs; backups; self-test (IQ/OQ); approvals.
- Ready-to-run downloads for Windows and Linux.

### 1.2 Out of scope (v1.0)

- Controlling a power meter or the microscope directly (PowerWidget reads
  the files they write). A later version could read a Thorlabs or Ophir meter
  directly.
- Images of any kind, and illumination-uniformity maps (these belong to a
  flat-field tool).
- A multi-user server or a central facility dashboard. v1.0 runs per PC and
  writes a status file that a later dashboard can collect (REP-08).
- Email or chat alerts (as for PSFWidget: status and alert files only).

### 1.3 Technology baseline

| Concern | Choice | Rationale |
|---|---|---|
| Language | Python ≥ 3.12 | Same as PSFWidget; one toolchain for the QA suite |
| CSV parsing | Python `csv` + `pandas` | Dialect sniffing, encodings, decimal commas; pandas is already a Streamlit dependency |
| Configuration | YAML (`PyYAML`) for mappings, profiles, settings, and automation | Same style as the Reservation Reporting Database mappings; editable by staff |
| Storage | SQLite through Python's built-in `sqlite3`, append-only by triggers | Same as PSFWidget's tracking store, which is what the GLP requirements need. DuckDB (used by the Reservation Reporting Database) has no triggers, so it cannot enforce append-only history; it is not needed for data this small |
| Statistics | `numpy` | Linear fit, CV, drift; no fitting library needed |
| SPC | Westgard engine and baseline logic shared with PSFWidget (see §3.3) | One definition of the rules across the QA suite |
| Web interface | Streamlit (≥ 1.54, as pinned by the Reservation Reporting Database for CVE fixes), local only on 127.0.0.1 | Same interface style, launcher, and packaging as the Reservation Reporting Database |
| Interactive charts | Altair (ships with Streamlit) | As in the Reservation Reporting Database |
| Report figures | `matplotlib` | Same static figures as PSFWidget reports |
| Reports | Block-based report model rendered to self-contained HTML and to PDF with `reportlab`; XLSX with `openpyxl` | Same as PSFWidget, so the reports look alike |
| CLI | `argparse` | As in PSFWidget |
| Packaging | `pyproject.toml`; PyInstaller zips for Windows and Linux built by a GitHub Actions release workflow on merge to `main` | As in the Reservation Reporting Database |
| Quality | `pytest`, `pytest-cov`, `ruff`, `mypy`, `pre-commit`; GitHub Actions CI | As in PSFWidget |
| License | MIT; GPL dependencies flagged before adoption | As in the rest of the QA suite |

*Note on the interface:* the request asked for a "web/rust style interface
used in the reservation reporting tool". That tool is a Python Streamlit app
run locally in the browser and shipped as an executable, so this plan uses
the same approach. If a Rust front end (for example Tauri) was intended, see
open question Q1: the core and database would stay as planned, and only WP6
and WP8 would change.

## 2. Users and workflow

```
 Operator measures power ─► CSV files in a folder ─► PowerWidget ingest (web UI, CLI or watch folder)
                                                       │
                                     validate, map, convert units, hash, store
                                                       │
                              metrics per laser ─► status (spec limits + Westgard)
                                                       │
                     session report ◄──────────────────┼──────────────► trend report / LJ charts
                                                       │
                                     status JSON, alert file, exports, backups
```

## 3. Architecture

### 3.1 Package layout

```
powerwidget/
├── io/            # CSV/XLSX readers: dialect and encoding detection, mapping application, unit and time conversion
├── mappings/      # Mapping model and loader; built-in mappings (YAML) per microscope / software version
├── profiles/      # Instrument profiles: lasers, aliases, measurement planes, set points, spec limits
├── ingest.py      # Folder ingest: discover → read → validate → dedupe by hash → store; IngestSummary
├── metrics/       # Power statistics, relative power, linearity, stability, meter checks
├── tracking/      # SQLite store (append-only, audited, approvals), baselines and "once available" state, Westgard, events, exclusions
├── status.py      # PASS / WARNING / FAIL per laser and per microscope
├── report/        # Report model, figures, HTML/PDF renderers, path templates, publishing, status JSON
├── automation/    # CLI, automation config, watch folder, scheduled runs, backups, self-test (IQ/OQ)
├── synthetic.py   # Seeded generators for SYN-CSV and LJ-SIM test data
└── gui/           # Streamlit app (pages: Data, Sessions, Trends, Lookup, Instruments, Events & audit), launcher
```

**Design principles** (as for PSFWidget):

- **Headless core.** All logic is in the core packages; the web UI and CLI are
  thin layers. Everything the UI does can be scripted and tested.
- **One pipeline.** `read → map → validate → store → compute → evaluate →
  report`, each stage with typed inputs and outputs (frozen dataclasses).
- **Configuration as data.** Mappings, profiles, and settings are versioned
  files whose SHA-256 is stored with every result.
- **Raw readings are the record.** Metrics are derived from stored readings
  and can always be recomputed; the original files are archived by hash.

### 3.2 Database schema (draft, version 1)

| Table | One row per | Key columns |
|---|---|---|
| `source_files` | Ingested file | sha256, original name and path, size, mapping id and hash, detected dialect, archived copy path, ingested_by, ingested_at |
| `sessions` | Measurement session | session_id, microscope, measured_at (UTC), operator, power meter and sensor model/serial, meter calibration date, profile hash, settings hash, software version, host, source file |
| `readings` | Power reading | session_id, laser channel, measurement plane, set point (%), power (mW), original value and unit, meter wavelength, time stamp, row number, flags (over-range, below floor, warm-up) |
| `attributes` | Unmapped column value | session_id or reading_id, name, value (IMP-10) |
| `metadata_values` | Resolved metadata value | session_id, field, value, origin (file / profile / user), entered_by |
| `metrics` | Metric value | session_id, laser channel, plane, set point, metric, value, unit, n, settings hash |
| `baselines` | Baseline segment | metric key, start session or event, N, state (in progress / provisional / established), mean, SD, source (sessions / target) |
| `rule_results` | Westgard or spec outcome | session_id, metric key, rule, severity |
| `events` | Event | microscope, laser (optional), type, date, description, rebaseline flag, entered_by |
| `exclusions` | Exclusion or re-inclusion | session_id, laser (optional), action, reason, entered_by |
| `approvals` | Review decision | report id and version, decision, meaning, comment, signed_by |
| `reports` | Issued report | id, version, replaces, kind, path, sha256, created_by |
| `audit_log` | Write action | actor, host, UTC time, action, table, row id, details |
| `schema_version` | Migration | version, applied_at |

Every table except `schema_version` is append-only by trigger. Current state
(e.g. whether a session is excluded) is the latest row for that key; views
give the current state. Migrations are additive and audited, as in
PSFWidget.

### 3.3 Sharing code with PSFWidget

The Westgard engine, baseline statistics, append-only store helpers, report
model and renderers, path templates, and approvals are already written and
validated in PSFWidget. Copying them would mean validating two versions.

- **v1.0 plan:** add PSFWidget (core install, no napari extra) as a
  dependency and import `psfwidget.tracking.westgard`, the report model and
  renderers, and the path-template helpers. Reuse PSFWidget's Westgard test
  tables unchanged in PowerWidget's tests.
- **If that pulls in too much** (PSFWidget's core depends on its image
  readers), extract the shared modules into a small `ibif-qc-core` package
  used by both widgets (and by MicrotubuleWidget). This is open question Q8
  and is decided in M0. WP0 includes a one-day spike to measure the
  dependency footprint.

**Decision (Q8, 2026-12-10): copy-port with attribution.** PSFWidget's core
depends on its image readers, so PowerWidget does not depend on it. These
modules are copied from PSFWidget commit 44e3689, each with a note naming
its source: the Westgard engine (`tracking/westgard.py`, with PSFWidget's
test tables unchanged), the report model and HTML/PDF renderers
(`report/document.py`, `render_html.py`, `render_pdf.py`), path templates
(`report/paths.py`), the schedule words (`automation/schedule.py`), backups
(`automation/backup.py`), and the licence check. A change to one of these in
either tool is made in both, until an `ibif-qc-core` package is extracted
(to be decided with MicrotubuleWidget).

## 4. Work breakdown

Effort is in developer-days for one developer and is a planning estimate.

### WP0: Foundation (≈ 5 d)

- T0.1 Repository skeleton: `pyproject.toml`, `src/powerwidget`, MIT
  license, `pre-commit` (ruff, mypy), GitHub Actions CI (lint, type check,
  tests, `tools/build_traceability.py --check`).
- T0.2 Collect sample files from the first microscope (GOLD-CSV) and the
  facility's current spreadsheet or SOP; fill in [INPUT_FORMAT.md](INPUT_FORMAT.md).
- T0.3 Decide shared-code approach (§3.3) with a dependency spike.
- T0.4 Seeded synthetic generator for SYN-CSV and LJ-SIM.
- T0.5 Review and approve NEEDS, REQUIREMENTS, and VV_PLAN with the facility.

### WP1: Ingest and mappings (≈ 8 d) → IMP, MDA-02, MDA-03

- T1.1 Dialect and encoding detection; CSV/XLSX table reader.
- T1.2 Mapping model and YAML loader with validation and header signatures;
  first built-in mapping from GOLD-CSV.
- T1.3 Unit and time conversion; validation rules and messages.
- T1.4 Folder ingest with hash de-duplication and `IngestSummary`.
- T1.5 Golden-file and folder ingest tests.

### WP2: Profiles and database (≈ 7 d) → MDA, TRK-01, TRK-02, NFR-06, QA-01, QA-03, QA-04

- T2.1 Instrument profile model, YAML loader, aliases, spec limits.
- T2.2 SQLite schema, triggers, audit log, current-state views, migrations.
- T2.3 Metadata resolution with origins and user overrides.
- T2.4 Source-file archive verified by hash.
- T2.5 Integrity tests (every UPDATE/DELETE refused; audit entries).

### WP3: Metrics and status (≈ 6 d) → MET, MDA-04, REP-07

- T3.1 Power statistics with warm-up window, noise floor, range flags.
- T3.2 Relative power (spec, nominal, baseline).
- T3.3 Linearity and stability metrics.
- T3.4 Meter wavelength and calibration checks; *not measured* lasers.
- T3.5 Status logic and its truth-table tests.

### WP4: Tracking and SPC (≈ 7 d) → TRK-03 … TRK-11

- T4.1 Baseline segments, "once available" states (in progress, provisional,
  established), target mean/SD.
- T4.2 Westgard integration (shared engine) and rule results.
- T4.3 Events, re-baselines, exclusions and re-inclusions.
- T4.4 Trend summary with projected spec crossing.
- T4.5 LJ chart (static, for reports) with events, exclusions, spec limits,
  and violations; interim chart.
- T4.6 Export/import and backup round trip.

### WP5: Reports and exports (≈ 7 d) → REP

- T5.1 Session report blocks: metadata, per-laser summary table,
  power-vs-set-point and stability plots, warnings, status, provenance.
- T5.2 Trend report blocks: LJ charts per laser and metric, violations,
  events, exclusions, summary table.
- T5.3 HTML and PDF rendering through the shared report model; path
  templates; never-overwrite publishing.
- T5.4 CSV/XLSX exports; QA status JSON in the shared schema.
- T5.5 Report snapshot and text-extraction tests.

### WP6: Web interface (≈ 10 d) → UI-01, UI-03, UI-05, UI-06

- T6.1 App shell and launcher (opens the browser, 127.0.0.1 only), operator
  name prompt, sidebar with database and version info.
- T6.2 **Data** page: folder path or drag and drop, ingest with progress,
  ingest summary and messages.
- T6.3 **Sessions** page: session list with status, session detail, metadata
  override, exclusion, session report.
- T6.4 **Trends** page: interactive Altair LJ chart, event and violation
  markers, trend summary, trend report, PNG/CSV download.
- T6.5 **Lookup** page: latest power per laser and set point, by microscope.
- T6.6 **Instruments** page: profile and spec-limit editor (writes a new
  profile version; never edits history).
- T6.7 **Events & audit** page: add events, re-baseline, approvals, audit
  trail export.
- T6.8 Streamlit `AppTest` tests; GUI test script.

### WP7: Automation and GLP (≈ 6 d) → AUT, QA-02, QA-05, QA-06

- T7.1 CLI commands (UI-02).
- T7.2 Automation config, watch folder, `powerwidget run` with job state
  and locking, run logs and summaries, alert files.
- T7.3 Scheduled verified backups with retention.
- T7.4 Approvals and report versioning.
- T7.5 `powerwidget selftest` with IQ/OQ record.

### WP8: Packaging, documentation, and release (≈ 6 d) → NFR-04, NFR-09, QA-07

- T8.1 PyInstaller spec and release workflow (Windows, Linux; macOS by hand),
  smoke test, upgrade-in-place handling of `config/` and `data/` as in the
  Reservation Reporting Database.
- T8.2 License audit.
- T8.3 Install guide, quick-start, user manual (including how to add a
  mapping for a new CSV layout), API reference.
- T8.4 Changelog and release checklist.

### WP9: Validation (≈ 8 d of developer support, plus facility time) → VAL-01 … VAL-08

- T9.1 Write the validation protocols from the PSFWidget template.
- T9.2 Support execution of VAL-01 … VAL-08; fix anomalies.
- T9.3 V&V summary report and v1.0 release.

**Total development estimate:** ≈ 70 developer-days, plus facility time for
sample files, reviews, and validation.

## 5. Milestones

Dates assume work starts on 2026-12-14 with one developer and sample files
available in M0; they move with the answers to the open questions.
VAL-06 needs ≥ 8 weeks of routine use and so sets the earliest v1.0 date.

| Milestone | Content | Target | Exit criteria |
|---|---|---|---|
| **M0** Foundation | WP0 | 2026-12-23 | Documents approved; sample files in hand; shared-code decision made; CI green |
| **M1** Ingest and database | WP1, WP2 | 2027-01-22 | A folder of real files loads into the database with correct values; integrity tests pass |
| **M2** Metrics and session report | WP3, WP5 (session part) | 2027-02-12 | Session report (HTML, PDF) for real files, reviewed by the facility manager |
| **M3** Tracking and trend report | WP4, WP5 (trend part) | 2027-03-05 | LJ charts with "once available" behaviour on LJ-SIM and on historical data (start of VAL-05) |
| **M4** Web interface | WP6 | 2027-03-26 | All pages working; usability dry run with one operator |
| **M5** Release candidate | WP7, WP8 | 2027-04-16 | Packaged app on Windows and Linux; all Must requirements verified; protocols approved; field trial starts |
| **M6** Validation and v1.0 | WP9 | 2027-06-18 | VAL-01 … VAL-08 passed; V&V summary signed; v1.0 released |

**M0 progress (2026-12-08):** the scaffold is in place (package, CI,
lint, type checks, tests ≥ 85 % coverage, traceability check) with the
Thorlabs PM400 / S170C reader, the `lsm980` profile, the draft
`lsm980-open-aperture` method and its printable sheet, per-laser statistics,
and a `summarize` command; see [STATUS](STATUS.md). Still open for M0:
document approval.

**Progress (2026-12-11):** M1 to M5 are implemented on the development
branch, ahead of the planned dates: the audited database and ingest (M1),
session reports, exports and status files (M2), baselines, Westgard rules,
LJ charts and trend reports (M3), the web interface (M4), and unattended
runs, verified backups, the IQ/OQ self-test, the Windows/Linux program, and
the release workflow (M5). What remains for M5 is the facility's part:
answers to the open questions below, a usability dry run with an operator,
approval of the documents and protocols, and installation on the LSM 980
PC; then the field trial and validation (M6). Notes on the schema as built:
file metadata and unmapped attributes are stored as JSON columns, and each
(re)computation of a session is a row of `computations` with its own
metrics, so earlier results stay in the database.

Early value: from M1 the historical files can be loaded, and from M3 the
facility can see LJ charts of past data (VAL-05), well before the packaged
release.

## 6. Configuration files

Kept in a `config/` folder next to the database (as in the Reservation
Reporting Database), created with defaults on first run and backed up before
an upgrade:

| File | Content |
|---|---|
| `config/settings.yaml` | Paths, operator prompt, noise floor, warm-up window, default baseline N, provisional limits on/off, output templates, branding |
| `config/mappings/*.yaml` | One file per CSV layout (see [INPUT_FORMAT.md](INPUT_FORMAT.md)) |
| `config/instruments/*.yaml` | One profile per microscope: lasers, aliases, planes, set points, spec limits, rule sets |
| `config/automation.yaml` | Watch folders, schedules, backup target and retention |

## 7. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| The CSV format is not yet known, varies between software versions, or is changed by a software update | Loader breaks or loads wrong values | Mapping layer with header signatures (IMP-03); strict validation that rejects rather than guesses (IMP-08); golden files per version; VAL-01 |
| Mixed units (W, mW, µW) or decimal commas | Values off by 1 000× | Explicit unit handling and refusal of unknown units (IMP-05); dialect tests; plausibility ranges |
| Power meter set to the wrong wavelength, or out of calibration | Wrong power recorded as real | Meter checks (MDA-04) shown as warnings in the report |
| Sensor placement and objective choice vary between operators, so measurement noise dominates | False alarms on LJ charts | VAL-03 measures the real noise floor; baseline from real sessions; protocol for the measurement plane in the profile; exclusions with reasons |
| Measurements are infrequent, so the 20-session baseline takes months | No LJ chart for a long time | "Once available" behaviour with interim and provisional charts (TRK-05); baseline N configurable down to 5; target mean/SD option; loading historical files (VAL-05) |
| Laser replacement or service changes the expected power | Persistent false alarms | Events with re-baseline (TRK-07) |
| Shared code with PSFWidget drifts or pulls in heavy dependencies | Inconsistent rules or large downloads | Decide in M0 (§3.3); reuse PSFWidget's Westgard test tables |
| Streamlit security issues or behaviour changes | Exposure or breakage | Bind to 127.0.0.1; pin minimum version with CVE fixes; AppTest tests in CI |
| Database on a network share is corrupted | Loss of history | Local database only (NFR-10); verified backups (AUT-06) |
| Validation field trial depends on facility time | v1.0 slips | Start the field trial at M5; plan VAL activities with the facility in M0 |

## 8. Open questions

| # | Question | Needed by |
|---|---|---|
| Q1 | The reservation reporting tool's interface is a local Streamlit web app; is that what "web/rust style" meant, or should the front end be written in Rust (e.g. Tauri)? | M0 |
| Q2 | Which microscope (make, model, software and version) writes the first CSV files, and can we have 10–20 sample files, including any with problems? **Partly answered (2026-12-07):** Zeiss LSM 980 (ZEN blue), Thorlabs OPM export; 5 files (one per laser) in hand. More files, including bad ones, still wanted. | M0 |
| Q3 | What is the measurement protocol: which plane (sample plane under which objective, fiber output, …), which set points, warm-up time, and is there a stability time series? Is there an SOP? | M0 |
| Q4 | Does one file hold one session for all lasers, or one laser, or many sessions? **Answered:** one laser per file; files are grouped into sessions by a time gap (60 min). | M0 |
| Q5 | Which power meter(s) and sensors are used, and does the file record the meter's wavelength setting and calibration date? **Answered:** Thorlabs PM400 with S170C, serial 1925510; the file records sensor model, serial, and wavelength, but not the calibration date (to be kept in the profile). | M1 |
| Q6 | What are the spec limits per laser (minimum power at the sample, allowed drift from baseline, linearity, stability)? Vendor acceptance values? | M2 |
| Q7 | How often are measurements made, and how many historical files exist per microscope? This sets the default baseline N. | M3 |
| Q8 | Share code with PSFWidget by depending on it, or extract an `ibif-qc-core` package for PSFWidget, MicrotubuleWidget, and PowerWidget? **Decided:** copy-port with attribution for v1.0 (§3.3). | M0 |
| Q9 | One database per microscope PC, or one per facility PC that receives files from all microscopes? (Either is supported; it decides the default paths.) | M1 |
| Q10 | Where should reports, status files, and backups be written (network folders)? Same tree as PSFWidget? | M5 |
| Q11 | Do the same GLP requirements as PSFWidget apply (approvals, IQ/OQ, audit review)? | M0 |
| Q12 | MicrotubuleWidget has no code yet: are there conventions (instrument names, status file schema) already agreed for it that PowerWidget should follow? | M0 |
| Q13 | Which time zone are the LSM 980 PC's clock and the OPM time stamps in (e.g. `America/Denver`)? Until set, times are stored as local time with a warning. | M1 |
| Q14 | What do header fields 4 (`100 ms`, taken as the sample interval) and 9 (`None`) (indices 3 and 8 in the mapping) of the OPM export mean? Confirm from the Thorlabs OPM manual. | M1 |
| Q15 | The 2026-12-07 files have no 561 nm capture: is a 561 nm laser installed on the LSM 980, and should it be in the method? | M1 |
| Q16 | Which ZEN blue experiment sets the open-aperture conditions, and what are its per-laser set points? (The ZEN export will fill these into the method file.) | M1 |

## 9. References

- Westgard JO, Barry PL, Hunt MR, Groth T. A multi-rule Shewhart chart for
  quality control in clinical chemistry. *Clin Chem* 1981;27:493–501.
- QUAREP-LiMi (Quality Assessment and Reproducibility for Instruments and
  Images in Light Microscopy), working group on illumination power: community
  protocols for measuring and reporting light power at the sample plane.
- OECD Principles of Good Laboratory Practice, and OECD GLP Advisory
  Document No. 17, *Application of GLP Principles to Computerised Systems*
  (2016).
- [PSFWidget project plan](https://github.com/CU-IBIF/PSFWidget/blob/main/docs/PLAN.md)
  and [V&V plan](https://github.com/CU-IBIF/PSFWidget/blob/main/docs/VV_PLAN.md).
- [Reservation Reporting Database](https://github.com/CU-IBIF/ReservationReportingDatabase):
  interface, mappings, packaging, and upgrade approach.
