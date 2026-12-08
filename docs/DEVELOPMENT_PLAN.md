# PowerWidget: Development Plan

**Status:** Draft v0.1, for review
**Date:** 2026-12-08
**Companion documents:** [Needs](NEEDS.md) · [Requirements](REQUIREMENTS.md) · [Architecture](ARCHITECTURE.md) · [V&V plan](VV_PLAN.md)

---

## 1. Approach

- Same lifecycle as PSFWidget: needs → requirements → architecture →
  milestones with V&V gates → validation → signed v1.0.
- Build the headless core first (ingest, metrics, database, SPC, reports,
  CLI), so that data collection and baselines can start **early**; the web
  interface comes after the core is verified.
- **Start collecting baseline data at M2.** LJ charts need 5 sessions for
  provisional limits and 20 for full limits; at one session a week, that is
  5 months. Historical CSV files (HIST) may give a baseline immediately if
  they exist.
- Reuse PSFWidget designs (status logic, Westgard rules, append-only store,
  signatures, status files) rather than re-inventing them; reuse is enforced
  by shared test vectors, not shared code (different languages).

## 2. Work breakdown

Task IDs map to requirements (in brackets).

### WP0 — Foundation
- T0.1 Cargo workspace (`core`, `web`, `cli`), `rust-toolchain.toml`, rustfmt, clippy, GitHub Actions matrix (Windows, Linux, macOS), `cargo deny`/`cargo audit`, coverage [NFR-04, NFR-09, NFR-10].
- T0.2 Contributor guide, branching and release policy, CHANGELOG, LICENSE (MIT, to confirm) [QA-07].
- T0.3 **Collect sample CSV files** from every microscope and every software version, with a note of what was measured (Q1). Anonymise operator names. Build the GOLD-CSV manifest.
- T0.4 Spikes (≤ 2 days each): (a) PDF via Typst vs headless Chromium; (b) front-end stack and auth to match the reservation reporting tool (Q4); (c) uPlot LJ chart with event markers and baseline shading. Record decisions in ARCHITECTURE.md.
- T0.5 Synthetic data generator and numpy reference calculation (`tools/`) [NFR-01].
- T0.6 Import PSFWidget's Westgard/baseline cases as `tests/vectors/westgard.json`; add a sync check (CI job that compares with PSFWidget's copy) [INT-04].

### WP1 — Ingest
- T1.1 Common model types and validation [IMP-03, IMP-05].
- T1.2 CSV profile schema and reader: header blocks, long and wide layouts, encodings, decimal comma, units, time zones [IMP-02, IMP-04].
- T1.3 Profiles for each facility microscope from T0.3, with golden tests.
- T1.4 Instrument configuration (laser inventory, specs, reference set points) [IMP-09, INT-01].
- T1.5 Folder scan: patterns, recursion, settle time, ledger, SHA-256 dedup [IMP-01, IMP-06, IMP-07].
- T1.6 `powerwidget inspect` [IMP-11]; stability-trace support [IMP-10]; metadata overrides [IMP-08].

### WP2 — Metrics and database
- T2.1 SQLite schema v1 with append-only triggers, audit log, migrations table [TRK-01, NFR-06, QA-01].
- T2.2 Persist sessions and readings with provenance [TRK-01, TRK-02, QA-03, QA-04].
- T2.3 Metrics MET-01 … MET-07 with metric version [MET-01 … MET-07, MET-09]; MET-08 later.
- T2.4 Reproducibility test [NFR-02]; numpy cross-check [NFR-01].

### WP3 — Specification limits and SPC
- T3.1 Spec-limit evaluation and status logic matching PSFWidget [SPC-01, SPC-02].
- T3.2 Baselines (first N, target, provisional), Westgard engine [TRK-04, TRK-05].
- T3.3 Events, re-baseline, exclusions/inclusions, sensor-change flag [TRK-06, TRK-07, TRK-09].
- T3.4 Drift estimate and projected spec crossing [TRK-08].
- T3.5 Static LJ and power-vs-set-point figures (SVG) [TRK-03].

### WP4 — Reports, exports, automation
- T4.1 Block-based report model; HTML (self-contained) and PDF renderers [REP-01 … REP-03, REP-08].
- T4.2 Session and trend reports with provenance and branding [REP-06, REP-07].
- T4.3 CSV/XLSX exports; path templates without overwrite [REP-04, REP-05].
- T4.4 CLI: `ingest`, `inspect`, `report`, `track` (status, event, exclude, include, export, import), `backup`, `check-config`, `run`, `serve` [AUT-01, TRK-10].
- T4.5 Scheduler, lock, job state shared with OS schedulers; run logs and summaries [AUT-02, AUT-03].
- T4.6 `STATUS.json` / `ALERT.txt` in PSFWidget format [AUT-04, INT-02].
- T4.7 Verified backups with retention; local-DB check [AUT-06, NFR-07].
- T4.8 Config validation [AUT-05].

### WP5 — Web interface
- T5.1 axum server, routing, embedded assets, bind-address default, auth integration [UI-01, UI-04, NFR-08].
- T5.2 Dashboard, instrument, laser-line (interactive LJ), session, reports, ingest, admin pages [UI-02].
- T5.3 Change actions with reasons and attribution; upload [UI-03, UI-05].
- T5.4 JSON API v1 + OpenAPI document [UI-08, INT-03].
- T5.5 Performance with the 15,600-session dataset; accessibility [UI-06, UI-07].
- T5.6 Playwright smoke tests and web test script.

### WP6 — GLP conformance
- T6.1 Report approval, signature files, versioning, `verify` [QA-02].
- T6.2 `selftest` with IQ/OQ record [QA-05].
- T6.3 Audit export and review report [QA-06].
- T6.4 Validation document set and release checklist [QA-07].

### WP7 — Documentation and release
- T7.1 Install guide (Windows service, systemd, reverse proxy), user manual, quick start [NFR-11].
- T7.2 Profile-writing guide with `inspect` walkthrough.
- T7.3 Release builds (signed Windows executable if the facility requires it), checksums, release notes.

### WP8 — Validation execution
- T8.1 VAL-01 real-file ingestion; T8.2 VAL-02 agreement; T8.3 VAL-03 noise floor → set spec limits (Q6).
- T8.4 VAL-04 perturbations (needs service engineer time, Q7); T8.5 VAL-05 parallel run; T8.6 VAL-06 usability and report fitness.
- T8.7 V&V summary report and sign-off.

### WP9 — Integration with PSFWidget (after v1.0 core, optional)
- T9.1 PSFWidget reads `/api/v1/power` to annotate intensity trends with the laser power of the day, or warn when power differs from its baseline [INT-03].
- T9.2 Suite overview page or report combining `STATUS.json` from PSFWidget, MicrotubuleWidget, and PowerWidget (to be agreed with the suite; may live in a separate repo).

## 3. Milestones

Durations are indicative for one developer with facility staff available
for data and validation; refined after M1.

| Milestone | Content | Exit criteria | Est. end |
|---|---|---|---|
| **M0 Foundation** | WP0 | CI green on 3 OSes; needs and requirements approved; sample CSVs from every microscope received; spikes decided | Week 2 |
| **M1 Ingest** | WP1 | Every GOLD-CSV file parses to its expected JSON; all refusal cases correct; `inspect` works | Week 4 |
| **M2 Metrics + DB** | WP2 | Metrics match numpy reference; DB append-only and audited; **baseline data collection starts** on all microscopes | Week 6 |
| **M3 SPC** | WP3 | Westgard vectors pass in both projects; LJ figures; status logic matches PSFWidget | Week 8 |
| **M4 Reports + automation (alpha)** | WP4 | Session and trend reports (HTML, PDF); scheduled unattended ingestion on a test machine for 7 days; alerts and backups verified | Week 11 |
| **M5 Web + GLP (beta)** | WP5, WP6, T8.1–T8.3 | Web UI complete on 4 browsers; approvals and selftest; VAL-01–03 passed; beta on ≥ 2 microscopes | Week 16 |
| **M6 Validation + v1.0** | WP7, T8.4–T8.7 | ≥ 8-week parallel run; VAL-04–06 passed; V&V summary signed; v1.0 released | Week 24 (parallel run sets the pace) |
| **M7 Suite integration** | WP9 | PSFWidget uses PowerWidget power data; suite status overview | After v1.0 |

**Critical path:** sample CSVs (Q1) → profiles (T1.3) → ingest and DB
(M2) → baseline accumulation (≥ 5 sessions per line for provisional LJ
limits) → parallel run (VAL-05) → v1.0.

**LJ availability:** LJ charts appear in reports and the web UI once a
line has 5 valid sessions (provisional) and become full at 20 (TRK-04).
If historical CSV files exist, ingesting them in M2 gives LJ charts from the
first report; otherwise the first provisional charts appear about 5 weeks
after M2 with weekly measurements.

## 4. Definition of done (per task)

Code merged with tests named by requirement ID; clippy and fmt clean;
coverage not reduced; docs updated (user manual, traceability.csv);
CHANGELOG entry; anomaly issues linked where relevant.

## 5. Roles

| Role | Responsibility |
|---|---|
| Project lead | Plan, requirements, validation protocols, releases |
| Developer | WP0–WP7, verification records |
| Facility manager | Approves needs, requirements, protocols, spec limits; signs V&V summary |
| Facility staff | Supply CSV files; run measurements; take part in VAL-03 to VAL-06 |
| Service engineer | Assists VAL-04 perturbations |
| Reservation tool maintainer | Advises on UI, auth, deployment conventions (Q4) |
| PSFWidget maintainer | Keeps shared vectors and status schema in step (INT-02, INT-04) |

## 6. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| CSV layouts unknown, vary by software version, or change on vendor update | Ingest fails or mis-reads | Profiles not code; golden files per version; strict validation refuses rather than guesses; `inspect` for quick new profiles; refused files are visible on the dashboard |
| Wrong laser line assignment (e.g. 488 vs 491) | Wrong history | Match within ±3 nm to configured lines; ambiguity is a refusal; VAL-01 checks zero mis-assignments |
| Measurement method varies (sensor position, objective, wavelength correction off, sensor not zeroed) | Noisy LJ, false alarms | Record plane, objective, sensor serial; flag changes; SOP for the measurement (Q5); VAL-03 sets the real noise floor |
| Sensor changes or recalibration shift readings | Spurious step | Sensor-change flag and suggested event/re-baseline (TRK-09) |
| Too few sessions for meaningful LJ limits | No early warning for months | Ingest historical files; provisional limits from 5; spec limits work from session 1 |
| Rust/web stack diverges from the reservation tool | Two styles to maintain | Spike T0.4 with that tool's maintainer before WP5 |
| Westgard implementations diverge between Python and Rust | Inconsistent QA status | Shared test vectors in both CIs (INT-04) |
| Web service exposed on the network | Security incident | Localhost default, auth for changes, reverse proxy, `cargo audit`, ZAP scan (NFR-08) |
| PDF rendering differs across OSes | Report records not reproducible | Typst with embedded fonts; PDF text checks in CI |
| Database on a network share corrupts | Data loss | Refuse/warn on network paths (NFR-07); verified backups (AUT-06) |

## 7. Decisions so far

| # | Decision | Why |
|---|---|---|
| D1 | No napari GUI; web UI + CLI | No image data; users want browser access (UN-12) |
| D2 | Rust single executable with embedded web assets | Requested style; no runtime installs (UN-17) |
| D3 | SQLite, append-only by triggers | Same proven design as PSFWidget (NFR-06) |
| D4 | CSV layouts handled by TOML profiles, adapters only as exception | New microscopes without new code (IMP-02) |
| D5 | Baseline policy and Westgard rules identical to PSFWidget | Consistency across the suite (UN-14) |

## 8. Open questions

| # | Question | Needed by | Owner |
|---|---|---|---|
| Q1 | **Sample CSV files** from each microscope (and each software version), with which microscope/software writes them, and whether historical files exist | M0 | Facility manager |
| Q2 | Does one CSV file hold one session for all lasers, or one laser, or an appended log? Is power measured at several set points or only one? Are repeated readings (stability traces) recorded? | M0 | Facility staff |
| Q3 | Where is the sensor during measurement (sample plane under which objective; fibre output)? Is it always the same objective? | M0 | Facility staff |
| Q4 | **Reservation reporting tool**: front-end framework, templating, authentication (LDAP/AD, SSO, reverse proxy), hosting, styling to reuse. Can PowerWidget run behind the same proxy? | T0.4 / before WP5 | Tool maintainer |
| Q5 | Is there an SOP for the power measurement (frequency, warm-up time, sensor zeroing, wavelength correction)? Should PowerWidget flag "overdue" lines and after how many days? | M2 | Facility manager |
| Q6 | Laser specifications per line (power at the measurement plane) and the facility's acceptance limits (or vendor service thresholds) | M3 | Facility manager / vendor |
| Q7 | Availability of the service engineer for VAL-04 perturbations | M5 | Facility manager |
| Q8 | Where should reports, status files, and backups go (network paths); who receives alerts and how (status file consumers)? | M4 | Administrator |
| Q9 | Content of the MicrotubuleWidget text referred to in the request (the repository is empty at the time of writing) and any shared suite requirements | M0 | Project lead |
| Q10 | Licence (MIT as PSFWidget?) and whether Windows executables need code signing | M0 / M6 | Facility manager / IT |
