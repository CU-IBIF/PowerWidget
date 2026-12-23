# Release checklist

For each version (QA-07). Copy into the release pull request and tick.

## Before tagging

- [ ] All Must requirements due for this version have passing tests, and
      `python tools/build_traceability.py --check` passes.
- [ ] Run the *CI* workflow by hand (Actions → CI → Run workflow) on the
      release branch; it is green on Windows, macOS, and Linux with Python
      3.12 and 3.13 (lint, mypy, tests with coverage ≥ 85 %, configuration
      check, licence check). Pull requests are tested only on Linux with
      Python 3.13, to save Actions minutes, so they do not show problems that
      occur only on Windows.
- [ ] `src/powerwidget/__about__.py` has the new version; `CHANGELOG.md`
      moves *Unreleased* to the version and date, and notes any change to the
      database schema, configuration files, or status-file format.
- [ ] Documents updated: [STATUS](STATUS.md), [user manual](USER_MANUAL.md),
      [install guide](INSTALL.md), requirements and V&V plan if they changed.
- [ ] Run the *Release* workflow by hand (Actions → Release → Run workflow)
      on the release branch, and download the Windows program: unzip it on a
      clean Windows PC, double-click `powerwidget.exe`, load the golden files
      from `tests/data/gold`, issue a session report, and open the PDF.

## Tag

```bash
git tag -a v1.0.0 -m "PowerWidget 1.0.0"
git push origin v1.0.0
```

The *Release* workflow builds the wheel, sdist, and the Windows and Linux
programs; runs the self-test of the wheel on Windows, macOS, and Linux and
of both programs; and creates the GitHub release with the packages, the
programs, and the self-test records (JSON).

## After the release

- [ ] Attach the signed IQ/OQ record of the facility installation to the
      validation records.
- [ ] Install on the microscope PC (upgrade steps in [INSTALL.md](INSTALL.md)),
      run `powerwidget selftest`, and sign its record.
- [ ] For a release that changes results or rules: record the change in the
      validation summary and decide with the facility whether
      `powerwidget recompute` is run.
