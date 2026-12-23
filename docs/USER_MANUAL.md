# PowerWidget user manual

PowerWidget checks the laser power of the facility's microscopes. An
operator measures each laser with the power meter; the meter software saves
one file per laser; PowerWidget reads the files, groups them into sessions,
computes the power and stability of each laser, compares them with the spec
limits and with the laser's own history (Levey-Jennings charts and Westgard
rules), and issues reports. Installation is described in
[INSTALL.md](INSTALL.md).

## Quick start (10 minutes)

1. **Open PowerWidget**: double-click `powerwidget.exe`, or run
   `powerwidget gui`. The web interface opens in your browser.
2. **Enter your name** in the sidebar. Every change you make carries it
   (UI-06). Without a name you can look, but not change anything.
3. **Choose the instrument** in the sidebar (e.g. *Zeiss LSM 980*).
4. **Data page:** type the folder that holds the new power-meter files (or
   drop the files on the page) and press **Ingest**. PowerWidget shows how
   many files it loaded, which were already in the database, and which it
   refused, with the reason.
5. **Sessions page:** pick the session. Check the status of each laser and
   the reasons, then press **Issue session report**. The report (PDF and
   HTML) is written to the output folder and can be downloaded on the page.

## Measuring

Follow the printed method sheet of the instrument
(`powerwidget method sheet lsm980-open-aperture -o sheet.html`): it lists
the lasers, set points, sensor position, and capture settings, with a table
for notes. Measure every laser of the method in one sitting: files whose
start times are less than `session_gap_minutes` (60 by default) apart form
one session.

## Status

Each laser in a session gets one status, and the session gets the worst of
them. The status is never shown by colour alone.

| Status | Meaning |
|---|---|
| PASS | All spec and control checks passed |
| WARNING | A Westgard warning rule (e.g. 1_2s), a laser in the method that was not measured, or a laser overdue for measurement |
| FAIL | Below the spec minimum, or a Westgard rejection rule (e.g. 1_3s, 2_2s, R_4s, 4_1s, 10_x) |
| NOT EVALUATED | Nothing to judge yet: no spec limit and no established baseline, or the laser was excluded |

## Baselines and Levey-Jennings charts

Control limits come from the laser's own history. For each laser, set point,
and metric:

* **Baseline in progress** (fewer than 5 sessions): values are plotted, no
  limits.
* **Provisional limits** (5 to N−1 sessions, if `provisional: true`):
  limits are drawn and labelled provisional; rules are not applied.
* **Established** (N sessions, `baseline_sessions`, 20 by default): mean and
  SD of the first N valid sessions; Westgard rules apply from the next
  session on.
* **Target**: a mean and SD entered in the instrument profile replace the
  baseline.

After a laser replacement, service, or realignment that changes the
expected power, record an **event** with *Start a new baseline* (Events &
audit page). Sessions after it build a new baseline; earlier sessions keep
theirs.

## The pages

| Page | What it is for |
|---|---|
| **Data** | Load files: choose the measurement method, give a folder or drop files, press Ingest. Progress is shown while it runs. |
| **Sessions** | All sessions with their status; per session: laser status and reasons, metrics, metadata (add or correct a value, e.g. operator or objective), exclude or include a laser or the whole session (with a reason), source files with SHA-256, and the session report. |
| **Trends** | Interactive Levey-Jennings chart for a laser, metric, and set point: hover for the session date, value, status, and file names; drag to zoom the date axis. Events, limits, and the spec minimum are drawn. Rule violations are listed; the trend over the last sessions and the projected crossing of the spec limit are shown. Download the chart (PNG) and its data (CSV), or issue the trend report. |
| **Lookup** | The latest valid power per laser and set point, and the power of a laser on or before a date. |
| **Instruments** | The profile in use (version and SHA-256). Spec minimum and nominal power per laser, time zone, and power-meter calibration date can be edited; saving writes a **new profile version** with a reason, keeps the old file in `instruments/history/`, and records a *profile change* event. Run `powerwidget recompute --reason "…"` to apply new limits to earlier sessions. |
| **Events & audit** | Record events; review current exclusions; list issued reports and **sign** them (approved or rejected, with the meaning of the signature); view and export the audit trail, or issue it as a report. |

## Corrections never erase

Nothing in the database is changed or deleted (NFR-06). A corrected
metadata value, an exclusion, an inclusion, or a recomputation is a new
record with who, when, and why; the earlier record stays and is shown in the
audit trail. A re-issued report gets a new issue number and says which
issue it replaces; an approved report file is never overwritten (QA-02).

## Command line

Every operation is also a command (`powerwidget <command> --help` for the
options). Commands that write ask for no name: they use `--operator`, the
`POWERWIDGET_OPERATOR` environment variable, or the login name.

| Command | Does |
|---|---|
| `ingest FOLDER… --instrument ID` | Load files (IMP-09) |
| `sessions`, `show SESSION` | List sessions; show one with metrics, metadata, warnings |
| `metadata SESSION FIELD VALUE` | Enter or correct a metadata value |
| `exclude` / `include SESSION [--laser ID] --reason TEXT` | Exclude from statistics, or include again |
| `event add --instrument ID --kind KIND --date YYYY-MM-DD --description TEXT [--laser ID] [--rebaseline]`, `event list` | Events |
| `recompute --reason TEXT` | Compute every session again with the current configuration |
| `report session SESSION`, `report trend --instrument ID [--laser ID] [--from] [--to]` | Issue reports (HTML and PDF) |
| `reports`, `approve REPORT --decision approved --meaning TEXT` | List reports; sign one |
| `export --instrument ID [--format csv|xlsx]` | Readings and metrics as tables (REP-04) |
| `lookup --instrument ID [--laser ID] [--at DATE]` | Power of a laser (latest, or at a date) |
| `status` | Write `<instrument>_STATUS.json` and, on a FAIL, `<instrument>_ALERT.txt` |
| `audit [--from] [--to] [-o file.csv] [--report]` | Audit trail |
| `bundle export FOLDER` / `bundle import FOLDER` | Move results to another PowerWidget installation |
| `run [--job …] [--force]` | Unattended jobs (below) |
| `backup`, `backup verify FILE`, `backup restore-check FILE` | Verified backups |
| `selftest` | Installation and operational qualification record |
| `gui` | The web interface |
| `inspect FILE`, `summarize FOLDER…`, `method sheet METHOD`, `check-config` | Look at files and configuration without the database |

## Unattended runs

`config/automation.yaml` lists **watch folders** and **schedules**. The
operating system calls `powerwidget run` every few minutes
([INSTALL.md](INSTALL.md#scheduled-runs)); each job runs only when due:

* **ingest** (e.g. `every 15 minutes`): new files in the watch folders are
  loaded (a file must be unchanged for `settle_seconds` first), a session
  report is issued for each new or changed session, and the status files are
  rewritten. A file is assigned to an instrument by the watch folder's
  `instrument`, by an `assign` file-name pattern, or by the sensor serial
  number in the file.
* **trend_report** (e.g. `weekly monday 07:30`): a trend report per
  instrument over the last `trend_days`.
* **backup** (e.g. `daily 02:00`): a verified copy of the database in
  `backup_dir`, keeping the newest `keep`.

A bad file or a missing folder is logged and reported; it never stops the
run. Each run writes a summary to `output/_powerwidget/runs/` and a line to
`output/_powerwidget/powerwidget.log`. `output/status/<instrument>_ALERT.txt`
exists exactly when a latest session FAILs or the latest run of a job had errors, so a
monitoring script or the QA suite can watch for it.

## Backups

`powerwidget backup` writes `<database>_<time>Z.sqlite` and a `.sha256` file
to the backup folder after checking the copy's integrity, and removes the
oldest backups beyond `keep`. `powerwidget backup restore-check FILE`
restores a backup to a temporary folder, rebuilds every session from it, and
checks that everything in it is also in the live database; run it when the
facility's procedures ask for a restore test. To restore, stop PowerWidget,
verify the backup (`backup verify`), and copy it over the database file.

## Self-test (IQ/OQ)

`powerwidget selftest` runs on synthetic files with known answers: file
reading, power statistics against an independent calculation, ingest and the
append-only database, baselines, Westgard rules and spec limits,
reproducibility, the session report, and a backup with restore. It records
the computer, Python, and package versions, and writes the record as PDF,
HTML, and JSON with a sign-off table. Run it after installing or upgrading,
and when the facility's procedures ask.

## For other tools: the Python API

The web interface and the command line are thin layers over the
`powerwidget.api` module (UI-04). For example, PSFWidget can show the laser
power at the time of a bead acquisition (UI-07):

```python
from datetime import datetime
from pathlib import Path
from powerwidget.api import lookup, open_workspace

cfg, db = open_workspace(Path("C:/PowerWidget/config"), operator="psfwidget")
with db:
    hit = lookup(db, cfg, "lsm980", "488", at=datetime(2027, 3, 1, 14, 0))
    if hit:
        print(hit.power_mw, hit.measured_at, hit.status)
```

Other entry points: `latest_table`, `status_document` / `write_status`,
`issue_session_report`, `issue_trend_report`, `issue_audit_report`,
`export_base` (in `powerwidget.api`), `powerwidget.ingest.ingest`,
`powerwidget.exports.export_tables` / `export_bundle` / `import_bundle`, and
`powerwidget.tracking.control.build_series` for chart data.

## Adding a new file layout

Files from another power meter or software are read through a **mapping**:
a YAML file in `config/mappings/` that says where the header fields and the
reading columns are. [INPUT_FORMAT.md](INPUT_FORMAT.md) describes the
canonical fields and the mapping format;
`src/powerwidget/mappings/builtin/thorlabs_pm400_opm.yaml` is a worked
example. Check a new mapping with `powerwidget inspect FILE --mapping ID`
before ingesting.
