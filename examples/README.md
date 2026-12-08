# Examples

**Invented for illustration.** These files are not from a real microscope, and
their layout is not a vendor's. They show the input model and the draft
mapping schema in [docs/INPUT_FORMAT.md](../docs/INPUT_FORMAT.md), and can
serve as a first test fixture. They will be joined by real layouts once sample
files arrive (open question Q2 in the
[Development Plan](../docs/DEVELOPMENT_PLAN.md#8-open-questions)).

| File | What it shows |
|---|---|
| [`input/example_session.csv`](input/example_session.csv) | A "Key: Value" header block (microscope, date, operator, meter, sensor serial, calibration date), then one row per laser and set point: a 0 % zero reading (MET-09), 1, 10, 50, and 100 % for linearity (MET-03), five repeats at 100 % for 488 nm for short-term stability (MET-04), and the 640 nm line in µW to exercise unit conversion (IMP-05) |
| [`mappings/example_vendor_v1.yaml`](mappings/example_vendor_v1.yaml) | The mapping that reads it, in the draft schema of INPUT_FORMAT.md §2 |

In an installation, mappings live in `config/mappings/` (see the
Development Plan, §6).
