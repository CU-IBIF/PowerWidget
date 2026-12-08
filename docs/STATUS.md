# Status

Updated 2026-12-08 · version 0.0.1.dev0 · milestone **M0 (foundation)**

## Implemented

| Area | What works | Requirements with tests |
|---|---|---|
| Reading files | Thorlabs PM400 / S170C OPM export (cp1252, positional header, one laser per file); strict validation with plain-language refusals; unmapped values kept | IMP-01 … IMP-10 |
| Mappings | YAML mappings with signatures, detection, built-in `thorlabs_pm400_opm` | IMP-08, QA-03 |
| Instrument profile | `lsm980`: six lasers with aliases, sensor PM400 / S170C serial 1925510 | MDA-01, MDA-02, MDA-06 |
| Measurement method | Versioned method file (revision, status, SHA-256); captures checked against it; printable method sheet with record table | MDA-08, MDA-09, REP-10 |
| Metrics | Mean, SD, CV, peak-to-peak, drift, digitisation step; warm-up and noise-floor exclusion; linearity when set points vary; "not measured" lasers | MET-01, MET-03, MET-04, MET-06, MET-07, MET-09 |
| Sessions | Files grouped into sessions by time gap; sensor serial checked against the profile | MDA-03, QA-04 |
| Command line | `inspect`, `summarize` (CSV / JSON export with provenance), `method sheet`, `check-config` | UI-02, AUT-04 |
| Engineering | CI on Windows, macOS, Linux × Python 3.12 / 3.13; ruff, mypy strict, coverage ≥ 85 %, traceability check | NFR-01, NFR-02, NFR-05 |

## Results on the 2026-12-07 LSM 980 files

| Laser | Mean mW | CV % | Step mW |
|---|---|---|---|
| 405 | 3.2722 | 0.024 | 0.0018 |
| 445 | 0.43817 | 0.080 | 0.0016 |
| 488 | 0.82139 | 0.076 | 0.0014 |
| 514 | 0.94269 | 0.069 | 0.0014 |
| 561 | not measured | | |
| 639 | 1.3328 | 0.037 | 0.0011 |

The CV of each ~10 s capture is close to the meter's digitisation step, so
short-term stability is at the limit of what these captures can show.

## Not yet

Database and audit trail (M1), reports and status file (M2), LJ charts and
Westgard rules (M3), web interface (M4), packaging and automation (M5).

## Waiting on

- ZEN blue experiment export → set points in `config/methods/lsm980-open-aperture.yaml` (Q16)
- Time zone of the LSM 980 PC (Q13)
- Meaning of OPM header fields `100 ms` and `None` (Q14)
- 561 nm laser on the LSM 980 (Q15)
- Calibration date of the S170C (MDA-04)
- Approval of the method (status is `draft`) and of the planning documents
- Shared-code decision with PSFWidget (Q8)
