# PowerWidget: Input Format and Mappings

**Status:** Draft v0.1. **The first microscope's CSV format is not yet known**
(open question Q2 in the [Development Plan](DEVELOPMENT_PLAN.md#8-open-questions)).
This page describes the canonical fields PowerWidget needs and how a mapping
file connects a vendor layout to them. The example layout below is
illustrative only and will be replaced by the real one once sample files
arrive.

---

## 1. Canonical fields

Every source layout is mapped to these fields. **Required** fields must be
found in the file or supplied by the instrument profile, or the file is
rejected (IMP-08).

### Session level

| Field | Required | Notes |
|---|---|---|
| `microscope` | yes | Mapped to a profile through aliases (MDA-02); may come from the folder name or the profile if the file has none |
| `measured_at` | yes | Session date and time; per-reading times are used when present |
| `operator` | no | Asked for in the UI if missing |
| `meter_model`, `meter_serial` | no | Power meter console |
| `sensor_model`, `sensor_serial` | no | Sensor head |
| `meter_calibration_date` | no | For the calibration check (MDA-04) |
| `measurement_plane` | no | E.g. `sample:60x/1.40 oil`, `fiber_output`; defaults from the profile |
| `software`, `software_version` | no | Used to pick or check the mapping |

### Reading level

| Field | Required | Notes |
|---|---|---|
| `laser` | yes | Wavelength (nm) or laser name; mapped through aliases |
| `set_point` | yes | Percentage of maximum (or AOTF value, converted per profile) |
| `power` | yes | Numeric value |
| `unit` | yes | W, mW, µW / uW, nW; may be fixed per mapping |
| `timestamp` | no | Needed for stability metrics (MET-04) |
| `meter_wavelength` | no | Wavelength the meter was set to (MDA-04) |
| `status` | no | Meter flags such as over-range |
| `repeat` | no | Repeat index when several readings are taken per set point |

## 2. Mapping files

A mapping is a YAML file in `config/mappings/`. Its shape follows the
Reservation Reporting Database mappings. Draft schema:

```yaml
# Mapping: <vendor> <software> <version> power export -> canonical fields.
version: 1                       # bump when the code depends on a change
id: example_vendor_v1
description: Example layout (placeholder until real files arrive)

# How to recognise a file in this layout: all of these header names (or header-block keys) must be present.
signature:
  columns: ["Laser", "Set Point (%)", "Power"]

# Optional "Key: Value" lines above the table.
header_block:
  until_line_matching: "^Laser[,;\\t]"     # the table starts at the first line matching this
  separator: ":"
  fields:
    microscope:             { key: "System" }
    measured_at:            { key: "Date", type: datetime }
    operator:               { key: "Operator" }
    meter_model:            { key: "Power meter" }
    sensor_serial:          { key: "Sensor S/N" }
    meter_calibration_date: { key: "Calibration date", type: date }

datetime_formats: ["%Y-%m-%d %H:%M:%S", "%m/%d/%Y %H:%M"]
timezone: America/Chicago

table:
  fields:
    laser:            { column: "Laser", transform: [trim], key: true }
    set_point:        { column: "Set Point (%)", type: number, key: true }
    power:            { column: "Power", type: number, key: true }
    unit:             { column: "Unit" }                 # or: { fixed: mW }
    timestamp:        { column: "Time", type: datetime }
    meter_wavelength: { column: "Meter λ (nm)", type: number }
# Columns not listed are kept as attributes (IMP-10).

# Optional: which rows are the laser's zero reading (MET-09), and whether to subtract it.
zero_reading:
  set_point: 0
  subtract: false
```

## 3. Illustrative example file

A complete example file and its mapping are in
[`examples/`](../examples/README.md).

```text
System: Example Confocal 1
Date: 2026-12-01 09:14:00
Operator: J. Smith
Power meter: Example PM console
Sensor S/N: 123456
Calibration date: 2026-03-02

Laser,Set Point (%),Power,Unit,Time,Meter λ (nm)
405,1,0.081,mW,09:15:02,405
405,10,0.79,mW,09:15:20,405
405,100,7.62,mW,09:15:41,405
488,1,0.112,mW,09:17:03,488
488,10,1.09,mW,09:17:21,488
488,100,10.8,mW,09:17:40,488
...
```

## 4. Thorlabs PM400 (OPM) export, LSM 980

The first real layout. The facility measures with a Thorlabs **PM400**
console and an **S170C** photodiode sensor (serial 1925510); the Thorlabs
Optical Power Monitor (OPM) software writes **one file per laser**, a ~10 s
time series (99 samples, ~100 ms apart). Sample files of 2026-12-07 are the
golden files in
`tests/data/gold/thorlabs_pm400_lsm980_2026-12-07/` (hashes in its
`MANIFEST.json`), and the built-in mapping is
`src/powerwidget/mappings/builtin/thorlabs_pm400_opm.yaml`.

```text
S170C;1925510;Photodiode;100 ms;405 nm;manual;0 dB;W;None;°F;Dec 07 2026 04:04:03 pm
[ms];[W];[°F*10]
0000000099; 3.27259588e-03;   NAN
0000000197; 3.27165285e-03;   NAN
...
```

- Encoding Windows-1252 (`°` is byte 0xB0), `;` delimiter, `.` decimal.
- Line 1 is a **positional header**: sensor model, sensor serial, sensor
  type, sample interval (inferred, Q14), meter wavelength, range mode,
  attenuation, unit, *unknown* (`None`, kept as `header_line[8]`, Q14),
  temperature unit, start time (no time zone, Q13).
- Line 2 holds the column units; rows hold elapsed ms, power, and sensor
  temperature (`NAN` when the S170C has no thermistor reading).
- No laser name or set point is in the file: the laser comes from the meter
  wavelength (matched to the profile within 5 nm), and the set point from the
  measurement method (MDA-08), which will be filled from the ZEN blue
  experiment export.

### 4.1 Schema additions used by this layout

| Key | Meaning |
|---|---|
| `encodings` | Encodings to try in order, strictly (a file that fits none is refused) |
| `signature.lines` | Regular expressions for given line numbers; all must match for detection |
| `header_line` | A positional metadata line: `line`, and `fields` by `index`, each with optional `type` (`quantity`, `datetime`, …) and `unit` |
| `datetime_formats` | `strptime` formats for date-time fields |
| `laser_from` | Canonical field that names the laser when the file has no laser column (here `meter_wavelength`) |
| `table.start_line`, `table.header_row: false`, `table.units_line` | A table without a header row, columns by `index`, units checked against a units line |
| `fields.<name>.key: true` | Required: a missing or bad value refuses the file (IMP-05) |
| `fields.<name>.missing` | Tokens that mean "no value" (e.g. `NAN`) |

Values that no field maps are kept with the reading or capture as
`header_line[i]` and `column[j]` attributes (IMP-10).

## 5. Adding a new layout

1. Put a few sample files in `tests/data/gold/<layout>/` (or the local GOLD
   folder) with a JSON fixture of the expected values.
2. Copy a mapping, change `id`, `signature`, and the field names, and set
   `version: 1`.
3. Run `powerwidget inspect --mapping <id> <file>` to see the parsed result
   without storing it, and `powerwidget check-config` to validate the mapping.
4. Add the golden-file test; the mapping's hash is recorded with every
   session it loads (QA-03).
