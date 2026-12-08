# Example input (synthetic)

**These files are invented to illustrate the input model and CSV profile
mechanism. They are not from any real microscope and their layout is not a
vendor's.** Real layouts will be added once sample files are received
(open question Q1); profiles for them will live in `profiles/`.

| File | What it shows |
|---|---|
| `example_session.csv` | A key-value header block, then a long table: one row per laser line × set point, a laser-off zero reading, and a short stability trace at 100% for 488 nm |
| `example-vendor-v1.toml` | The CSV profile that reads it ([INPUT_FORMAT.md §2](../../docs/INPUT_FORMAT.md#2-csv-profile-toml)) |
| `example-instrument.toml` | Laser inventory and spec limits for the instrument ([INPUT_FORMAT.md §3](../../docs/INPUT_FORMAT.md#3-instrument-configuration-laser-inventory)) |
