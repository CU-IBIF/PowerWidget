# PowerWidget: Requirements

**Status:** Draft v0.1, for review
**Date:** 2026-12-07
**Upstream:** [Stakeholder and User Needs](NEEDS.md)
**Downstream:** [V&V Plan](VV_PLAN.md) · [traceability.csv](traceability.csv) (generated from this file by `tools/build_traceability.py`) · [Development Plan](DEVELOPMENT_PLAN.md)

---

Requirement IDs are stable and are referenced by the V&V traceability matrix.
Where a requirement mirrors a PSFWidget requirement, the PSFWidget ID is
given in brackets so the two tools stay consistent.

- **Pri** uses MoSCoW: **M** = Must, **S** = Should, **C** = Could.
- **Needs** lists the [user needs](NEEDS.md) the requirement serves.
- **V&V** lists the verification methods (see [VV_PLAN.md §2](VV_PLAN.md#2-vv-levels)):
  **U** unit test, **I** integration test, **S** system test, **V** validation
  with facility staff, **R** review or inspection of a document or record.

Terms used below:

- **Session:** one power-measurement run on one microscope (normally one CSV
  file), covering one or more lasers.
- **Laser channel:** one installed laser line on one microscope, identified
  by microscope, nominal wavelength, and laser ID (model and serial where
  known).
- **Measurement configuration:** a laser channel plus the measurement plane
  (e.g. sample plane under a named objective, fiber output) and the set point.
- **Reading:** one power value with its time stamp, set point, and unit.

## 1. Data import (IMP)

| ID | Requirement | Pri | Needs | V&V |
|---|---|---|---|---|
| IMP-01 | The system shall ingest a user-selected folder of CSV files (optionally including sub-folders) in one operation, and single files by drag and drop or file selection. | M | UN-01 | I, S |
| IMP-02 | The system shall parse the power CSV format of the first supported microscope (to be identified; see [INPUT_FORMAT.md](INPUT_FORMAT.md)) including any metadata header block and the table of readings. | M | UN-01 | I |
| IMP-03 | The mapping from a source CSV layout to the canonical reading and metadata fields shall be defined in a versioned YAML mapping file (as in the Reservation Reporting Database), so that new layouts or software versions can be added without code changes. The loader shall select the mapping automatically by matching header signatures, or use one named by the user. | M | UN-11 | U, I |
| IMP-04 | The loader shall handle delimiter (comma, semicolon, tab), decimal separator (point or comma), text encoding (UTF-8 with or without BOM, UTF-16, Windows-1252), and line-ending variants, recording which were detected. | M | UN-01, UN-03 | U |
| IMP-05 | The system shall convert all power values to milliwatts (mW) from W, mW, µW (`uW`, `µW`, `μW`), and nW, and shall refuse a value whose unit is missing or unknown unless the mapping or instrument profile supplies a default unit. | M | UN-04 | U |
| IMP-06 | The system shall parse time stamps with the formats configured in the mapping, attach the configured time zone, and store them in UTC. The session date shall come from the file content; the file-system date is used only when the file has none and this is recorded (no dates from file names) [PSF TRK-02]. | M | UN-02 | U |
| IMP-07 | The system shall record a SHA-256 hash, the original file name and path, and the file size of each ingested file, and shall skip a file whose hash is already in the database, reporting it as a duplicate [PSF IMP-09, AUT-02]. | M | UN-03, UN-12 | I |
| IMP-08 | The system shall validate each file before storing it: required fields present (microscope, laser wavelength or ID, set point, power, unit, time stamp), values numeric and in plausible ranges (configurable, e.g. 0 ≤ power ≤ 5 000 mW, 0 ≤ set point ≤ 100 %), and microscope and laser known to an instrument profile. A file that fails shall be rejected as a whole with a message naming the file, row, and field; other files in the batch shall still load [PSF NFR-06]. | M | UN-03 | U, I |
| IMP-09 | The system shall show an ingest summary per batch: files found, loaded, duplicated, rejected (with reason), sessions created, and warnings. | M | UN-03 | I, S |
| IMP-10 | Columns that the mapping does not name shall be kept as name/value attributes of the session or reading rather than dropped. | S | UN-02, UN-11 | I |
| IMP-11 | The system shall support Excel workbooks (`.xlsx`) in the same layouts as the CSV files. | C | UN-01 | I |

## 2. Instrument profiles and metadata (MDA)

| ID | Requirement | Pri | Needs | V&V |
|---|---|---|---|---|
| MDA-01 | The system shall keep an **instrument profile** per microscope listing its installed lasers (nominal wavelength, laser ID, model, serial, nominal maximum output, and the specified minimum power at the measurement plane), its objectives or measurement planes, the reference set point(s) to track, and spec limits [PSF IMP-10]. | M | UN-04, UN-13 | U, R |
| MDA-02 | The system shall map the microscope and laser names found in files to profile entries through aliases in the profile (e.g. `"488"`, `"Laser 488 nm"`, `"L488"`), reporting any name it cannot map. | M | UN-02, UN-11 | U |
| MDA-03 | The system shall store power-meter metadata for each session: meter and sensor model and serial, calibration date, and the wavelength setting of the meter, from the file or the profile. | M | UN-02, UN-12 | I |
| MDA-04 | The system shall warn when the power meter's wavelength setting differs from the laser line by more than a configurable tolerance (default 5 nm), and when the meter's calibration date is older than a configurable interval (default 12 months) at the time of measurement. | S | UN-04, UN-05 | U |
| MDA-05 | The user shall be able to enter or override any metadata value of a session (e.g. operator, objective, a missing serial), and the system shall record for each value whether it came from the file, the profile, or the user [PSF IMP-05]. | M | UN-02, UN-12 | U, I |
| MDA-06 | Instrument names and identifiers shall follow the same conventions as PSFWidget profiles, so that results can be joined across QA tools. | S | UN-13 | R |
| MDA-07 | The system shall flag a session whose power meter or sensor serial differs from the previous session of the same microscope, show the change on the LJ chart, and offer to record it as an event (and re-baseline), since a different or recalibrated sensor can shift readings without any change in the laser. | S | UN-07, UN-12 | U, V |
| MDA-08 | The system shall keep each **measurement method** (e.g. "LSM 980 open-aperture power") as a versioned configuration file with an id, revision, status (draft / approved / retired), effective date, equipment and meter settings, the microscope-software experiment it uses (e.g. ZEN blue experiment and its export), per-laser set points, and the procedure steps; and shall record the method id, revision and SHA-256 with every result. | M | UN-12, UN-15 | U, I |
| MDA-09 | The system shall check each capture against its method (sensor model and serial, range mode, attenuation, unit, sample interval, meter wavelength, minimum sample count, and lasers not in the method) and report every difference as a warning with the result. | S | UN-04, UN-15 | U |

## 3. Power metrics (MET)

All metrics are computed per laser channel and measurement configuration in
each session. Computation is deterministic and uses double precision.

| ID | Requirement | Pri | Needs | V&V |
|---|---|---|---|---|
| MET-01 | **Power at reference set point:** mean, SD, minimum, maximum, and number of readings of the power (mW) at each tracked set point, after discarding readings in a configurable warm-up window (default 0 s). | M | UN-04, UN-09 | U |
| MET-02 | **Relative power:** power at the reference set point as a percentage of (a) the profile's specified power, (b) the laser's nominal output where given, and (c) the current baseline mean. | M | UN-04, UN-05 | U |
| MET-03 | **Linearity** (when ≥ 3 set points were measured): least-squares slope (mW per % set point), intercept, R², and the maximum deviation of any set point from the fitted line as a percentage of the fitted power at that set point. | M | UN-04 | U |
| MET-04 | **Short-term stability** (when a time series at a fixed set point is present): coefficient of variation (%), peak-to-peak variation as a percentage of the mean, and linear drift (% of mean per minute), with the duration of the series. | M | UN-04 | U |
| MET-05 | **Power-at-set-point table:** the measured power for every set point in the session, for lookup by users (UN-09), with the latest value per configuration available as a quick reference. | S | UN-09 | I, S |
| MET-06 | **Noise floor and range checks:** readings below a configurable noise floor (default 0.001 mW) or flagged by the meter as over-range shall be excluded from metrics and counted. | S | UN-04, UN-03 | U |
| MET-07 | **Missing lasers:** a laser that is in the profile but has no readings in a session shall be reported as *not measured*, not as zero power. | M | UN-05 | U |
| MET-08 | Every metric shall be stored with its unit, the number of readings used, and the settings used to compute it. | M | UN-02, UN-12 | I |
| MET-09 | **Zero reading:** a reading taken with the laser off or at 0 % set point, where the file has one, shall be stored and reported as the zero offset of that laser's session; whether it is subtracted from the other readings is a mapping setting (default: not subtracted), recorded with the metrics. | S | UN-04 | U |

## 4. Tracking and statistical process control (TRK)

| ID | Requirement | Pri | Needs | V&V |
|---|---|---|---|---|
| TRK-01 | The system shall persist all readings, per-session metrics, metadata, analysis settings, the software version, and provenance in a local database [PSF TRK-01]. | M | UN-02 | I |
| TRK-02 | The system shall key results by **microscope → laser channel → measurement plane → set point**, with the session date from IMP-06 [PSF TRK-02]. | M | UN-02, UN-06 | I |
| TRK-03 | The system shall plot **Levey-Jennings charts** for any tracked metric (default: power at the reference set point; power relative to specification; linearity R² and maximum deviation; stability CV): session values over time with the mean and ±1, ±2, ±3 SD lines [PSF TRK-03]. | M | UN-06 | I, S |
| TRK-04 | Control limits shall come from a **baseline**: by default the first N valid sessions after the start of tracking or the last re-baseline, with N configurable per metric (default 20, minimum 5), or from a user-entered target mean and SD [PSF TRK-04]. | M | UN-06 | U |
| TRK-05 | **"Once available":** until the baseline has N sessions, the chart for that metric shall show the values over time with spec limits only, labelled *Baseline in progress: k of N sessions*, and Westgard rules shall not be evaluated. Optionally (configurable, default on), once k ≥ 5 the chart shall show **provisional** limits from the sessions so far, clearly marked as provisional, with rule violations shown as warnings only. When the baseline is complete, the chart switches to the full LJ chart and the change is recorded in the audit trail. | M | UN-06 | U, I |
| TRK-06 | The system shall evaluate **Westgard rules** (1₂ₛ warning; 1₃ₛ, 2₂ₛ, R₄ₛ, 4₁ₛ, 10ₓ rejection) per metric, with configurable rule sets per metric, using the same definitions and test tables as PSFWidget [PSF TRK-05]. | M | UN-05, UN-06 | U |
| TRK-07 | The user shall be able to record **events** (service visit, laser replacement, fiber or alignment change, power-meter recalibration or replacement, other) per microscope or laser, annotate them on charts, and start a new baseline at an event; earlier segments and their limits stay in the history [PSF TRK-06]. | M | UN-07 | I, S |
| TRK-08 | The user shall be able to exclude a session or a single laser channel within a session from statistics, with a recorded reason, without deleting it, and to reverse an exclusion the same way [PSF TRK-07]. | M | UN-07 | I |
| TRK-09 | The LJ chart shall show spec limits (e.g. minimum power at sample) together with the statistical limits [PSF TRK-08]. | S | UN-06 | S |
| TRK-10 | The system shall report a trend summary per metric: slope over the last N sessions (default 10) as % change per month, and the projected date at which the power reaches the lower spec limit if the trend continues. | S | UN-04, UN-06 | U |
| TRK-11 | The system shall support database backup and export or import (CSV and XLSX of readings and metrics), to move results between machines [PSF TRK-10]. | S | UN-12 | I |
| TRK-12 | The system shall mark a laser as **overdue** on the overview and in the QA status file (REP-08) when it has no valid session within a configurable interval (set per microscope in the instrument profile, default 30 days). | S | UN-05, UN-14 | U, S |

**Default spec limits** (per laser, editable in the profile): power at the
reference set point ≥ the profile's specified minimum; power within ±20 % of
the baseline mean (warning at ±10 %); linearity R² ≥ 0.99 and maximum
deviation ≤ 5 %; stability CV ≤ 2 % and peak-to-peak ≤ 5 %. These are starting
points to confirm with the facility (open question Q6).

## 5. Reporting and export (REP)

| ID | Requirement | Pri | Needs | V&V |
|---|---|---|---|---|
| REP-01 | The system shall generate a **session report** (one measurement session on one microscope): session and power-meter metadata; a summary table with one row per laser (power at reference set point, % of spec, % of baseline, linearity, stability, status); per-laser power-vs-set-point plot with the fitted line; stability time-series plot where present; warnings (e.g. meter wavelength mismatch, laser not measured); and the overall status [PSF REP-01]. | M | UN-05, UN-08 | I, S |
| REP-02 | The system shall generate a **trend report** for one microscope (or one laser) over a date range: an LJ chart (or the interim chart of TRK-05) for each tracked metric and laser, rule violations, events, exclusions, trend summary (TRK-10), and a summary table [PSF REP-02]. | M | UN-06, UN-08 | I, S |
| REP-03 | Reports shall be available as self-contained **HTML** (one file) and **PDF**, using the same block-based report model, layout, and status colours as PSFWidget [PSF REP-03]. | M | UN-08, UN-13 | I |
| REP-04 | Readings and metrics shall be exportable as **CSV** and **XLSX** for any selection (microscope, lasers, date range) [PSF REP-04]. | M | UN-08, UN-09 | I |
| REP-05 | Output shall follow a configurable folder and file-name template relative to the output root, with the same token style as PSFWidget (e.g. `{instrument}/{yyyy}/{date}_{hhmm}_power_session`, the extension added per format), and shall never overwrite an existing file [PSF REP-05]. | M | UN-08, UN-12 | U |
| REP-06 | Each report shall include provenance: software version, mapping and profile versions and hashes, analysis settings, source file names and SHA-256, date of analysis, and operator [PSF REP-06]. | M | UN-12 | I |
| REP-07 | Each report shall carry a clear overall status (PASS / WARNING / FAIL) derived from the spec limits and Westgard rules, per laser and for the microscope, with the reason for any WARNING or FAIL [PSF REP-07]. | M | UN-05 | U, I |
| REP-08 | The system shall write a machine-readable **QA status file** (JSON) per microscope with the latest status per laser, in a schema shared with PSFWidget's status file, for a future facility QA overview. | S | UN-13, UN-14 | I |
| REP-09 | Report branding (logo, facility name, footer) shall be configurable [PSF REP-08]. | C | UN-08 | S |
| REP-10 | The system shall print a **method sheet** for data-collection days from the method file: equipment, meter settings, microscope-software experiment, procedure, per-laser set points, a record table to fill in by hand, deviations and sign-off boxes, and a footer with the method revision and SHA-256; a draft method shall be marked DRAFT. | M | UN-15 | U, I |

## 6. User interfaces (UI)

| ID | Requirement | Pri | Needs | V&V |
|---|---|---|---|---|
| UI-01 | The system shall provide a **local web interface** (Streamlit, as in the Reservation Reporting Database) that opens in the default browser, listens only on `127.0.0.1`, and has at least these pages: **Data** (choose or drop a folder or files, ingest, ingest summary), **Sessions** (browse sessions, view metrics, override metadata, exclude, generate the session report), **Trends** (choose microscope, laser, metric, and date range; interactive LJ chart with events and violations; generate the trend report), **Lookup** (latest power per laser and set point, UN-09), **Instruments** (view and edit profiles and spec limits), **Events & audit** (record events, re-baseline, review exclusions and the audit trail). | M | UN-05, UN-06, UN-09, UN-10 | S, V |
| UI-02 | The system shall provide a **command-line interface** for every headless operation: `ingest`, `report session`, `report trend`, `export`, `event add`, `exclude`, `backup`, `selftest`, `gui`, and `run` (a scheduled run per the automation config) [PSF AUT-01]. | M | UN-10, UN-14 | S |
| UI-03 | Long operations (ingesting a large folder, rendering a trend report) shall show progress and shall not leave the interface unresponsive [PSF UI-04]. | M | UN-10 | S |
| UI-04 | The core shall be importable as a documented **Python API**; the web interface and CLI shall be thin layers over it [PSF UI-05]. | M | UN-11 | R |
| UI-05 | Charts in the web interface shall be interactive (hover shows session date, value, status, and file name; zoom on the date axis) and downloadable as PNG and their data as CSV. | S | UN-06 | S |
| UI-06 | Every action that writes a record (ingest, override, exclusion, event, approval) shall ask for the operator's name once per browser session and attach it to the record (QA-01). | M | UN-12 | S |
| UI-07 | The Python API shall provide a lookup of the measured power for a microscope, laser, and set point at a given date (the latest valid session on or before that date, with its date and status), so that PSFWidget can show the laser power at the time of a bead acquisition next to its intensity trends. | C | UN-09, UN-13 | U, I |

## 7. Automation (AUT)

| ID | Requirement | Pri | Needs | V&V |
|---|---|---|---|---|
| AUT-01 | The system shall support **watch-folder ingestion**: process new CSV files in configured folders, assign them to a microscope by folder or file-name pattern or by file content, and skip files already processed (by hash) [PSF AUT-02]. | M | UN-14 | S |
| AUT-02 | The system shall support scheduled ingestion and trend-report generation through OS schedulers (cron, Windows Task Scheduler) calling `powerwidget run`, with job state kept so overlapping runs do not process a file twice [PSF AUT-03]. | M | UN-14 | S |
| AUT-03 | Every run shall be logged (start, end, files processed, errors) with a run summary file; a failing file shall not stop the run [PSF AUT-04]. | M | UN-14, UN-03 | S |
| AUT-04 | All settings (paths, mappings, schedules, thresholds) shall come from version-controllable YAML files validated on load with clear error messages [PSF AUT-05]. | M | UN-11 | U |
| AUT-05 | When a run produces a FAIL or Westgard rejection, the system shall write an alert/status file to the output folder [PSF AUT-06]. | S | UN-14 | S |
| AUT-06 | The system shall support a scheduled **database backup** to a configured folder, verified by checksum, with a retention setting [PSF AUT-07]. | M | UN-12 | S |

## 8. Non-functional requirements (NFR)

| ID | Requirement | Pri | Needs | V&V |
|---|---|---|---|---|
| NFR-01 | **Accuracy:** ingested values shall equal the source values after unit conversion with no loss of precision (relative difference ≤ 1e-12), and computed metrics shall agree with an independent reference calculation to ≤ 1e-9 relative. | M | UN-04, UN-12 | U, V |
| NFR-02 | **Reproducibility:** re-ingesting the same files into an empty database with the same version and configuration shall give identical metrics and statuses [PSF NFR-03]. | M | UN-12 | I |
| NFR-03 | **Performance:** ingesting a folder of 500 typical files (≤ 10 000 readings each) shall take ≤ 60 s, and a trend report for one microscope with 8 lasers over 3 years shall render in ≤ 30 s on a 4-core, 16 GB workstation. | S | UN-10 | S |
| NFR-04 | **Platforms:** Windows 10/11 (primary), macOS (latest two versions), and Linux; ready-to-run downloads for Windows and Linux built by CI, as for the Reservation Reporting Database [PSF NFR-05]. | M | UN-10 | S |
| NFR-05 | **Robustness:** a malformed, truncated, or unrecognised file produces a clear message and never crashes a batch or the web interface [PSF NFR-06]. | M | UN-03 | U, S |
| NFR-06 | **Data integrity:** the database is never silently modified. Readings, metrics, overrides, exclusions, events, and approvals are append-only (enforced by database triggers) and audited [PSF NFR-07]. | M | UN-12 | I |
| NFR-07 | **Usability:** a new operator can ingest a folder and produce a session report in ≤ 10 minutes using the quick-start guide [PSF NFR-08]. | S | UN-10 | V |
| NFR-08 | **Maintainability:** ≥ 85 % line coverage on the core package; typed public API; ruff and mypy clean [PSF NFR-09]. | S | UN-11 | R |
| NFR-09 | **Licensing:** all dependencies compatible with distribution under the MIT license; GPL dependencies flagged before adoption [PSF NFR-10]. | M | UN-10 | R |
| NFR-10 | **Deployment:** the database stays on a local disk (not a network share); only reports, exports, status files, and backups are written to network folders [PSF NFR-11]. | M | UN-12 | R, S |
| NFR-11 | **Security:** the web interface binds only to `127.0.0.1`, needs no internet access at run time, and sends no data off the machine. | M | UN-10, UN-12 | S |

## 9. Quality assurance for GLP conformance (QA)

As for PSFWidget, records and validation shall conform to the OECD Principles
of Good Laboratory Practice and OECD GLP Advisory Document No. 17, and
records shall be ALCOA+.

| ID | Requirement | Pri | Needs | V&V |
|---|---|---|---|---|
| QA-01 | **Attributable records:** every session, override, event, exclusion, report, and approval shall carry the identity of the person (or, for scheduled runs, the service account and host) and a UTC time stamp [PSF QA-01]. | M | UN-12 | I |
| QA-02 | **Review and approval:** a session or trend report can be approved or rejected by a named person with the meaning of the signature and an optional comment; approvals are append-only; an approved report is never regenerated in place, and a re-issued report gets a new version that refers to the one it replaces [PSF QA-02]. | M | UN-12 | I, S |
| QA-03 | **Configuration control:** every result records the software version and the SHA-256 of the mapping, instrument profile, and settings used [PSF QA-03]. | M | UN-12 | I |
| QA-04 | **Raw data linkage and retention:** each session keeps the source file name, path, and SHA-256; optionally (default on) a copy of the original file is archived next to the database, verified by hash [PSF QA-04]. | M | UN-12 | I |
| QA-05 | **IQ/OQ:** `powerwidget selftest` shall ingest a built-in set of synthetic CSV files with known answers, check every metric and rule, record the environment, and write an IQ/OQ record for sign-off [PSF QA-05]. | M | UN-12 | S |
| QA-06 | **Audit trail review:** the audit trail shall be exportable for a date range as CSV and as a report [PSF QA-06]. | S | UN-12 | I |
| QA-07 | **Validation records:** needs, requirements, traceability matrix, V&V plan, test records, and validation summary shall be kept under version control and released with each version [PSF QA-07]. | M | UN-12 | R |
