"""SQLite schema, version 1 (DEVELOPMENT_PLAN §3.2; TRK-01, NFR-06).

Every table is append-only: triggers refuse ``UPDATE`` and ``DELETE``, so a
record can only be superseded by a newer row, never changed. Current state
(the latest computation of a session, whether a laser is excluded, the
current value of a metadata field) is the latest row for its key, and views
give it.

Files and their readings are the record. A *session* is a group of files on
one instrument; each time a session's files or settings change, a new
*computation* is appended with its metrics, so earlier results stay in the
history and any result can be traced to the software, method, profile, and
settings that produced it (QA-03).
"""

from __future__ import annotations

SCHEMA_VERSION = 1

APPEND_ONLY = (
    "schema_version",
    "source_files",
    "readings",
    "sessions",
    "session_files",
    "computations",
    "metrics",
    "metadata_values",
    "events",
    "exclusions",
    "reports",
    "approvals",
    "audit_log",
)

DDL = """
CREATE TABLE schema_version (
    version     INTEGER NOT NULL,
    applied_at  TEXT NOT NULL,
    applied_by  TEXT NOT NULL
);

CREATE TABLE source_files (
    id              INTEGER PRIMARY KEY,
    sha256          TEXT NOT NULL UNIQUE,
    name            TEXT NOT NULL,
    path            TEXT NOT NULL,
    size            INTEGER NOT NULL,
    instrument      TEXT NOT NULL,
    mapping_id      TEXT NOT NULL,
    mapping_version INTEGER NOT NULL,
    mapping_sha256  TEXT NOT NULL,
    encoding        TEXT NOT NULL,
    measured_at     TEXT NOT NULL,
    timezone        TEXT,
    metadata_json   TEXT NOT NULL,
    attributes_json TEXT NOT NULL,
    warnings_json   TEXT NOT NULL,
    archived_path   TEXT,
    ingested_by     TEXT NOT NULL,
    ingested_at     TEXT NOT NULL,
    host            TEXT NOT NULL
);

CREATE TABLE readings (
    id              INTEGER PRIMARY KEY,
    file_id         INTEGER NOT NULL REFERENCES source_files(id),
    row             INTEGER NOT NULL,
    laser           TEXT NOT NULL,
    laser_label     TEXT NOT NULL,
    set_point       REAL,
    power_mw        REAL NOT NULL,
    original_value  REAL NOT NULL,
    original_unit   TEXT NOT NULL,
    elapsed_s       REAL,
    timestamp       TEXT,
    meter_wavelength_nm REAL,
    attributes_json TEXT NOT NULL
);
CREATE INDEX readings_file ON readings(file_id);

CREATE TABLE sessions (
    id          INTEGER PRIMARY KEY,
    instrument  TEXT NOT NULL,
    method_id   TEXT,
    created_by  TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    host        TEXT NOT NULL
);

CREATE TABLE session_files (
    session_id  INTEGER NOT NULL REFERENCES sessions(id),
    file_id     INTEGER NOT NULL UNIQUE REFERENCES source_files(id),
    added_by    TEXT NOT NULL,
    added_at    TEXT NOT NULL
);

CREATE TABLE computations (
    id                INTEGER PRIMARY KEY,
    session_id        INTEGER NOT NULL REFERENCES sessions(id),
    start             TEXT NOT NULL,
    end               TEXT NOT NULL,
    timezone          TEXT,
    method_id         TEXT,
    method_revision   INTEGER,
    method_sha256     TEXT,
    method_status     TEXT,
    plane             TEXT NOT NULL,
    profile_version   INTEGER NOT NULL,
    profile_sha256    TEXT NOT NULL,
    settings_json     TEXT NOT NULL,
    settings_sha256   TEXT NOT NULL,
    software_version  TEXT NOT NULL,
    metric_version    INTEGER NOT NULL,
    lasers_json       TEXT NOT NULL,
    warnings_json     TEXT NOT NULL,
    reason            TEXT NOT NULL,
    computed_by       TEXT NOT NULL,
    computed_at       TEXT NOT NULL,
    host              TEXT NOT NULL
);
CREATE INDEX computations_session ON computations(session_id);

CREATE TABLE metrics (
    id              INTEGER PRIMARY KEY,
    computation_id  INTEGER NOT NULL REFERENCES computations(id),
    laser           TEXT NOT NULL,
    set_point       REAL,
    metric          TEXT NOT NULL,
    value           REAL NOT NULL,
    unit            TEXT NOT NULL,
    n               INTEGER NOT NULL
);
CREATE INDEX metrics_computation ON metrics(computation_id);

CREATE TABLE metadata_values (
    id          INTEGER PRIMARY KEY,
    session_id  INTEGER NOT NULL REFERENCES sessions(id),
    field       TEXT NOT NULL,
    value       TEXT,
    origin      TEXT NOT NULL CHECK (origin IN ('file', 'profile', 'user')),
    entered_by  TEXT NOT NULL,
    entered_at  TEXT NOT NULL
);

CREATE TABLE events (
    id          INTEGER PRIMARY KEY,
    instrument  TEXT NOT NULL,
    laser       TEXT,
    kind        TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    description TEXT NOT NULL,
    rebaseline  INTEGER NOT NULL CHECK (rebaseline IN (0, 1)),
    entered_by  TEXT NOT NULL,
    entered_at  TEXT NOT NULL
);

CREATE TABLE exclusions (
    id          INTEGER PRIMARY KEY,
    session_id  INTEGER NOT NULL REFERENCES sessions(id),
    laser       TEXT,
    action      TEXT NOT NULL CHECK (action IN ('exclude', 'include')),
    reason      TEXT NOT NULL,
    entered_by  TEXT NOT NULL,
    entered_at  TEXT NOT NULL
);

CREATE TABLE reports (
    id          INTEGER PRIMARY KEY,
    kind        TEXT NOT NULL,
    subject     TEXT NOT NULL,
    version     INTEGER NOT NULL,
    replaces    INTEGER REFERENCES reports(id),
    status      TEXT NOT NULL,
    path        TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    created_by  TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE approvals (
    id          INTEGER PRIMARY KEY,
    report_id   INTEGER NOT NULL REFERENCES reports(id),
    decision    TEXT NOT NULL CHECK (decision IN ('approved', 'rejected')),
    meaning     TEXT NOT NULL,
    comment     TEXT NOT NULL,
    signed_by   TEXT NOT NULL,
    signed_at   TEXT NOT NULL
);

CREATE TABLE audit_log (
    id          INTEGER PRIMARY KEY,
    actor       TEXT NOT NULL,
    host        TEXT NOT NULL,
    at          TEXT NOT NULL,
    action      TEXT NOT NULL,
    tbl         TEXT NOT NULL,
    row_id      INTEGER,
    details     TEXT NOT NULL
);

CREATE VIEW current_computations AS
    SELECT c.* FROM computations c
    WHERE c.id = (SELECT MAX(id) FROM computations c2 WHERE c2.session_id = c.session_id);

CREATE VIEW current_metadata AS
    SELECT m.* FROM metadata_values m
    WHERE m.id = (SELECT MAX(id) FROM metadata_values m2
                  WHERE m2.session_id = m.session_id AND m2.field = m.field);

CREATE VIEW current_exclusions AS
    SELECT x.* FROM exclusions x
    WHERE x.id = (SELECT MAX(id) FROM exclusions x2
                  WHERE x2.session_id = x.session_id
                    AND COALESCE(x2.laser, '') = COALESCE(x.laser, ''))
      AND x.action = 'exclude';
"""


def triggers() -> str:
    """Triggers that make every table append-only (NFR-06)."""
    parts = []
    for table in APPEND_ONLY:
        for op in ("UPDATE", "DELETE"):
            parts.append(
                f"CREATE TRIGGER {table}_no_{op.lower()} BEFORE {op} ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{table} is append-only: "
                f"{op} is not allowed'); END;"
            )
    return "\n".join(parts)
