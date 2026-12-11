# Contributing

## Set up

```bash
python -m pip install -e ".[dev]"
pre-commit install
```

## Before each commit

```bash
ruff check . && ruff format --check .
mypy
pytest                                       # coverage must stay ≥ 85 %
python tools/build_traceability.py --check   # after changing requirements or the V&V plan
powerwidget check-config --config config
```

## Conventions

- Mark each test with the requirements it verifies:
  `@pytest.mark.req("IMP-01", "MET-03")`.
- Golden files in `tests/data/gold/` are never edited; add a folder with a
  `MANIFEST.json` of SHA-256 hashes. Real facility files go in only with the
  facility's agreement (VV_PLAN §3).
- A new CSV layout is a new mapping file, not new code where possible
  (see [Input format](docs/INPUT_FORMAT.md#5-adding-a-new-layout)).
- A change to a method that is in use is a new `revision`, never an edit of
  an approved one.
- Docstrings follow the numpy convention; public code is fully typed.
