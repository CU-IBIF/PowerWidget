# Facility configuration

The CU-IBIF configuration for PowerWidget, under version control so every
change is reviewed and its SHA-256 recorded with the sessions it affects
(QA-03). Point PowerWidget at it with `--config config` (or the
`POWERWIDGET_CONFIG` environment variable).

| Folder | Content |
|---|---|
| `instruments/` | One profile per microscope (earlier versions edited in the web interface are kept in `instruments/history/`): installed lasers, aliases, expected power meter and sensor, time zone, how files are grouped into sessions (MDA-01) |
| `methods/` | One measurement method per microscope and procedure, with a revision number; printed with `powerwidget method sheet` (MDA-08, REP-10) |
| `settings.yaml` | Where the database, archive, outputs, and backups go; noise floor and plausibility limits; report file-name templates and branding |
| `automation.yaml` | Watch folders and schedules for `powerwidget run` (AUT-01 … AUT-06) |
| `mappings/` | Mappings for CSV layouts that are not built in (`powerwidget/mappings/builtin` has the Thorlabs PM400 export) |

Check that everything loads and refers to things that exist:

```bash
powerwidget check-config --config config
```

When a method changes, raise `revision` and describe the change in the pull
request; sessions keep the revision and hash they were measured with.
