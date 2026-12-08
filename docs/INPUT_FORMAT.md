# PowerWidget: Input Format and CSV Profiles

**Status:** Draft v0.1 — the vendor layouts are **not yet known** (open
question Q1). This document defines the common model PowerWidget stores and
the profile mechanism that maps any table-shaped CSV onto it. Profiles for
the real microscopes are written in WP1 once sample files arrive.

---

## 1. Common reading model

Every file becomes one **session** with zero or more **readings**.

### 1.1 Session fields

| Field | Type | Required | Notes |
|---|---|---|---|
| `instrument_id` | string | yes | From the folder configuration, file content, or file-name pattern (IMP-01). Same IDs as PSFWidget (INT-01). |
| `started_at` | UTC time | yes | First reading time if no session time is given. |
| `source_file`, `sha256` | string | yes | Set by PowerWidget. |
| `instrument_serial` | string | no | |
| `acquisition_software`, `software_version` | string | no | |
| `sensor_model`, `sensor_serial` | string | no | Sensor changes are flagged (TRK-09). |
| `sensor_wavelength_correction` | bool / nm | no | Whether the meter was set to the laser wavelength. |
| `measurement_plane` | enum | yes (default from config) | `sample`, `fibre_output`, `laser_head`, `other`. |
| `objective` | string | no | Required for `sample` plane if the instrument has more than one objective in its configuration. |
| `operator` | string | no | |
| `extra` | key → value | no | Every unmapped header key is kept verbatim. |

### 1.2 Reading fields

| Field | Type | Required | Notes |
|---|---|---|---|
| `wavelength_nm` | number | yes | Nominal line. Matched to the configured line within ±3 nm. |
| `line_label` | string | no | e.g. `561-DPSS`, `640-diode`. |
| `set_point`, `set_point_unit` | number, enum | yes (default 100 %) | `%`, `mW_command`, `raw`. |
| `power`, `power_unit` | number, enum | yes | `W`, `mW`, `uW`/`µW`, `nW`. Stored as mW plus the original. |
| `time` | UTC time | yes (or session time) | Local times are converted with the configured time zone. |
| `laser_state` | enum | no | `on`, `off` (for the zero reading, MET-06). |
| `repeat_index` | int | no | For stability traces (IMP-10). |
| `extra` | key → value | no | Unmapped columns kept verbatim. |

## 2. CSV profile (TOML)

A CSV profile describes one layout. Proposed schema (draft, will be
finalised against real files in T1.2):

```toml
[profile]
name = "example-vendor-v1"           # referenced from the folder config
description = "Synthetic example layout; replace with the real one"
encoding = "utf-8"                   # utf-8, utf-8-sig, latin-1, utf-16
delimiter = ","                      # or ";" "\t"; "auto" sniffs
decimal = "."                        # "," for European locales
timezone = "America/Denver"          # for local time stamps

[header]                             # optional key-value block above the table
kind = "key_value"                   # "none" | "key_value"
ends_at = "blank_line"               # or a marker line, e.g. "[Data]"
separator = ","                      # key-value separator in the header
map.instrument_serial = "System Serial"
map.software_version = "Software Version"
map.sensor_model = "Sensor"
map.sensor_serial = "Sensor S/N"
map.operator = "User"
map.started_at = { key = "Date", format = "%Y-%m-%d %H:%M:%S" }

[table]
header_row = true
columns.wavelength_nm = "Laser (nm)"
columns.line_label = "Laser Name"
columns.set_point = "Setting (%)"
columns.power = { column = "Power", unit_column = "Unit" }  # or unit = "mW"
columns.time = { column = "Time", format = "%H:%M:%S", date_from = "started_at" }

[defaults]
measurement_plane = "sample"
set_point_unit = "%"

[instrument]                         # how to find instrument_id if not per folder
from = "folder"                      # "folder" | "header:<field>" | "filename:<regex>"
```

Rules:

- Unknown keys in a profile are an error (as in PSFWidget's config loader).
- A profile is identified by its SHA-256 (QA-03); editing a profile changes
  the hash recorded with later sessions.
- Wide layouts (one column per laser line, e.g. `488 nm (mW)`, `561 nm (mW)`)
  are supported with `[table] layout = "wide"` and a column-name pattern
  `wide.pattern = "(?P<wavelength_nm>\\d+) ?nm \\((?P<unit>\\w+)\\)"`.
- If a real layout cannot be expressed (e.g. several tables in one file),
  a small Rust adapter is added under `crates/powerwidget-core/src/ingest/adapters/`
  with its own golden tests; this is the exception, not the rule.

## 3. Instrument configuration (laser inventory)

Specifications and reference set points come from the instrument
configuration, not from the CSV:

```toml
[instrument]
id = "AXR-NSPARC"                     # same as the PSFWidget profile
psfwidget_profile = "../psfwidget/examples/profiles/axr-nsparc.toml"  # optional (INT-01)
csv_profile = "profiles/nikon-axr.toml"

[[laser]]
wavelength_nm = 488
label = "488"
spec_mw = 12.0                        # specified power at the measurement plane
measurement_plane = "sample"
objective = "Plan Apo 20x/0.75"       # the objective the spec refers to
reference_set_point = 100.0           # %
installed = 2023-04-12

[laser.spec]                          # per-line spec limits (SPC-01)
ratio_to_spec = { warn_below = 0.8, fail_below = 0.6 }
linearity_r2 = { fail_below = 0.98 }
stability_cv_pct = { warn_above = 2.0, fail_above = 5.0 }
```

## 4. Validation messages (IMP-05)

Every refusal names the file, the row (1-based, counting the header), the
field, the value, and what was expected, for example:

```
REFUSED 2026-12-01_power.csv row 7, column "Power": "1,23e" is not a number (decimal = ".")
REFUSED 2026-12-01_power.csv: no column for required field wavelength_nm (profile example-vendor-v1 expects "Laser (nm)")
WARNING 2026-12-01_power.csv: configured line 405 nm not in file (MET-07)
```
