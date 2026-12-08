# PowerWidget: Stakeholder and User Needs

**Status:** Draft v0.1, for review
**Date:** 2026-12-08
**Companion documents:** [Requirements](REQUIREMENTS.md) · [V&V plan](VV_PLAN.md) · [Development plan](DEVELOPMENT_PLAN.md)

User needs (UN-xx) are written in the users' terms and are what
*validation* checks. Each requirement in [REQUIREMENTS.md](REQUIREMENTS.md)
traces to at least one need ([traceability.csv](traceability.csv)).

---

## 1. Problem statement

Laser output at the sample drifts as lasers age, fibres and AOTFs
misalign, and optics get dirty. The facility already measures laser power
on its microscopes: the microscope (or its power-meter routine) writes a
folder of CSV files holding the measured power and metadata for every
installed laser. Today those files are not collected in one place, not
compared over time, and not reported. A slow decline is noticed only when
users complain about dim samples, and an intensity trend in PSFWidget
cannot be told apart from a laser change.

PowerWidget closes that gap for laser power in the same way PSFWidget does
for the PSF: one database, one report per measurement session, and
Levey-Jennings tracking with rules that flag a change early.

## 2. Stakeholders

| Role | Interest |
|---|---|
| **Core facility manager** | Routine QA of every laser; early warning of decline; records for audits, user meetings, and service negotiations |
| **Facility staff / QA operator** | Run or collect the measurement, check the result, approve the report |
| **Microscope user / researcher** | Know that the laser power on the day of their experiment was normal; cite the QA record in methods |
| **Service engineer (vendor)** | Before/after comparison around a service visit or laser replacement; evidence of under-specification for warranty claims |
| **IT / administrator** | A service that installs simply, runs unattended, and keeps its data safe |
| **QA suite maintainers** | Consistency with PSFWidget and MicrotubuleWidget (identifiers, status, records) |

## 3. User needs

| ID | Need | Stakeholder |
|---|---|---|
| UN-01 | I want to point the tool at the folder of CSV files a microscope writes and have every laser's power recorded, without retyping anything. | Staff, manager |
| UN-02 | I want files from different microscopes (different vendors and column layouts) handled, and a file the tool cannot understand to be reported clearly, not silently skipped. | Staff, administrator |
| UN-03 | I want the same file never to be counted twice, even if it is copied or the folder is scanned again. | Manager |
| UN-04 | I want to see, for each laser line, whether today's power is normal: against the laser's specification and against its own history. | Manager, staff |
| UN-05 | I want a clear one-word status per laser and per session (pass, warning, fail) that I can act on. | Manager, staff, user |
| UN-06 | I want a report of each measurement session that I can file, print, or send, and that is understandable without the tool. | Manager, engineer |
| UN-07 | I want each laser's power plotted over time on a Levey-Jennings chart, with warnings when it drifts or jumps, once there is enough history. | Manager |
| UN-08 | I want to mark events (laser replaced, fibre re-aligned, service visit) on the charts and start a new baseline after them, without losing the old data. | Manager, engineer |
| UN-09 | I want to exclude a bad measurement (wrong sensor, sensor not zeroed) from the statistics with a reason, without deleting it. | Manager |
| UN-10 | I want to see whether the power responds linearly to the set point (AOTF / laser % command), because non-linearity points to alignment or AOTF problems. | Engineer, manager |
| UN-11 | I want collection, analysis, and reporting to run on a schedule without anyone at the microscope, and to be told when something fails. | Manager, administrator |
| UN-12 | I want to browse results from a web browser on my office PC, without installing image-analysis software. | Manager, user, engineer |
| UN-13 | I want records I can defend in an audit: who measured, when, with what sensor, which software version, who approved the report, and proof that nothing was altered. | Manager |
| UN-14 | I want PowerWidget to look and behave like the other QA tools (PSFWidget, MicrotubuleWidget) so staff learn one way of working, and results can be combined in a facility QA overview. | Manager, suite maintainers |
| UN-15 | I want PSFWidget's intensity trends to be read in the light of the laser power measured at the time. | Manager |
| UN-16 | I want to export the data (CSV, Excel) for my own analysis or for the vendor. | Manager, engineer |
| UN-17 | I want the tool to be cheap to run: one program, no database server, works on the facility's Windows PCs and on a Linux server. | Administrator |

## 4. Constraints and assumptions

- **C-01** The input is CSV only. There is no image data. (Hence no napari
  GUI; see UN-12.)
- **C-02** CSV layouts differ between microscopes and software versions.
  The exact layouts are **not yet known**: sample files from each
  microscope are an open question ([DEVELOPMENT_PLAN.md §8](DEVELOPMENT_PLAN.md#8-open-questions)).
- **C-03** The user interface follows the **web + Rust** style of the
  facility's reservation reporting tool. The detailed conventions of that
  tool (front-end framework, authentication, deployment) must be confirmed
  with its maintainers; this plan assumes a Rust HTTP service serving a
  browser front end.
- **C-04** Records follow the OECD GLP principles and OECD GLP Advisory
  Document No. 17, as PSFWidget does (ALCOA+).
- **C-05** Licence: MIT, like PSFWidget, unless the facility decides
  otherwise; all dependencies must be MIT-compatible (no GPL).
- **A-01** The power value in the CSV is already in physical units (mW or
  µW) or can be converted using the file's metadata or the CSV profile.
- **A-02** A "session" is one run of the microscope's power measurement,
  covering some or all installed lasers, usually one CSV file (or one set of
  files written together).

## 5. Text from MicrotubuleWidget

The request referred to text in the MicrotubuleWidget repository. At the
time of writing that repository is **empty** (no commits on any branch), so
nothing from it is included here. When that text is available it should be
reviewed against this list of needs, and any shared QA-suite needs moved to
a common document.
