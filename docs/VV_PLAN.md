# PowerWidget: Verification & Validation (V&V) Plan

**Status:** Draft v0.1, for review
**Date:** 2026-12-08
**Companion documents:** [Needs](NEEDS.md) · [Requirements](REQUIREMENTS.md) · [Development plan](DEVELOPMENT_PLAN.md) · [Traceability](traceability.csv)

---

## 1. Purpose

- **Verification** — *did we build it right?* Every requirement in
  [REQUIREMENTS.md](REQUIREMENTS.md) is met.
- **Validation** — *did we build the right thing?* PowerWidget meets the
  user needs in [NEEDS.md](NEEDS.md): it reads the facility's real files,
  its numbers agree with the meter, and it flags real laser changes without
  crying wolf.

The structure is the V-model used by PSFWidget:

```
 User needs (NEEDS.md) ─────────────────────────► Validation (VAL-01…VAL-06)
   Requirements (REQUIREMENTS.md) ─────────────► System tests (CLI, web, scheduled runs)
     Architecture (ARCHITECTURE.md) ──────────► Integration tests (ingest→DB→report, web API)
       Module design ────────────────────────► Unit tests (parsers, metrics, Westgard, templates)
```

Legend used below and in the matrix: **U** unit, **I** integration,
**S** system, **V** validation, **R** review/inspection.

---

## 2. Verification levels

### 2.1 Level 1 — Unit (automated, every commit)

| Area | Approach | Pass criteria |
|---|---|---|
| CSV parsing | Table-driven fixtures: delimiters (`,` `;` tab), decimal comma, quoting, BOM, UTF-16, Latin-1, CRLF/LF, blank lines, trailing delimiters, key-value header blocks, wide and long layouts | Parsed model equals the expected JSON for every fixture |
| Validation | Fixtures missing each required field, non-numeric values, unknown units, bad dates, empty file, header only, truncated last line | Correct refusal with file, row, field named (IMP-05); no panic |
| Unit conversion | W, mW, µW (`uW`, `µW`, `μW`), nW; set-point units | Exact to 1e-12 relative |
| Metrics | Hand-built readings with known answers: reference set point present / nearest, repeated readings, ≥ 3 set points for linearity, zero offset, stability | Match the numpy reference (`tools/reference_metrics.py`) to 1e-9 relative (NFR-01) |
| Baseline statistics | Known series; provisional/full thresholds at 4, 5, 19, 20 sessions; exclusions inside the baseline; target mean/SD | Mean/SD to 1e-12; labels as specified (TRK-04) |
| Westgard engine | **Shared vectors** `tests/vectors/westgard.json` (copied from PSFWidget and kept in sync): each rule triggering and not triggering, boundaries, excluded points, re-baselines | 100% agreement; same vectors pass in PSFWidget CI (INT-04) |
| Status logic | Matrix of spec × Westgard × completeness × no-limits cases | Matches PSFWidget's status table (SPC-02) |
| Drift | Synthetic linear decline with noise | Slope within 2 SE of truth; projection date within tolerance (TRK-08) |
| Path templates | All tokens, illegal characters, collisions | Valid paths, no overwrite (REP-05) |
| Config/profile loading | Unknown keys, wrong types, missing tables | Error names table and key (AUT-05) |
| Property tests | `proptest`: random CSVs that are valid by construction round-trip; random byte strings never panic the parser | No failures over 10,000 cases per run (NFR-05) |

### 2.2 Level 2 — Integration (automated, every PR)

| Area | Approach | Pass criteria |
|---|---|---|
| Golden vendor files (**GOLD-CSV**) | ≥ 3 real files per microscope (once received, Q1), each with an expected JSON of the parsed session and readings | Exact match |
| Ingest → DB → metrics | Ingest a synthetic folder (SYN-A) into an empty DB | DB rows equal in-memory results; metrics as expected |
| Duplicate handling | Same file under a new name / path / folder; same name with different content | Duplicate skipped by hash; different content ingested (IMP-06) |
| Partial writes | File grows during scan | Not ingested before settle time (IMP-07) |
| Append-only | Attempt UPDATE/DELETE on every history table | Refused by trigger; attempt logged (NFR-06) |
| Audit | Every write path (ingest, event, exclusion, override, approval) | One audit row with person, host, UTC time (QA-01) |
| Reports | Render session and trend reports from fixtures in HTML and PDF; extract PDF text | Required sections present (REP-01, REP-02, REP-06, REP-08); HTML has no external references (REP-03) |
| Exports | CSV/XLSX round trip | Values identical to DB |
| Web API | HTTP tests against an in-process server: every route, auth required for changes, 4xx on bad input | As specified (UI-01…UI-08, NFR-08) |
| Reproducibility | Ingest the same folder into two empty DBs | Identical metric rows (NFR-02) |
| Suite compatibility | `STATUS.json` validated against PSFWidget's schema; a PowerWidget signature file checked by PSFWidget's `verify` | Valid / verified (INT-02, QA-02) |

### 2.3 Level 3 — System (per release; automated where possible)

| Area | Approach | Pass criteria |
|---|---|---|
| CLI | Scripted scenarios per subcommand in a temp workspace | Exit codes, outputs, logs as specified (AUT-01) |
| Scheduled ingestion | Built-in scheduler at compressed interval; files dropped over time incl. duplicates, a corrupt file, an unknown layout | Each valid file once; bad files refused with reason; run continues (AUT-02, AUT-03, NFR-05) |
| Soak | `powerwidget serve` with scheduler for 7 days on Windows and Linux | No missed runs; memory growth < 10%; web responsive |
| Alerts | Inject a session breaking 1₃ₛ, and one failing a spec limit | FAIL in report; `ALERT.txt` written; dashboard shows FAIL (AUT-04, SPC-02) |
| Backup and restore drill | Scheduled backup; restore to a clean machine | Checksum verified; restored DB passes integrity check and shows identical dashboard (AUT-06) |
| Web UI | Manual test script (`docs/validation/WEB_TEST_SCRIPT.md`, written in M5) on Edge, Chrome, Firefox, Safari; Playwright smoke tests in CI | All steps pass (UI-01…UI-05) |
| Performance | 10 instruments × 6 lines × 5 years weekly (≈ 15,600 sessions) | Pages < 2 s (UI-06); 1,000-file ingest < 60 s (NFR-03) |
| Accessibility | axe-core scan in Playwright; keyboard-only walkthrough | No WCAG 2.1 AA violations (UI-07) |
| Security | `cargo audit`, `cargo deny`; OWASP ZAP baseline scan of the web service; bind-address default check | No high findings (NFR-08, NFR-09) |
| Install / IQ-OQ | Install from release artefact on Windows and Linux; run `selftest` | Passes; IQ/OQ record written (NFR-04, QA-05) |

### 2.4 Level 4 — Validation (with facility staff)

Protocols are outlined in [validation/protocols](validation/protocols/README.md)
and are approved **before** execution.

| ID | Activity | Method | Acceptance criteria |
|---|---|---|---|
| VAL-01 | **Real-file ingestion** | Ingest the full history of CSV files available from every facility microscope (all software versions) | 100% of valid files ingested; every refusal is a genuinely invalid file with a correct reason; zero mis-assigned laser lines (UN-01, UN-02) |
| VAL-02 | **Agreement with the meter** | For ≥ 3 instruments × all lines, compare PowerWidget's stored and reported values with the meter display / vendor software read by a person, and with a manual spreadsheet calculation of linearity and stability | Power identical to displayed value (within display rounding); derived metrics within 0.1% of the spreadsheet (UN-04, UN-10) |
| VAL-03 | **Repeatability / noise floor** | 10 repeat measurements in one day and 1 per day for 10 days on one instrument, same sensor | Reports CV per line; sets realistic LJ expectations; documented as the basis of spec limits (UN-07) |
| VAL-04 | **Known-change sensitivity** | Deliberate, reversible changes: reduced laser % command not declared, ND filter in path, fibre coupling detuned by service engineer, sensor swapped | Each change is flagged (WARNING or FAIL, or a sensor-change flag) at the first session after it; returning to normal clears it (UN-05, UN-07) |
| VAL-05 | **Parallel run** | ≥ 8 weeks of scheduled operation on ≥ 2 microscopes alongside the current manual practice | Every issue the current practice finds is found; false alarms (rejection with no assignable cause) ≤ 1 per line per quarter; zero missed runs (UN-11) |
| VAL-06 | **Usability and report fitness** | 3–5 users (manager, staff, engineer, researcher) do scripted tasks in the web UI; SUS questionnaire; facility manager and one external reader review a session and a trend report | Task completion ≥ 90%; time-to-status ≤ 10 min (NFR-11); SUS ≥ 70; reports understood without the tool; sign-off recorded (UN-06, UN-12, UN-14) |

---

## 3. Test data

| Dataset | Content | Source | Storage |
|---|---|---|---|
| **SYN-A** | Synthetic sessions: known power per line and set point, noise, linear and non-linear responses, zero readings, stability traces | Seeded generator `tools/make_synthetic.py` (also used by `selftest`) | Generated in CI; small copies in `tests/data/` |
| **SYN-B** | Malformed files: every refusal case of IMP-05 and NFR-05 | Hand-written | `tests/data/malformed/` |
| **LJ-SIM** | Long series with injected shift, drift, increased variance, events, exclusions | Generator | Generated in CI |
| **GOLD-CSV** | Real vendor files, ≥ 3 per microscope and software version, anonymised (operator names replaced) | Facility (Q1) | In git if anonymised and small; otherwise manifest with SHA-256 |
| **HIST** | Full historical CSV folders | Facility | External storage with manifest; used by VAL-01, VAL-05 |
| **PERT** | Sessions from VAL-04 perturbations with a log of what was changed | Facility | External storage with manifest |
| **VEC-WG** | Westgard / baseline vectors shared with PSFWidget | PSFWidget repo | `tests/vectors/` (synced) |

All generators use fixed seeds; every external dataset has a manifest
(file, hash, instrument, what was done, expected outcome).

---

## 4. Traceability

The full matrix is [traceability.csv](traceability.csv): requirement →
priority → user needs → methods → activities. Tests are tagged with the
requirement ID in their name or attribute (e.g. `#[test] fn imp_05_refuses_missing_power()`),
and CI produces a coverage-by-requirement report that fails the build if a
*Must* requirement has no passing test or a recorded R/V activity.

---

## 5. V&V by milestone

| Milestone | V&V activities | Gate |
|---|---|---|
| M0 Foundation | Needs and requirements review (R); CI live; synthetic generator self-tests; shared Westgard vectors imported | Needs and requirements approved; sample CSVs received (Q1) |
| M1 Ingest | Parser unit tests; SYN-B; GOLD-CSV integration | 100% of IMP Musts verified on synthetic and real files |
| M2 Metrics + DB | Metric unit tests vs numpy; DB append-only and audit tests; reproducibility | MET, TRK-01/02, NFR-01/02/06 verified |
| M3 SPC | Baseline and Westgard vectors; LJ-SIM; status logic | SPC and TRK Musts verified; vectors pass in both projects |
| M4 Reports + automation (alpha) | Report tests; CLI scenarios; scheduler; alerts; backup drill; 7-day soak | REP and AUT Musts verified |
| M5 Web UI + GLP (beta) | API tests; Playwright smoke; web test script; accessibility; security scan; approvals; selftest; VAL-01, VAL-02, VAL-03 | UI and QA Musts verified; VAL-01 to VAL-03 passed; beta acceptance by facility manager |
| M6 Validation + v1.0 | VAL-04, VAL-05, VAL-06; full traceability report; V&V summary | All Musts verified and validated; no open Critical/Major anomalies |

---

## 6. Anomaly management

As in PSFWidget: every failed test or validation finding is a GitHub issue
labelled `anomaly` with a severity — **Critical** (wrong values, data loss,
silent failure), **Major** (requirement not met, workaround exists),
**Minor** (cosmetic). No release with open Critical/Major anomalies without
a risk acceptance signed by the facility manager. Each fix links to a
regression test.

## 7. Records

| Record | When | Owner |
|---|---|---|
| Approved NEEDS.md and REQUIREMENTS.md (versioned) | M0 | Project lead + facility manager |
| Traceability matrix + CI coverage-by-requirement report | Continuous; frozen per release | Developer |
| CI test reports, coverage, licence and audit reports | Every PR | CI |
| Validation protocols (approved before execution) | M4 | Project lead |
| Validation reports with data manifests | M5–M6 | Project lead + facility staff |
| IQ/OQ records from `selftest` per installation | Each install | Administrator |
| V&V summary report and release sign-off | M6 / each release | Facility manager |

## 8. Change control

- Requirement changes go through a PR updating REQUIREMENTS.md and
  traceability.csv together.
- A change to a metric definition increments the metric version (MET-09).
  Affected LJ charts get an automatic event recommending a re-baseline, or
  the history is recomputed into new rows with the new version; old rows
  are kept.
- A change to a CSV profile changes its hash (QA-03); a new vendor software
  version gets new GOLD-CSV files before its profile is used in production.
