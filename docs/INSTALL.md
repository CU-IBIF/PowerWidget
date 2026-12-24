# Installing PowerWidget

PowerWidget runs on Windows 10/11, macOS, and Linux (NFR-04). It needs no
internet access once installed, and its web interface is reachable only
from the computer it runs on (NFR-11).

There are two ways to install it.

| | Ready-to-run program | Python package |
|---|---|---|
| For | The microscope or facility PC | Developers; scripted use; macOS |
| Needs | Nothing else | Python 3.12 or later |
| Get it | `PowerWidget-<version>-windows.zip` or `-linux.zip` from the GitHub release | the `.whl` file from the release, or the source |

## Ready-to-run program (Windows, Linux)

1. Unzip `PowerWidget-<version>-windows.zip` to a folder on a **local disk**,
   for example `C:\PowerWidget`. Do not use a network drive: the database
   must stay on a local disk (NFR-10).
2. Double-click `powerwidget.exe`. On the first start, PowerWidget copies
   `config.default\` to `config\` and creates `data\` for the database. A
   console window opens, and then the web interface opens in your browser at
   `http://127.0.0.1:8501`. Closing the console window stops PowerWidget.
3. Run the self-test once and keep its record (QA-05):

   ```bat
   cd C:\PowerWidget
   powerwidget selftest
   ```

   It writes `output\selftest\selftest_<host>_<time>.pdf` (and `.html`,
   `.json`). Print the PDF, check that every check says PASS, and sign it.

### Folder layout

```
C:\PowerWidget\
  powerwidget.exe      the program (CLI and web interface)
  _internal\           its libraries; do not edit
  config.default\      configuration template shipped with this version
  config\              the facility configuration (created on first run; yours)
  data\                results database and archived source files (yours)
  output\              reports, exports, status files, self-test records
  backups\             verified database backups
```

Where reports, backups, and status files go is set in `config\settings.yaml`
(`output_root`, `backup_dir`); these may be network folders.

### Upgrading

1. Stop PowerWidget and any scheduled `powerwidget run` task.
2. Make a backup: `powerwidget backup`.
3. Unzip the new version **over** the old folder. The zip contains only the
   program, `_internal\`, and `config.default\`; your `config\`, `data\`,
   `output\`, and `backups\` are not touched.
4. Compare `config.default\` with `config\` (the changelog lists new
   settings) and copy over what you need.
5. Run `powerwidget check-config` and `powerwidget selftest`, and sign the
   new IQ/OQ record.

PowerWidget checks the database's schema version when it opens it, and
refuses a database whose schema it does not support rather than guessing.
The changelog says when a version changes the schema (all versions so far
use schema 1).

## Python package

```bash
python -m pip install powerwidget-<version>-py3-none-any.whl
# or, from the source folder, for development:
python -m pip install -e ".[dev]"
```

Then copy the repository's `config/` folder to where PowerWidget should
keep its data, and either run commands from the folder that contains it or
point to it:

```bash
export POWERWIDGET_CONFIG=/srv/powerwidget/config   # Windows: set POWERWIDGET_CONFIG=...
powerwidget check-config
powerwidget selftest
powerwidget gui
```

## Scheduled runs

`powerwidget run` processes the watch folders and runs the trend report and
backup jobs when they are due (see `config/automation.yaml` and the
[user manual](USER_MANUAL.md#unattended-runs)). Ask the operating system to
call it every few minutes:

**Windows Task Scheduler:** create a task that runs `C:\PowerWidget\powerwidget.exe`
with the arguments `run`, starting in `C:\PowerWidget`, every 15 minutes,
"whether the user is logged on or not", under a service account. Runs are
recorded as `powerwidget-scheduler (<account>)` (QA-01).

**cron (Linux, macOS):**

```cron
*/15 * * * * cd /srv/powerwidget && POWERWIDGET_CONFIG=/srv/powerwidget/config powerwidget run >> output/_powerwidget/cron.log 2>&1
```

Two runs never overlap: a run that finds another one in progress exits with
status 3 and does nothing.

## Uninstalling

Delete the folder (or `pip uninstall powerwidget`). Keep `data\`,
`backups\`, and `output\` if the records must be retained.
