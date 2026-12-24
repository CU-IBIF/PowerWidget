"""Write reports to the output folder and register them (REP-03, REP-05, QA-02).

File names come from the settings' templates. An existing file is never
overwritten: a free name (``_2``, ``_3``, …) is used for every format of the
report at once, so the HTML and PDF of one issue share a name. Each issue is
recorded in the database with its SHA-256 and a version number; re-issuing a
report gives a new version that refers to the one it replaces, and an
approved report is never regenerated in place.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from powerwidget.report import document as doc
from powerwidget.report import paths
from powerwidget.report.render_html import write_html
from powerwidget.settings import Config
from powerwidget.tracking.store import Database

FORMATS = ("html", "pdf")


@dataclass
class Published:
    """Files written for one report issue."""

    report_id: int
    version: int
    files: dict[str, Path] = field(default_factory=dict)

    @property
    def main(self) -> Path:
        """The PDF if written, else the HTML."""
        return self.files.get("pdf") or self.files["html"]


def free_base(base: Path, suffixes: tuple[str, ...]) -> Path:
    """``base`` or ``base_N`` such that no ``base.<suffix>`` exists (REP-05)."""
    n = 1
    while True:
        candidate = base if n == 1 else base.with_name(f"{base.name}_{n}")
        if not any(candidate.with_name(f"{candidate.name}.{s}").exists() for s in suffixes):
            return candidate
        n += 1


def sha256_file(path: Path) -> str:
    """SHA-256 of a written file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def publish(
    db: Database,
    cfg: Config,
    report: doc.Report,
    *,
    kind: str,
    subject: str,
    template: str,
    when: datetime,
    instrument: str,
    session: int | None = None,
    laser: str | None = None,
    formats: tuple[str, ...] = FORMATS,
    extra: dict[str, str] | None = None,
) -> Published:
    """Write the report in each format plus ``extra`` text files (suffix → text)."""
    prev = db.report_version(kind, subject)
    issue = 1 if prev is None else prev["version"] + 1
    note = f"Issue {issue}" + ("" if prev is None else f", replaces issue {prev['version']}")
    if prev is not None and prev["decision"] == "approved":
        note += f" (approved by {prev['signed_by']}; that issue is kept unchanged)"
    report = replace(report, subtitle=f"{report.subtitle} · {note}")
    values = paths.token_values(
        instrument=instrument, when=when, kind=kind, session=session, laser=laser
    )
    base = paths.render(cfg.settings.templates[template], cfg.settings.output_root, values)
    suffixes = tuple(formats) + tuple((extra or {}).keys())
    base = free_base(base, suffixes)
    base.parent.mkdir(parents=True, exist_ok=True)
    files: dict[str, Path] = {}
    if "html" in formats:
        files["html"] = write_html(report, base.with_name(base.name + ".html"))
    if "pdf" in formats:
        from powerwidget.report.render_pdf import render_pdf

        files["pdf"] = render_pdf(report, base.with_name(base.name + ".pdf"))
    for suffix, text in (extra or {}).items():
        p = base.with_name(f"{base.name}.{suffix}")
        p.write_text(text, encoding="utf-8")
        files[suffix] = p
    main = files.get("pdf") or files["html"]
    status = report.status.value if report.status is not None else "-"
    rid, version = db.add_report(kind, subject, status, main, sha256_file(main))
    return Published(rid, version, files)
