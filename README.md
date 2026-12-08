# PowerWidget

Laser-power quality control for the CU-IBIF microscope QA suite, alongside
[PSFWidget](https://github.com/CU-IBIF/PSFWidget) and
[MicrotubuleWidget](https://github.com/CU-IBIF/MicrotubuleWidget).

PowerWidget reads a folder of CSV files written by a microscope's
power-measurement routine, with power readings and metadata for every
installed laser. It stores the readings in an audited database and works out
power at the sample, linearity, and stability for each laser. It reports a
PASS / WARNING / FAIL status and tracks each laser over time on
Levey-Jennings charts with Westgard rules, which appear once a baseline has
been collected. There is no image data, so instead of napari it uses a local
web interface that opens in the browser, like the
[Reservation Reporting Database](https://github.com/CU-IBIF/ReservationReportingDatabase),
together with a command line and a Python API.

**Status:** M0 (foundation) in progress, version 0.0.1.dev0. PowerWidget
reads Thorlabs PM400 / S170C exports from the Zeiss LSM 980, groups them into
sessions, prints the measurement method sheet, and summarises power per
laser. There is no database, report, or web interface yet; see
[STATUS](docs/STATUS.md). The planning documents are drafts for review.

## Quick start

```bash
python -m pip install -e ".[dev]"

# Summarise a folder of PM400 files (one file per laser)
powerwidget summarize --instrument lsm980 --method lsm980-open-aperture \
    tests/data/gold/thorlabs_pm400_lsm980_2026-12-07 --csv out/lsm980.csv

# See how one file is read
powerwidget inspect tests/data/gold/thorlabs_pm400_lsm980_2026-12-07/cap2026_12_07_16_04_03_0.csv

# Print the method sheet for a data-collection day (open in a browser, print)
powerwidget method sheet lsm980-open-aperture -o out/method-sheet.html

# Check the configuration (mappings, instrument profiles, methods)
powerwidget check-config
```

Configuration lives in [`config/`](config/README.md): instrument profiles,
measurement methods, and any extra mappings.

## Documents

| Document | Content |
|---|---|
| [Needs](docs/NEEDS.md) | Context in the QA suite, stakeholders, user needs (UN-xx), assumptions |
| [Requirements](docs/REQUIREMENTS.md) | Requirements (IMP, MDA, MET, TRK, REP, UI, AUT, NFR, QA) with priority, needs, and V&V methods |
| [V&V Plan](docs/VV_PLAN.md) | Unit, integration, system, and validation activities (VAL-01 … VAL-08), test data, milestones |
| [Traceability matrix](docs/traceability.csv) | Generated: requirement → needs → methods → validation |
| [Development Plan](docs/DEVELOPMENT_PLAN.md) | Scope, technology, architecture, database schema, work packages, milestones, risks, open questions |
| [Input format](docs/INPUT_FORMAT.md) | Canonical fields and the YAML mapping for CSV layouts (to be finalised with sample files) |
| [Examples](examples/README.md) | An invented example CSV and the mapping that reads it |
| [Status](docs/STATUS.md) | What is implemented, what is verified, and what is next |
| [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) | Changes per version; how to develop and test |

The traceability matrix is generated from the requirements and the V&V plan:

```bash
python tools/build_traceability.py          # regenerate docs/traceability.csv
python tools/build_traceability.py --check  # what CI runs
```

## License

MIT, see [LICENSE](LICENSE).
