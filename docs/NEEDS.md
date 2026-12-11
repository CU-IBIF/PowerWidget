# PowerWidget: Stakeholder and User Needs

**Status:** Draft v0.1, for review
**Date:** 2026-12-07
**Downstream documents:** [Requirements](REQUIREMENTS.md) · [V&V Plan](VV_PLAN.md) · [Development Plan](DEVELOPMENT_PLAN.md)

---

## 1. Context

PowerWidget is the illumination-power member of the CU-IBIF microscope QA
suite:

| Tool | What it checks | Input |
|---|---|---|
| [PSFWidget](https://github.com/CU-IBIF/PSFWidget) | Resolution and PSF shape | 3D bead images |
| [MicrotubuleWidget](https://github.com/CU-IBIF/MicrotubuleWidget) | Resolution on a biological standard | Images |
| **PowerWidget** | Laser power at the sample, linearity, and stability for every installed laser | **CSV files only, no images** |

Each microscope's power-measurement routine writes a CSV file (or a folder of
them) with power readings and metadata for all of its installed lasers.
Facility staff today read these files by hand or copy them into spreadsheets.
That makes it hard to see slow decline in a laser, to notice when a laser was
measured at the wrong set point or with the power meter set to the wrong
wavelength, and to show auditors a consistent record.

Because there is no image data, PowerWidget does not need napari. Its
interface follows the [Reservation Reporting
Database](https://github.com/CU-IBIF/ReservationReportingDatabase): a local web
application that opens in the browser, plus a command line, shipped as a
download that needs no Python install.

## 2. Stakeholders

| Role | Interest |
|---|---|
| **Core facility manager** | Routine QC of every laser on every system; early warning of decline; records for audits, user meetings, and service contracts |
| **Facility staff (operator)** | Takes the measurements; wants to drop in the files and get a report with little effort; wants to know right away if a measurement looks wrong |
| **Microscope user or researcher** | Wants to know the power at the sample for a given laser and set point to plan experiments and report methods (e.g. light dose, phototoxicity) |
| **Service engineer / vendor** | Before and after comparison around service visits, laser replacement, or fiber realignment |
| **QA reviewer** | Reviews and approves reports; needs attributable, unaltered records (GLP / ALCOA+, as for PSFWidget) |
| **Administrator / IT** | Installs and updates the tool; unattended runs; predictable output and backups |

## 3. Needs

Need IDs (UN-xx) are stable. Every need is traced to at least one
requirement in [REQUIREMENTS.md](REQUIREMENTS.md) and to validation in
[VV_PLAN.md](VV_PLAN.md).

| ID | Need | Stakeholders |
|---|---|---|
| UN-01 | Load a whole folder of power CSV files from a microscope in one step, without editing them first. | Operator, manager |
| UN-02 | Have every reading and its metadata (microscope, laser, wavelength, set point, power meter, objective or measurement plane, date, operator) stored in one database that keeps the full history. | Manager, QA reviewer |
| UN-03 | Not load the same measurement twice, and be told clearly when a file cannot be read or is missing information. | Operator, administrator |
| UN-04 | Get, for each laser, the numbers that matter: power at the sample at the reference set point, how it compares with the specification and with its own history, how linear the output is across set points, and how stable it is during the measurement. | Manager, user, engineer |
| UN-05 | See a clear PASS / WARNING / FAIL for each laser and for the microscope as a whole. | Manager, operator |
| UN-06 | See trends over time for each laser on a Levey-Jennings (LJ) chart with control limits and rule violations once enough history exists, and a simple trend chart until then. | Manager, engineer |
| UN-07 | Record events (service, laser replacement, realignment, power-meter recalibration), restart the baseline after them, and exclude a bad measurement with a reason, without deleting anything. | Manager, engineer, QA reviewer |
| UN-08 | Produce distributable reports (one measurement session, and a trend report over a date range) in the same style and with the same status logic as PSFWidget reports. | Manager, QA reviewer |
| UN-09 | Look up "what power does laser X give at the sample at set point Y on microscope Z" for experiment planning. | User |
| UN-10 | Use the tool from a browser on the facility PC without installing Python, and from a command line for scheduled or scripted runs. | Operator, administrator |
| UN-11 | Adapt the tool to a different microscope's CSV layout, or a new software version, by editing a configuration file rather than the code. | Administrator, manager |
| UN-12 | Trust the records: attributable, time-stamped, unaltered, backed up, and validated (GLP / ALCOA+, as for PSFWidget). | QA reviewer, manager |
| UN-13 | Combine power results with the other QA tools (PSFWidget, MicrotubuleWidget) in one facility QA overview later, so shared conventions (instrument names, status files, exports) matter. | Manager |
| UN-14 | Process new files dropped into a folder on a schedule, and be alerted when a result fails. | Administrator, manager |
| UN-15 | Follow the exact measurement method on the day (a printed sheet with settings and steps), and know afterwards which method and revision each result was measured with. | Operator, QA reviewer |

## 4. Assumptions to confirm

These shape the requirements. Each is also listed as an open question in the
[Development Plan](DEVELOPMENT_PLAN.md#8-open-questions).

1. ~~One CSV file holds readings for all lasers.~~ **Answered (2026-12-07):**
   on the LSM 980 the Thorlabs PM400 writes **one file per laser** (a ~10 s
   time series at one wavelength). The loader groups files into sessions by
   microscope and a time gap (default 60 min).
2. Power is measured with a calibrated power meter at a defined plane
   (normally the sample plane under a named objective) at one or more laser
   set points (% of maximum or AOTF value), optionally as a time series at a
   fixed set point.
3. Measurements are made weekly to monthly, so a 20-session baseline can take
   months. LJ charts therefore need to appear "once available", with an
   interim view until then.
4. The first microscope's CSV format will be supplied as sample files before
   the loader is built (see [INPUT_FORMAT.md](INPUT_FORMAT.md)).
