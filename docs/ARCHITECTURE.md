# PowerWidget: Architecture

**Status:** Draft v0.1, for review
**Date:** 2026-12-08

---

## 1. Technology baseline (proposed)

| Concern | Proposed choice | Rationale |
|---|---|---|
| Language | **Rust** (stable, edition 2021, MSRV pinned in `rust-toolchain.toml`) | Requested web/Rust style, as in the reservation reporting tool; one static executable per OS, no runtime to install (NFR-04) |
| HTTP server | `axum` on `tokio` (MIT) | Mainstream, small, async; serves the UI, the JSON API, and static assets embedded in the binary |
| Front end | **To match the reservation reporting tool** (Q4). Default if that tool gives no constraint: server-rendered HTML (`askama` templates, MIT/Apache) + `htmx` (BSD-2) for interaction, `uPlot` (MIT) for interactive LJ charts | No Node build step needed; assets embedded with `rust-embed`; works offline on the facility network |
| Database | SQLite through `rusqlite` (MIT) with bundled SQLite | Single local file, same engine and append-only-trigger design as PSFWidget; no server |
| CSV | `csv` crate (MIT/Unlicense), `encoding_rs` (MIT/Apache) | Handles delimiters, quoting, encodings |
| Config | `serde` + `toml` with `deny_unknown_fields` | Same TOML style as PSFWidget configs and profiles |
| Statistics | Own small module (mean, SD, least squares, Westgard) | Few formulas; verified against numpy (NFR-01) and PSFWidget vectors (INT-04) |
| Charts in reports | `plotters` (MIT) to SVG, embedded in HTML and PDF | Static, deterministic figures |
| PDF | `typst` as a library (Apache-2.0) from the same report model, or HTML → PDF via headless Chromium as fallback | Typst gives deterministic PDFs without a browser; decided in a spike (T0.4) |
| XLSX | `rust_xlsxwriter` (MIT/Apache) | |
| Time | `jiff` or `chrono` + `chrono-tz` | Time-zone conversion of local CSV times |
| Hashing | `sha2` | SHA-256 for files, profiles, reports |
| Scheduling | Own loop + `cron` crate for expressions; job state file shared with CLI runs | Mirrors PSFWidget's design (no dependency on a service manager) |
| Auth | **To match the reservation reporting tool** (Q4); default: facility LDAP/AD bind or reverse-proxy-provided identity header, with local accounts as fallback | |
| Packaging/CI | GitHub Actions matrix (Windows, Linux, macOS); `cargo fmt`, `clippy -D warnings`, `cargo test`, `cargo deny`, `cargo audit`, `cargo llvm-cov` | |

## 2. Components

```
powerwidget/                    (Cargo workspace)
├── crates/
│   ├── powerwidget-core/       # no I/O framework dependencies; fully unit-tested
│   │   ├── model.rs            # Session, Reading, LaserLine, Metric types
│   │   ├── config/             # instrument config, CSV profiles, automation config (TOML)
│   │   ├── ingest/             # CSV reading via profiles → model; validation; adapters/
│   │   ├── metrics/            # MET-01…MET-08, versioned definitions
│   │   ├── spc/                # baselines, Westgard engine, drift, status logic
│   │   ├── store/              # SQLite schema, migrations, append-only triggers, audit
│   │   ├── report/             # block-based report model → HTML / PDF / CSV / XLSX
│   │   ├── glp/                # approvals, signatures, verify, selftest, audit export
│   │   └── automation/         # folder scan, ledger, schedules, run summaries, STATUS/ALERT, backup
│   ├── powerwidget-web/        # axum routes, templates, JSON API, auth, static assets
│   └── powerwidget-cli/        # `powerwidget` binary: subcommands incl. `serve`
├── tests/data/                 # synthetic CSV fixtures + golden expectations
├── tests/vectors/westgard.json # shared with PSFWidget (INT-04)
├── tools/reference_metrics.py  # independent numpy reference (NFR-01)
└── docs/
```

**Design principles (shared with PSFWidget):**

- **Headless core.** All logic is in `powerwidget-core`; web and CLI are thin.
- **One pipeline:** `scan → read (profile) → validate → resolve metadata →
  persist readings → compute metrics → evaluate spec + Westgard → report →
  status files`.
- **Configuration as data.** Profile and config hashes and the metric
  version are stored with every result (QA-03).
- **Append-only history.** Corrections are new rows, never updates.

## 3. Database schema (version 1, draft)

| Table | Content |
|---|---|
| `schema_version` | Version and migration history (the only mutable table) |
| `instruments` | ID, name, config hash at first sight |
| `laser_lines` | instrument, wavelength, label, plane, objective, spec, reference set point, installed date (new row when the config changes) |
| `source_files` | path, name, SHA-256, size, mtime, ingest run, outcome (ingested / duplicate / refused + reason) |
| `sessions` | instrument, started_at (UTC), source file, sensor model/serial, plane, operator, profile hash, config hash, software and metric versions, host, account |
| `readings` | session, laser line, set point (+unit), power_mw, original value and unit, time, laser state, repeat index, extra JSON |
| `metrics` | session, laser line, metric key, value, n, SD, metric version |
| `evaluations` | session, laser line, metric, spec result, Westgard flags, baseline ID, status |
| `baselines` | laser line, metric, start event/session, N, mean, SD, kind (computed / target) |
| `events` | instrument or line, kind, time, person, note, re-baseline flag |
| `exclusions` | session (+ line), action (exclude / include), reason, person, time |
| `overrides` | session, field, value, person, time (IMP-08) |
| `reports` | path, kind, SHA-256, version, supersedes, generated by, time |
| `approvals` | report, decision, meaning, comment, person, time |
| `audit_log` | every write: table, row, action, person/account, host, UTC time |
| `runs` | automation run summaries |

Every table except `schema_version` has `BEFORE UPDATE` and `BEFORE DELETE`
triggers that abort (NFR-06). Derived values (`metrics`, `evaluations`,
`baselines`) are recomputed into new rows when a re-baseline or exclusion
changes them, tagged with the cause.

## 4. Web interface

| Page | Content | Req |
|---|---|---|
| Dashboard `/` | Grid: instrument × laser line, latest status chip (text + colour), last measured, days since, ratio to spec, 12-session sparkline; filters; "overdue" flag when a line has no session within its configured interval | UI-02 |
| Instrument `/instruments/{id}` | Lines, latest sessions, events, ingest problems, actions (event, re-baseline) | UI-02, UI-03 |
| Laser line `/instruments/{id}/lines/{line}` | Interactive LJ chart per metric (hover values, zoom, baseline shading, spec bands, event markers, excluded points hollow); table of sessions; drift estimate | UI-02, TRK-03 |
| Session `/sessions/{id}` | On-screen session report; power vs set point plots; download HTML/PDF/CSV/XLSX; exclude/include; override metadata; approve | UI-02, UI-03 |
| Reports `/reports` | Generate trend reports; list of reports with version, hash, approval state | REP-02, QA-02 |
| Ingest `/ingest` | Run history, refused files with reasons, upload a CSV | UI-02, UI-05 |
| Admin `/admin` | Config and profile view (read-only, with hashes), selftest record, audit export | QA-05, QA-06 |
| API `/api/v1/...` | JSON: instruments, lines, sessions, metrics, status, latest power at date | UI-08, INT-03 |

Look and navigation follow the reservation reporting tool (Q4). Every
change goes through a form that asks for a reason where GLP requires one
and is attributed to the signed-in user.

## 5. Deployment

- One `powerwidget` executable plus a config folder. Typical deployment: a
  facility server or the QA PC runs `powerwidget serve` (web + built-in
  scheduler) as a Windows service or systemd unit; the microscopes' CSV
  folders are reachable as network shares (read-only is enough).
- The database is on local disk (NFR-07); backups go to a network folder
  (AUT-06).
- The web service listens on `127.0.0.1:8085` by default; facility
  exposure via a configured bind address or behind the same reverse proxy
  as the reservation reporting tool (NFR-08).

## 6. Shared pieces with PSFWidget

| Piece | How it is kept in step |
|---|---|
| Westgard rules and baseline policy | Shared JSON test vectors (INT-04) run in both CIs |
| `STATUS.json` / `ALERT.txt` | Same schema; `tool` field added (INT-02) |
| Signature files and `verify` | Same JSON layout; a PSFWidget `verify` can check a PowerWidget signature and vice versa (tested in M4) |
| Instrument IDs | Config may reference PSFWidget profile (INT-01) |
| Report layout | Same section order, status block, provenance block (REP-07) |
