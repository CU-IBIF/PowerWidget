# PowerWidget validation protocols (outlines)

**Status:** Outlines, v0.1. Each becomes a full protocol (PSFWidget's
`PROTOCOL_TEMPLATE.md` layout: purpose, scope, needs and requirements
covered, materials, roles, procedure, data to record, acceptance criteria,
deviations, sign-off) and is **approved before execution** (VV_PLAN §7).

| ID | Title | Needs | Requirements | Data | When |
|---|---|---|---|---|---|
| VAL-01 | Real-file ingestion | UN-01, UN-02, UN-03 | IMP-01 … IMP-07, NFR-05 | HIST, GOLD-CSV | M5 |
| VAL-02 | Agreement with the power meter and a manual calculation | UN-04, UN-10 | MET-01 … MET-06, NFR-01 | ≥ 3 instruments, all lines, 1 session each | M5 |
| VAL-03 | Repeatability and noise floor; proposal of spec limits | UN-07 | MET-05, TRK-04, SPC-01 | 10 repeats in 1 day + 10 daily sessions, 1 instrument | M5 |
| VAL-04 | Sensitivity to known changes | UN-05, UN-07, UN-08 | SPC-02, TRK-05, TRK-09 | PERT (undeclared % change, ND filter, fibre detune, sensor swap) | M6 |
| VAL-05 | Parallel run against current practice | UN-11 | AUT-01 … AUT-06, TRK-05 | ≥ 8 weeks, ≥ 2 microscopes | M6 |
| VAL-06 | Usability and report fitness | UN-06, UN-12, UN-14 | UI-01 … UI-07, REP-01, REP-02, NFR-11, QA-02 | 3–5 users; 1 external reader | M6 |

Records (test records, anomaly log, V&V summary) use the same templates as
PSFWidget (`docs/validation/templates/` there), copied here in M4.
