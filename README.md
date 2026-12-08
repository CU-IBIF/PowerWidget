# PowerWidget

PowerWidget is the laser-power member of the CU-IBIF microscope
quality-assurance (QA) suite, alongside
[PSFWidget](https://github.com/CU-IBIF/PSFWidget) (point spread function)
and [MicrotubuleWidget](https://github.com/CU-IBIF/MicrotubuleWidget).

From a folder of CSV files written by a microscope's laser power
measurement (power readings plus metadata for every installed laser) it
will:

- read and validate the files, using a per-microscope **CSV profile** that
  maps the vendor's columns to a common model;
- store every reading, with its source file and SHA-256, in an append-only
  SQLite database filed by **instrument → laser line → set point**;
- compute per-laser metrics: power at the reference set point, linearity
  (slope, intercept, R²) across set points, short-term stability, and the
  ratio to the laser's specification and to its baseline;
- report each session (HTML and PDF) with a PASS / WARNING / FAIL status;
- track each metric over time on **Levey-Jennings charts** with Westgard
  rules, once enough sessions exist to set control limits;
- run unattended on a schedule, and keep GLP-style records (who, when,
  which host, which settings, approvals, audit trail) in the same way as
  PSFWidget.

There is no image data, so PowerWidget has **no napari GUI**. It is a
single **Rust** service with a **web interface** in the browser, in the style
of the facility's reservation reporting tool, plus a command-line interface
for scheduled runs.

> **Status:** planning (v0.1 of the documents below, 2026-12-08). No code
> yet. The open questions in the development plan, above all sample CSV
> files from each microscope, must be answered before M1.

## Documentation

| Document | For |
|---|---|
| [Stakeholder and user needs](docs/NEEDS.md) | Who uses PowerWidget and what they need (UN-xx) |
| [Requirements](docs/REQUIREMENTS.md) | What the software shall do (IMP, MET, TRK, REP, AUT, UI, NFR, QA, INT) |
| [Architecture](docs/ARCHITECTURE.md) | Rust service, web UI, database schema, input adapters, report pipeline |
| [Input format](docs/INPUT_FORMAT.md) | The common reading model and how a CSV profile maps a vendor file onto it |
| [V&V plan](docs/VV_PLAN.md) | How each requirement is verified and validated |
| [Development plan](docs/DEVELOPMENT_PLAN.md) | Work packages, milestones, risks, open questions |
| [Traceability matrix](docs/traceability.csv) | Requirement → need → verification method → activity |
| [Validation protocols](docs/validation/protocols/README.md) | Outlines of the validation studies (VAL-01 … VAL-06) |
| [Example input](examples/input/README.md) | A synthetic CSV and CSV profile used to illustrate the format |

## Relation to the QA suite

PowerWidget follows the conventions PSFWidget already uses, so that the
three tools can be read together:

- the same instrument identifiers, Levey-Jennings baseline rules (provisional
  limits from 5 sessions, full limits from 20) and Westgard rule set;
- the same report status vocabulary (PASS / WARNING / FAIL / NOT EVALUATED);
- the same `STATUS.json` / `ALERT.txt` output contract for downstream
  notification;
- the same GLP record model (append-only tables, audit log, approvals as
  signature files tied to a report's SHA-256).

Laser power is also an input PSFWidget needs (its intensity metrics are only
comparable at known power, see PSFWidget PLAN §7). PowerWidget will expose
the latest verified power per laser line so PSFWidget can annotate or
normalise its intensity trends (requirement INT-03, a *Could*).
