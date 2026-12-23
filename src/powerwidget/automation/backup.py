"""Database backups, deployment checks, and process priority (AUT-06, NFR-10).

Ported from PSFWidget ``psfwidget/automation/backup.py`` (commit 44e3689;
DEVELOPMENT_PLAN Q8), with PowerWidget's tables and without the chart drill.

The results database lives on a local disk (NFR-10); backups are its
copy on the network. Each backup is a consistent SQLite copy made while the
database may be open, verified by opening it and checking its integrity, and
written with a ``.sha256`` file so later corruption of the copy is detectable.
Only backups this function wrote (same name pattern) are removed by retention.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from powerwidget.ingest import sha256_of

BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
NICE_INCREMENT = 10
NETWORK_FILESYSTEMS = frozenset(
    {"nfs", "nfs4", "cifs", "smbfs", "smb3", "afpfs", "sshfs", "fuse.sshfs", "davfs", "9p"}
)


class BackupError(RuntimeError):
    """Raised when a backup cannot be made or does not verify."""


@dataclass(frozen=True)
class Backup:
    """A verified backup file."""

    path: Path
    sha256: str
    removed: tuple[Path, ...]
    """Older backups removed by retention."""


def _read_only(path: Path) -> sqlite3.Connection:
    """Open a database read-only; characters such as ``#`` and ``%`` in the path are quoted."""
    return sqlite3.connect(f"file:{quote(str(path), safe='/:' + chr(92))}?mode=ro", uri=True)


def backup_name(database: Path, when: datetime) -> str:
    """Return the file name of a backup of ``database`` made at ``when``."""
    return f"{database.stem}_{when:%Y%m%dT%H%M%SZ}.sqlite"


def verify(path: Path) -> str:
    """Check that a backup opens and passes SQLite's integrity check; return its SHA-256.

    Raises
    ------
    BackupError
        If the copy is damaged or its recorded hash does not match.
    """
    connection = _read_only(path)
    try:
        (result,) = connection.execute("PRAGMA integrity_check").fetchone()
    except sqlite3.DatabaseError as exc:
        raise BackupError(f"{path.name} is not a readable database: {exc}") from None
    finally:
        connection.close()
    if result != "ok":
        raise BackupError(f"{path.name} failed the integrity check: {result}")
    digest = sha256_of(path)
    recorded = path.with_name(path.name + ".sha256")
    if recorded.exists() and recorded.read_text("utf-8").split()[0] != digest:
        raise BackupError(f"{path.name} does not match its recorded SHA-256")
    return digest


def backup_database(database: Path, folder: Path, keep: int, now: datetime) -> Backup:
    """Copy the database to ``folder``, verify the copy, and apply retention.

    Raises
    ------
    BackupError
        If ``keep`` is less than 1, the database is missing, or the copy does
        not verify (the copy is then removed so a damaged file is never
        mistaken for a backup).
    """
    if keep < 1:
        raise BackupError(f"at least 1 backup must be kept, not {keep}")
    if not database.is_file():
        raise BackupError(f"no database at {database} to back up")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / backup_name(database, now)
    temporary = target.with_suffix(".partial")
    temporary.unlink(missing_ok=True)
    source = _read_only(database.resolve())
    copy = sqlite3.connect(temporary)
    try:
        source.backup(copy)  # consistent even while the database is open elsewhere
    finally:
        copy.close()
        source.close()
    try:
        digest = verify(temporary)
    except BackupError:
        temporary.unlink(missing_ok=True)
        raise
    temporary.replace(target)
    target.with_name(target.name + ".sha256").write_text(
        f"{digest}  {target.name}\n", encoding="utf-8"
    )
    pattern = f"{database.stem}_????????T??????Z.sqlite"
    existing = sorted(folder.glob(pattern), key=lambda p: p.name)
    removed = []
    for old in existing[: max(len(existing) - keep, 0)]:
        old.unlink()
        old.with_name(old.name + ".sha256").unlink(missing_ok=True)
        removed.append(old)
    return Backup(target, digest, tuple(removed))


def is_network_path(path: Path) -> bool:
    """Whether ``path`` is on a network share (UNC path, network drive, or NFS/SMB mount)."""
    text = str(path)
    if text.startswith(("\\\\", "//")):
        return True
    resolved = path.resolve() if path.exists() else path.parent.resolve()
    if sys.platform == "win32":  # pragma: no cover - Windows only
        import ctypes

        drive = os.path.splitdrive(str(resolved))[0]
        if drive:
            drive_remote = 4
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            return bool(kernel32.GetDriveTypeW(drive + "\\") == drive_remote)
        return False
    mounts = Path("/proc/mounts")
    if not mounts.exists():  # macOS: no /proc; network volumes are under /Volumes
        return False
    best, kind = "", ""
    for line in mounts.read_text("utf-8", errors="replace").splitlines():
        parts = line.split()
        if len(parts) >= 3 and str(resolved).startswith(parts[1]) and len(parts[1]) > len(best):
            best, kind = parts[1], parts[2]
    return kind in NETWORK_FILESYSTEMS


def lower_priority() -> bool:
    """Run the rest of this process at reduced priority; return whether it worked."""
    try:
        if sys.platform == "win32":  # pragma: no cover - Windows only
            import ctypes

            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            return bool(
                kernel32.SetPriorityClass(
                    kernel32.GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS
                )
            )
        os.nice(NICE_INCREMENT)
        return True
    except OSError:
        return False


@dataclass(frozen=True)
class RestoreCheck:
    """The outcome of a backup restore drill (AUT-06, QA-04)."""

    backup: Path
    sha256: str
    counts: dict[str, int]
    latest_session: str | None
    differences: tuple[str, ...]
    """How the backup differs from the live database, if one was given."""

    @property
    def passed(self) -> bool:
        """Whether the backup verified and holds everything the comparison expects."""
        return not self.differences


COUNTED_TABLES = (
    "source_files",
    "readings",
    "sessions",
    "computations",
    "metrics",
    "events",
    "exclusions",
    "reports",
    "approvals",
    "audit_log",
)


def _counts(connection: sqlite3.Connection) -> dict[str, int]:
    tables = {
        r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    return {
        table: int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        for table in COUNTED_TABLES
        if table in tables
    }


def restore_check(backup: Path, *, against: Path | None = None) -> RestoreCheck:
    """Verify a backup, open a restored copy with PowerWidget, and compare it with the live one.

    The backup itself is never opened for writing: a temporary copy is
    restored, opened as a results database, and its sessions are recomputed
    from the stored readings. With ``against``, every source file and event
    in the backup must also be in the live database (which may have more).

    Raises
    ------
    BackupError
        If the backup fails its integrity or SHA-256 check.
    """
    import shutil
    import tempfile

    from powerwidget.tracking.store import Database

    digest = verify(backup)
    differences: list[str] = []
    with tempfile.TemporaryDirectory(prefix="powerwidget-restore-") as temp:
        restored = Path(temp) / backup.name
        shutil.copy2(backup, restored)
        with Database(restored, "restore-check") as db:
            con = db.conn
            counts = _counts(con)
            latest = con.execute("SELECT MAX(created_at) FROM sessions").fetchone()[0]
            keys = {
                "source_files": {r[0] for r in con.execute("SELECT sha256 FROM source_files")},
                "events": {r[0] for r in con.execute("SELECT id FROM events")},
            }
            for session_id in [r[0] for r in con.execute("SELECT id FROM sessions")]:
                try:
                    db.captures(session_id)
                except Exception as exc:  # report every unreadable session
                    differences.append(f"session {session_id} cannot be rebuilt: {exc}")
    if against is not None:
        live = _read_only(against.resolve())
        try:
            live_counts = _counts(live)
            live_keys = {
                "source_files": {r[0] for r in live.execute("SELECT sha256 FROM source_files")},
                "events": {r[0] for r in live.execute("SELECT id FROM events")},
            }
        finally:
            live.close()
        for table, ids in keys.items():
            missing = ids - live_keys[table]
            if missing:
                differences.append(
                    f"{len(missing)} {table} in the backup are not in {against.name}"
                )
        for table, count in counts.items():
            if live_counts.get(table, 0) < count:
                differences.append(
                    f"{table}: backup has {count}, {against.name} only {live_counts.get(table, 0)}"
                )
    return RestoreCheck(backup, digest, counts, latest, tuple(differences))
