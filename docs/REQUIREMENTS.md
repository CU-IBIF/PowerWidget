# PowerWidget: Requirements

**Status:** Draft v0.1, for review
**Date:** 2026-12-08
**Companion documents:** [Needs](NEEDS.md) · [Architecture](ARCHITECTURE.md) · [Input format](INPUT_FORMAT.md) · [V&V plan](VV_PLAN.md) · [Development plan](DEVELOPMENT_PLAN.md)

Requirement IDs are stable and are referenced by the traceability matrix
([traceability.csv](traceability.csv)), by tests, and by the V&V plan.
Priority uses MoSCoW: **M** = Must, **S** = Should, **C** = Could. The
"Needs" column lists the user needs in [NEEDS.md](NEEDS.md) each requirement
serves.

---

## 1. Scope

### 1.1 In scope (v1.0)

- Ingestion of folders of laser-power CSV files from facility microscopes,
  through configurable CSV profiles.
- An append-only SQLite results database with an audit trail.
- Per-laser metrics, specification limits, Levey-Jennings charts, and
  Westgard rules.
- Session and trend reports (HTML, PDF), CSV and XLSX exports.
- A browser user interface served by a single Rust program, and a CLI.
- Scheduled, unattended ingestion, reporting, and backup.
- GLP-style records consistent with PSFWidget.

### 1.2 Out of scope (v1.0)

- Controlling the microscope or the power meter (PowerWidget reads what
  they write; it does not take measurements).
- Image data of any kind.
- Email, Teams, or Slack delivery (status files are written for other
  tools to act on, as in PSFWidget).
- Spectral measurements (wavelength accuracy, line width) beyond recording
  the wavelength the file states.
- A multi-site deployment with central accounts. v1.0 is one service per
  facility, with the authentication model of the reservation reporting tool
  (open question Q4).

---

## 2. Definitions

| Term | Meaning |
|---|---|
| **Instrument** | A microscope, identified as in PSFWidget profiles (e.g. `AXR-NSPARC`, `SP8`, `LSM980`). |
| **Laser line** | One installed laser (or one line of a multi-line laser), identified by instrument + nominal wavelength + optional label (e.g. `488`, `561-DPSS`). |
| **Set point** | The commanded output (e.g. AOTF or laser % or mW command) at which a reading was taken. |
| **Reading** | One power value for one laser line at one set point at one time. |
| **Session** | All readings of one measurement run on one instrument (usually one CSV file). |
| **Measurement plane** | Where the sensor sat (e.g. sample plane under the objective, fibre output). Readings from different planes are never mixed on one chart. |
| **CSV profile** | A TOML file that tells PowerWidget how to read one vendor's CSV layout. |

---

## 3. Requirements

### 3.1 Data import (IMP)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| IMP-01 | The system shall ingest every CSV file in a configured folder (optionally recursive, with file-name patterns), for one instrument per folder or with the instrument taken from file content or file name pattern. | M | UN-01 |
| IMP-02 | The system shall read CSV files through **CSV profiles** (TOML) that map vendor columns, header/metadata blocks, units, delimiters, decimal separators, encodings, and date formats onto the common reading model ([INPUT_FORMAT.md](INPUT_FORMAT.md)). Adding a microscope shall need a new profile, not new code, for any layout that is a table with an optional key-value header. | M | UN-01, UN-02 |
| IMP-03 | The system shall extract per reading: laser line (wavelength, label), set point and its unit, measured power and its unit, time stamp; and per session where present: instrument ID or serial, software version, sensor model and serial, sensor wavelength-correction setting, measurement plane, objective, operator. | M | UN-01, UN-13 |
| IMP-04 | The system shall convert power to milliwatts and record the original value and unit. Unknown units shall be an error. | M | UN-04 |
| IMP-05 | The system shall validate each file and refuse a file that lacks a required field (laser wavelength, power, unit, time stamp) or has unparseable rows, naming the file, row, and field. A refused file shall be recorded with its reason and shall not stop the other files. | M | UN-02 |
| IMP-06 | The system shall record the SHA-256 of each source file and shall skip a file whose hash is already in the database (reporting it as a duplicate), regardless of its name or location. | M | UN-03, UN-13 |
| IMP-07 | The system shall leave alone files still being written (unchanged for a configurable settle time, default 60 s). | M | UN-11 |
| IMP-08 | The system shall let a user supply or override per-session metadata missing from the file (e.g. sensor serial, measurement plane), recording that the value came from the user, by whom, and when. | S | UN-13 |
| IMP-09 | The system shall recognise the laser lines an instrument has from its instrument configuration and warn when a session lacks an installed line or contains an unknown one. | S | UN-04 |
| IMP-10 | The system shall support files that hold repeated readings over time at one set point (a stability trace) as well as files with one reading per set point. | S | UN-10 |
| IMP-11 | The system shall provide `powerwidget inspect <file>` that shows how a CSV profile reads a file (parsed metadata, first rows, warnings) without writing to the database, to help write profiles. | S | UN-02 |

### 3.2 Metrics (MET)

All metrics are per laser line per session.

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| MET-01 | **Power at the reference set point** (mW): the reading at the laser's configured reference set point (default 100%, or the nearest set point present, which is then reported). Where repeated readings exist, the mean is used and n and SD are reported. | M | UN-04 |
| MET-02 | **Ratio to specification**: MET-01 divided by the laser's specified power at the measurement plane (from the instrument configuration). | M | UN-04 |
| MET-03 | **Ratio to baseline**: MET-01 divided by the baseline mean for that laser line (TRK-04). | M | UN-04, UN-07 |
| MET-04 | **Linearity** across set points: least-squares slope (mW per % or per command unit), intercept, R², and maximum residual as % of full scale; reported when ≥ 3 distinct set points exist. | S | UN-10 |
| MET-05 | **Short-term stability** from repeated readings: mean, SD, coefficient of variation (CV %), and peak-to-peak as % of mean; reported when ≥ 5 readings at one set point exist. | S | UN-10 |
| MET-06 | **Zero / dark offset**: the reading with the laser off or at 0% where present, reported and (if the CSV profile says so) subtracted, with the choice recorded. | S | UN-04 |
| MET-07 | **Session completeness**: number of installed lines measured vs. configured. | M | UN-04 |
| MET-08 | **Power density** at the sample (mW/cm² or W/cm²) when the instrument configuration gives a spot or field area for the objective. | C | UN-04 |
| MET-09 | The metric definitions (formulae, inclusion rules) shall be versioned; the version is stored with every result. | M | UN-13 |

### 3.3 Specification limits and status (SPC)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| SPC-01 | The system shall evaluate user-configured specification limits per laser line (e.g. ratio to spec ≥ 0.7; linearity R² ≥ 0.99; stability CV ≤ 2%) and report pass/fail for each. | M | UN-04, UN-05 |
| SPC-02 | The system shall give each laser line and each session a status: **FAIL** (spec limit failed or Westgard rejection rule broken), **WARNING** (Westgard warning, or completeness/metadata warning), **PASS**, or **NOT EVALUATED** (no spec limits and no control limits yet), using the same logic and vocabulary as PSFWidget. | M | UN-05, UN-14 |

### 3.4 Tracking and statistical process control (TRK)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| TRK-01 | The system shall persist all readings, per-laser metrics, session metadata, metric-definition version, software version, CSV-profile hash, and source-file provenance in a local SQLite database. | M | UN-13 |
| TRK-02 | Results shall be keyed by **instrument → laser line → measurement plane (→ objective where stated)**, dated by the time stamp in the file (falling back to the file's modification time, flagged, only when the file has none). | M | UN-07 |
| TRK-03 | The system shall draw **Levey-Jennings charts** for each tracked metric (MET-01 at minimum; MET-02 to MET-05 when present): session values over time with mean and ±1, ±2, ±3 SD lines, spec limits, and events. | M | UN-07 |
| TRK-04 | Control limits shall come from a baseline: the first N valid sessions after the last re-baseline (default N = 20), or a user-entered target mean and SD. With fewer than 5 sessions no limits are drawn ("collecting baseline: k of 5"); from 5 to N − 1 limits are **provisional** and labelled so. (Same rules as PSFWidget.) | M | UN-07, UN-14 |
| TRK-05 | The system shall evaluate **Westgard rules** per metric (1₂ₛ warning; 1₃ₛ, 2₂ₛ, R₄ₛ, 4₁ₛ, 10ₓ rejection; configurable per metric), giving results identical to PSFWidget's engine on shared test vectors. | M | UN-07, UN-14 |
| TRK-06 | The system shall record **events** (laser replaced, fibre/AOTF realigned, sensor recalibrated or changed, service visit, other) with time, person, and note; show them on charts; and allow a **re-baseline** from an event. History is preserved. | M | UN-08 |
| TRK-07 | The system shall let a user exclude a session or one laser line of a session from statistics with a reason, and re-include it, without deleting anything. | M | UN-09 |
| TRK-08 | The system shall report a drift estimate (least-squares slope over the last 10 sessions of the current baseline, in % per 30 days) and the projected date at which a spec limit will be crossed. | S | UN-07 |
| TRK-09 | Sensor changes (different sensor serial) shall be flagged on the chart and offered as an event, since they can shift readings. | S | UN-08, UN-13 |
| TRK-10 | The system shall export and import the database (or one instrument's history) to move results between machines. | S | UN-16 |

### 3.5 Reporting and export (REP)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| REP-01 | The system shall produce a **session report**: instrument and session metadata; a table per laser line (power, ratio to spec, ratio to baseline, linearity, stability, status, rule violations); a power-vs-set-point plot per line; a small LJ chart per line once limits exist; warnings; provenance; overall status. | M | UN-05, UN-06 |
| REP-02 | The system shall produce a **trend report** for one instrument (or all) over a date range: LJ charts for every line, rule violations, events, exclusions, drift summary, and a summary table. | M | UN-06, UN-07 |
| REP-03 | Reports shall be available as self-contained **HTML** (one file, no external resources) and **PDF**. | M | UN-06 |
| REP-04 | Readings and metrics shall be exportable as **CSV** and **XLSX** for any filter (instrument, line, date range). | M | UN-16 |
| REP-05 | Report and export paths shall follow a configurable template (e.g. `{root}/{instrument}/{yyyy}/{date}_power_report.pdf`); existing files are never overwritten (`_2`, `_3` … is added). | M | UN-06, UN-13 |
| REP-06 | Each report shall carry provenance: software version, metric-definition version, CSV profile and its hash, source file names and hashes, analysis time (UTC), host, and operator or service account. | M | UN-13 |
| REP-07 | Reports shall use the facility branding (name, logo, footer) from configuration, with the same layout conventions as PSFWidget reports. | S | UN-14 |
| REP-08 | Before the baseline exists, the report shall say so explicitly ("LJ chart available after 5 sessions; k so far") rather than omit the section. | M | UN-07 |

### 3.6 Automation (AUT)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| AUT-01 | The system shall provide a **CLI** (`powerwidget`) to ingest, report, track, export, back up, approve, verify, and self-test, headlessly. | M | UN-11 |
| AUT-02 | The system shall run **scheduled jobs** (plain-word schedules as in PSFWidget, e.g. `daily 07:30`, and cron expressions) from its own service loop and from OS schedulers calling the CLI, sharing job state so they agree on what is due; a lock prevents overlapping runs. | M | UN-11 |
| AUT-03 | Every run shall be logged (start, end, files seen, ingested, duplicate, refused with reasons) with a JSON summary per run; one bad file shall not stop the run. | M | UN-02, UN-11 |
| AUT-04 | After each run the system shall write `STATUS.json` and, while any latest session FAILs or a run had errors, `ALERT.txt` to the output folder, in the same format as PSFWidget. | M | UN-11, UN-14 |
| AUT-05 | All settings shall come from a version-controllable TOML configuration file, validated on load, with errors naming the table and key. | M | UN-17 |
| AUT-06 | The system shall make a scheduled, checksum-verified **database backup** to a configured (network) folder with retention. | M | UN-13, UN-17 |

### 3.7 User interface (UI)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| UI-01 | The system shall serve a **web interface** from the same Rust program (`powerwidget serve`), usable in current Edge, Chrome, Firefox, and Safari without plug-ins. | M | UN-12 |
| UI-02 | The web interface shall have: a **dashboard** (every instrument and laser line with latest status, last measured, days since, sparkline); an **instrument view** (lines, latest session, events); a **laser-line view** (interactive LJ chart with hover values, events, exclusions, spec limits, baseline period); a **session view** (the session report on screen); and an **ingest log** (runs, refused files and reasons). | M | UN-04, UN-07, UN-12 |
| UI-03 | From the web interface an authorised user shall be able to: add an event, re-baseline, exclude/include a session or line with a reason, override missing metadata (IMP-08), generate and download a report or export, and approve a report. | M | UN-08, UN-09, UN-13 |
| UI-04 | The web interface shall follow the look, navigation, and authentication of the facility's reservation reporting tool (to be confirmed, Q4). Read-only viewing may be open on the facility network; every change requires a signed-in user. | M | UN-12, UN-13, UN-14 |
| UI-05 | The web interface shall upload a CSV file (drag and drop) for a one-off ingest, using the same validation as the folder ingest. | S | UN-01 |
| UI-06 | Pages shall load in under 2 s on the facility network for 5 years of weekly sessions on 10 instruments with 6 lines each. | S | UN-12 |
| UI-07 | The web interface shall meet WCAG 2.1 AA for contrast and keyboard navigation, and status shall never be conveyed by colour alone. | S | UN-12 |
| UI-08 | The system shall expose a read-only **JSON API** (documented, versioned) for the dashboard data, sessions, metrics, and status. | S | UN-14, UN-15 |

### 3.8 QA-suite integration (INT)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| INT-01 | Instrument identifiers shall be the same strings PSFWidget profiles use; the configuration shall be able to reference a PSFWidget instrument profile. | M | UN-14 |
| INT-02 | `STATUS.json` shall follow the PSFWidget schema, with `tool: "powerwidget"`, so a suite-wide overview can merge the three tools' status. | M | UN-14 |
| INT-03 | The JSON API (UI-08) shall give the latest verified power per instrument and laser line at a given date, for PSFWidget to annotate or normalise intensity trends. | C | UN-15 |
| INT-04 | The Westgard and baseline logic shall share a **test-vector file** (JSON) with PSFWidget, run in both projects' CI, so the two implementations cannot diverge silently. | M | UN-14 |

### 3.9 Non-functional requirements (NFR)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| NFR-01 | **Numerical accuracy:** metrics shall match an independent reference calculation (Python/numpy script in `tools/`) to a relative 1e-9 on the verification datasets. | M | UN-04 |
| NFR-02 | **Reproducibility:** re-ingesting the same file with the same profile and version into an empty database shall give identical stored metrics. | M | UN-13 |
| NFR-03 | **Performance:** ingesting a folder of 1,000 CSV files of ≤ 1,000 rows shall take under 60 s on a 4-core PC; a report shall render in under 10 s. | S | UN-11 |
| NFR-04 | **Platforms:** Windows 10/11 and Linux (x86-64) as a single executable with no runtime to install; macOS (Apple silicon) built in CI. | M | UN-17 |
| NFR-05 | **Robustness:** malformed, truncated, empty, or wrong-encoding files produce a clear refusal and never crash a run or the service. | M | UN-02 |
| NFR-06 | **Data integrity:** the database is never silently modified; exclusions, events, overrides, and approvals are append-only and audited (SQLite triggers, as in PSFWidget). | M | UN-13 |
| NFR-07 | **Deployment:** the database lives on local disk of the host running PowerWidget, never on a network share; reports, exports, status files, and backups may go to network folders. | M | UN-17 |
| NFR-08 | **Security:** the web service binds to localhost by default; network exposure is an explicit setting; changes require authentication (UI-04); inputs are validated; no shell is invoked with user data; dependencies are audited (`cargo audit`) in CI. | M | UN-13, UN-17 |
| NFR-09 | **Licensing:** all dependencies (Rust crates and front-end packages) are compatible with the MIT licence; GPL is excluded; checked in CI (`cargo deny`). | M | UN-17 |
| NFR-10 | **Maintainability:** ≥ 85% line coverage of the core crate; `cargo clippy -D warnings`; `rustfmt`; documented public API. | S | UN-17 |
| NFR-11 | **Usability:** a new staff member can ingest a folder and find the status of every laser within 10 minutes using the quick-start guide. | S | UN-12 |

### 3.10 Quality assurance for GLP conformance (QA)

As for PSFWidget, records shall conform to the OECD GLP principles and
OECD GLP Advisory Document No. 17 and be ALCOA+ (attributable, legible,
contemporaneous, original, accurate, complete, consistent, enduring,
available).

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| QA-01 | **Attributable records:** every session, event, exclusion, inclusion, override, report, and approval carries the person (or service account and host) and a UTC time stamp. | M | UN-13 |
| QA-02 | **Review and approval:** a session or trend report can be approved or rejected by a named person with the meaning of the signature and a comment; stored append-only and as a `<report>.signature.json` tied to the report's SHA-256; `powerwidget verify` checks it; a re-issued report gets a new version referring to the old one. | M | UN-13 |
| QA-03 | **Configuration control:** every result and run records the software version, metric-definition version, and the SHA-256 of the CSV profile and configuration used. | M | UN-13 |
| QA-04 | **Raw data linkage:** each result keeps the source file name, path, and SHA-256; the original file is optionally copied to an archive folder; reports and exports are never overwritten. | M | UN-13 |
| QA-05 | **IQ/OQ self-test:** `powerwidget selftest` ingests bundled synthetic files with known answers, checks the metrics, Westgard engine, and report rendering, records the environment, and writes an IQ/OQ record for sign-off. | M | UN-13 |
| QA-06 | **Audit trail review:** the audit trail is exportable for a date range as CSV and as a report. | S | UN-13 |
| QA-07 | **Validation records:** needs, requirements, traceability matrix, test records, and the validation summary report are kept under version control and released with each version. | M | UN-13 |

---

## 4. Default tracked metrics

Power at reference set point (mW) — always. Ratio to specification and
ratio to baseline — when spec/baseline exist. Linearity slope and R² — when
≥ 3 set points. Stability CV — when ≥ 5 repeated readings. Completeness —
always, as a count (reported, not charted).

## 5. Default specification limits (proposed; to be confirmed, Q6)

| Metric | Default limit | Rationale |
|---|---|---|
| Ratio to specification | WARNING < 0.8, FAIL < 0.6 | Typical vendor guidance for replacement under service contract is 50–70% of specified output; to be set per laser |
| Linearity R² | FAIL < 0.98 | AOTF / laser command should be near linear above threshold |
| Stability CV | WARNING > 2%, FAIL > 5% | Short-term stability of solid-state lasers is usually < 1% |
| Completeness | WARNING if any installed line missing | Missing line is often an unmeasured laser, sometimes a dead one |
