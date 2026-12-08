# PowerWidget: Verification & Validation (V&V) Plan

**Status:** Draft v0.1, for review
**Date:** 2026-12-07
**Companion documents:** [Needs](NEEDS.md) · [Requirements](REQUIREMENTS.md) · [traceability.csv](traceability.csv) · [Development Plan](DEVELOPMENT_PLAN.md)

---

## 1. Purpose

This plan defines how PowerWidget will be shown to meet:

- **Verification:** *"Did we build it right?"* The software meets every
  requirement in [REQUIREMENTS.md](REQUIREMENTS.md).
- **Validation:** *"Did we build the right thing?"* The tool reliably records
  laser power, detects real changes in it, and fits the facility's QC routine
  ([NEEDS.md](NEEDS.md)).

It follows the same V-model, levels, templates, and GLP conventions as the
[PSFWidget V&V Plan](https://github.com/CU-IBIF/PSFWidget/blob/main/docs/VV_PLAN.md),
so the QA suite can be validated and audited in one way.

```
 User needs (NEEDS.md) ─────────────────────────► Validation (VAL-01 … VAL-08, with facility staff)
   Requirements (REQUIREMENTS.md) ─────────────► System tests (CLI, web UI, scheduled runs, packaged app)
     Architecture (DEVELOPMENT_PLAN §3) ──────► Integration tests (CSV → database → metrics → reports)
       Module design ───────────────────────► Unit tests (parsers, units, metrics, rules, baselines)
```

## 2. V&V levels

Method codes used in [REQUIREMENTS.md](REQUIREMENTS.md) and the traceability
matrix: **U** unit, **I** integration, **S** system, **V** validation,
**R** review or inspection.

### 2.1 Level 1: Unit verification (automated, every commit)

| Area | Approach | Pass criteria |
|---|---|---|
| CSV dialects (IMP-04) | Parametrised fixtures: each delimiter × decimal separator × encoding × line ending, generated from one canonical table | Parsed table identical to the canonical table in every case |
| Mapping files (IMP-03, AUT-04) | Valid and invalid YAML mappings: missing required field, unknown transform, duplicate target, wrong version; header-signature selection with two candidate mappings | Valid ones load; invalid ones fail with a message naming the file, key, and line |
| Unit conversion (IMP-05) | Table of value/unit pairs including `uW`, `µW` (U+00B5), `μW` (U+03BC), `W`, `nW`, upper/lower case, missing unit | Exact expected mW values (relative error ≤ 1e-12); missing or unknown unit refused unless a default is configured |
| Time stamps (IMP-06) | Each configured format, DST transitions in the configured zone, missing time stamp | Correct UTC values; fallback recorded |
| Validation rules (IMP-08, MET-06, MET-07) | Rows with each kind of defect (non-numeric, out of range, unknown laser, over-range flag, below noise floor) | Correct rejection or exclusion, with the file, row, and field named |
| Name aliases (MDA-02) | Alias tables with case and spacing variants, ambiguous aliases | Correct mapping; ambiguity and unknown names reported |
| Meter checks (MDA-04) | Wavelength offsets either side of the tolerance; calibration dates either side of the interval | Warnings exactly when expected |
| Power statistics (MET-01, MET-02) | Hand-built readings with known mean and SD; warm-up window boundaries | Match `numpy`/`statistics` reference to 1e-12 relative |
| Linearity (MET-03) | Exact lines, lines with one deviating point, 2 set points (not enough), repeated set points | Slope, intercept, R², and max deviation equal closed-form values to 1e-9; fewer than 3 set points → metric not computed, with reason |
| Stability (MET-04) | Constant, linear-drift, and sinusoidal series with known CV, peak-to-peak, and drift | Within 1e-9 relative of analytic values |
| Westgard engine (TRK-06) | The PSFWidget table-driven cases (every rule, boundaries, excluded points, re-baselines), reused unchanged | 100 % of cases match |
| Baseline and "once available" (TRK-04, TRK-05) | Sequences with k = 0…N+2 sessions, exclusions inside the baseline, re-baseline events, target mean/SD | Correct state (*in progress*, *provisional*, *established*), limits, and rule evaluation in each case |
| Trend summary (TRK-10) | Series with known slope; series that never reaches the spec limit | Slope and projected date correct; no projection when not reached |
| Status logic (REP-07) | Every combination of spec and Westgard outcomes | PASS / WARNING / FAIL as defined in the status table |
| Path templates (REP-05) | All tokens, illegal characters, existing file | Valid paths; never overwrites |

### 2.2 Level 2: Integration verification (automated, every pull request)

| Area | Approach | Pass criteria |
|---|---|---|
| Golden files (IMP-02, IMP-07, IMP-10, MDA-03) | **GOLD-CSV**: real files from each supported microscope and software version, with expected sessions, lasers, readings, and metadata stored as JSON fixtures | Exact match to fixtures |
| Folder ingest (IMP-01, IMP-08, IMP-09) | Folder with valid files, a duplicate, a corrupt file, an unknown-microscope file, and a sub-folder | Summary counts and messages as expected; valid files loaded; nothing partial stored for rejected files |
| Full pipeline (TRK-01, TRK-02, MET-08) | SYN-CSV series → ingest → metrics → tracking → session and trend reports | Database rows equal in-memory results; reports contain every required section |
| Database integrity (NFR-06, QA-01, QA-03, QA-04) | UPDATE and DELETE attempted on every history table; audit entries checked for every write; archived source copies checked by hash | Every write refused; one audit entry per action with user and UTC time; hashes match |
| Overrides and exclusions (MDA-05, TRK-08) | Override a value, exclude and re-include a session | Origins recorded; statistics follow the current state; history kept |
| Reports (REP-01 … REP-04, REP-06, REP-08) | Render HTML and PDF from fixture results; HTML structure snapshot; PDF text extraction; CSV/XLSX round trip; status JSON validated against the shared schema | Required sections and provenance present; exports re-import identically; JSON valid |
| Reproducibility (NFR-02) | Ingest the same folder twice into empty databases | Identical metrics and statuses |
| Backup and export (TRK-11, QA-06) | Backup, restore into an empty folder, export audit trail | Restored database identical; audit CSV complete |

### 2.3 Level 3: System verification (per release; automated where possible)

| Area | Approach | Pass criteria |
|---|---|---|
| CLI (UI-02) | Scripted scenarios for every command in a temporary workspace | Exit codes, outputs, and logs as specified |
| Web interface (UI-01, UI-03, UI-05, UI-06) | Streamlit `AppTest` scripts per page, plus a manual GUI test script (`docs/validation/GUI_TEST_SCRIPT.md`, written in M4) run on the packaged app | All steps complete; UI responsive during long ingests; operator name attached to records |
| Watch folder and schedule (AUT-01 … AUT-03, AUT-05) | Drop files over time into a watched folder, including duplicates and a corrupt file; run `powerwidget run` from cron / Task Scheduler at a short interval, with two overlapping runs | Every valid file processed exactly once; failures logged without stopping the run; alert file written for an injected FAIL |
| Backups (AUT-06) | Scheduled backup with retention 3 over 5 runs | 3 verified backups kept |
| Packaged app (NFR-04, NFR-11) | Download the release zip on clean Windows 11 and Linux machines; run the smoke test; check listening sockets | Starts with no Python installed; listens only on 127.0.0.1; no outbound connections |
| Self-test (QA-05) | `powerwidget selftest` on each platform | All checks pass; IQ/OQ record written |
| Performance (NFR-03) | Benchmark folder of 500 synthetic files; 3-year, 8-laser trend report | Within the limits on the reference hardware |

### 2.4 Level 4: Validation (with facility staff)

Each activity has a protocol in `docs/validation/protocols/` (written in M5,
from the PSFWidget protocol template) and a signed test record.

| ID | Activity | Method | Acceptance criteria | Needs |
|---|---|---|---|---|
| VAL-01 | **Ingest accuracy** | Ingest ≥ 30 real files (every microscope and software version in scope, ≥ 3 months of measurements). A second person checks a random sample of ≥ 200 readings and all session metadata against the source files | 100 % of sampled values and metadata match; every file accounted for in the ingest summary | UN-01, UN-02, UN-03, UN-11 |
| VAL-02 | **Metric agreement** | Recompute the metrics for ≥ 10 sessions in an independent spreadsheet (prepared by facility staff, not the developer) | Agreement to the displayed precision for every metric (NFR-01) | UN-04, UN-09 |
| VAL-03 | **Measurement repeatability** | Measure each laser of one microscope 10 times in one day (sensor removed and replaced each time) and on 5 days by 3 operators | Repeatability and reproducibility CV reported per laser; these set the realistic noise floor and confirm or adjust the default spec limits (Q6) and baseline length | UN-04, UN-06 |
| VAL-04 | **Known-perturbation sensitivity** | Reduce power deliberately (lower set point recorded as nominal, ND filter in the path, slight fiber misalignment on a test system, wrong meter wavelength setting) | Each perturbation is flagged by the expected spec limit, Westgard rule, or metadata warning in the session report | UN-05, UN-06 |
| VAL-05 | **Retrospective history** | Load all historical power files for ≥ 2 microscopes with known events (laser replacement, service, realignment) | Known events appear as shifts in the charts; after recording the events and re-baselining, the charts match staff's account of each laser's history | UN-06, UN-07 |
| VAL-06 | **Parallel-run field trial** | ≥ 8 weeks of routine use (watch folder and scheduled reports) on 2 production microscopes alongside the current routine | Every issue found by the current routine is also flagged; false alarms (Westgard rejection with no assignable cause) ≤ 1 per laser per quarter, or justified | UN-05, UN-14 |
| VAL-07 | **Usability** | 3–5 representative users (manager, operator, researcher) perform scripted tasks on the packaged app, including a lookup of power at a set point; think-aloud and SUS questionnaire | Task completion ≥ 90 %; ingest-to-report ≤ 10 min (NFR-07); SUS ≥ 70; operators complete a capture from the printed method sheet without help | UN-09, UN-10, UN-15 |
| VAL-08 | **Report fitness and QA-suite consistency** | Facility manager, a QA reviewer, and one external reader review session and trend reports side by side with PSFWidget reports; reviewer approves a report in the tool | Reports understandable without the tool; status and provenance clear; layout and status consistent with PSFWidget; approval recorded | UN-08, UN-12, UN-13 |

## 3. Test data strategy

| Dataset | Content | Source | Storage |
|---|---|---|---|
| **SYN-CSV** | Synthetic session files in the canonical layout and in each supported vendor layout: several lasers, set-point sweeps, stability series, and injected defects (missing unit, µW values, decimal commas, BOM, wrong meter wavelength, laser missing) | Seeded generator (`powerwidget.synthetic`, WP1) | Generated in CI |
| **LJ-SIM** | Longitudinal series per laser with injected shifts, slow decline, increased variance, and events | Seeded generator | Generated in CI |
| **GOLD-CSV** | Small real files per microscope and software version, de-identified (operator names replaced) | Facility | In `tests/data/gold/` if the facility agrees they may be public (they contain no images or personal data once de-identified); otherwise local-only with a SHA-256 manifest |
| **REF-HIST** | Full historical record for VAL-01 and VAL-05 | Facility archive | External storage with manifest |
| **REF-PERT** | Perturbed measurements for VAL-04 | Facility, per protocol | External storage with manifest |

All generators use fixed seeds. Each external dataset has a manifest (file,
hash, microscope, lasers, date, expected outcome).

## 4. Traceability

[`traceability.csv`](traceability.csv) lists every requirement with its
priority, the needs it serves, its verification methods, and the validation
activities that cover those needs. It is generated from
[REQUIREMENTS.md](REQUIREMENTS.md) and §2.4 of this plan:

```bash
python tools/build_traceability.py          # rewrite docs/traceability.csv
python tools/build_traceability.py --check  # fail if it is out of date or coverage is incomplete
```

The `--check` mode (run in CI) fails if a requirement has no need or no
verification method, if an ID is duplicated, if a need has no requirement, or
if a need is not covered by any validation activity. From M1 on, each test
will name the requirement IDs it verifies (as `@pytest.mark.req("IMP-05")`),
and the matrix will gain a column listing those tests; a Must requirement
with no test fails the check from M3 on.

## 5. V&V by milestone

| Milestone | V&V activities | Exit criteria |
|---|---|---|
| M0 Foundation | CI running (lint, type check, tests, traceability check); sample files collected; this plan reviewed | Plan approved; GOLD-CSV for the first microscope in hand |
| M1 Ingest and database | Level 1 for IMP, MDA; Level 2 golden-file and folder ingest; database integrity tests | All IMP/MDA Must requirements verified |
| M2 Metrics and session report | Level 1 for MET, status logic; Level 2 pipeline and report tests | MET and REP-01, REP-03, REP-06, REP-07 verified |
| M3 Tracking and trend report | Westgard and baseline tests; LJ-SIM pipeline; trend report tests | TRK and REP-02 verified |
| M4 Web interface | AppTest scripts; GUI test script draft; usability dry run | UI Must requirements verified |
| M5 Automation, packaging, GLP | Level 3 in full; self-test; protocols written | All Must requirements verified; release candidate built |
| M6 Validation and release | VAL-01 … VAL-08 executed; anomalies resolved; V&V summary signed | Validation summary approved; v1.0 released |

## 6. Anomaly management

Anomalies found in any V&V activity are logged as GitHub issues with the label
`anomaly`, the requirement ID, severity (critical / major / minor), and the
test record that found them, following the PSFWidget anomaly-log template.
Critical and major anomalies block release; minor ones may be deferred with a
documented justification in the V&V summary.

## 7. Deliverables and records

- This plan, [NEEDS.md](NEEDS.md), [REQUIREMENTS.md](REQUIREMENTS.md), and
  [traceability.csv](traceability.csv), versioned with the code.
- CI test reports per commit and pull request.
- Signed test records for Level 3 and each VAL activity
  (`docs/validation/records/`).
- IQ/OQ records from `powerwidget selftest` for each installation.
- V&V summary report per release.

## 8. Change control

A change to a requirement updates REQUIREMENTS.md, regenerates the matrix, and
names the affected tests in the pull request. A change to a mapping file,
spec limits, or the Westgard configuration is a configuration change: it is
recorded by hash with every result (QA-03) and, for released defaults, noted
in the changelog. After v1.0, a change that affects metrics or status logic
requires re-running the affected Level 1–2 tests and VAL-02.
