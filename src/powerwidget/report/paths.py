"""Output file names from templates (REP-05).

A template is a relative path with ``{token}`` placeholders, for example
``{instrument}/{yyyy}/{date}_{hhmm}_power_session``. The file extension is
added for each format. Tokens (PSFWidget's, plus ``laser`` and ``hhmm``):

==============  ==============================================
``instrument``  instrument id
``laser``       laser id (``all`` for a whole-instrument output)
``date``        session (or report) date, ``YYYY-MM-DD``
``yyyy``        year
``mm``          month, two digits
``dd``          day, two digits
``hhmm``        start time, ``HHMM``
``session``     session id in the results database (``0`` if none)
``kind``        ``session``, ``trend``, or ``export``
==============  ==============================================

Values are made safe for file names on Windows, macOS, and Linux. Existing
files are never overwritten: ``_2``, ``_3``, … is added instead.

Ported from PSFWidget ``psfwidget/report/paths.py`` (commit 44e3689) so that both
QA tools produce reports with the same layout and status colours (REP-03).
"""

from __future__ import annotations

import re
import string
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path, PurePosixPath, PureWindowsPath

TOKENS = frozenset({"instrument", "laser", "date", "yyyy", "mm", "dd", "hhmm", "session", "kind"})
_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


class TemplateError(ValueError):
    """Raised when an output template is invalid."""


def check_template(template: str) -> None:
    """Raise :class:`TemplateError` unless ``template`` is a valid relative template."""
    if not template.strip():
        raise TemplateError("the output template is empty")
    try:
        fields = [name for _, name, _, _ in string.Formatter().parse(template) if name is not None]
    except ValueError as exc:
        raise TemplateError(f"invalid template {template!r}: {exc}") from None
    unknown = sorted(set(fields) - TOKENS)
    if unknown:
        raise TemplateError(
            f"unknown token(s) {unknown} in {template!r}; known: {', '.join(sorted(TOKENS))}"
        )
    path = PurePosixPath(template.replace("\\", "/"))
    # Absolute on any platform: a leading slash or backslash, or a drive letter
    # (Path.is_absolute alone misses "/x" on Windows and "C:/x" elsewhere).
    absolute = path.is_absolute() or PureWindowsPath(template).drive != ""
    if absolute or ".." in path.parts:
        raise TemplateError(
            f"template {template!r} must be a relative path inside the output root"
        )


def safe(value: object) -> str:
    """Return ``value`` as text usable in a file name."""
    text = _UNSAFE.sub("-", str(value)).strip(" .")
    return text or "-"


def token_values(
    *,
    instrument: str,
    when: datetime,
    kind: str,
    session: int | None = None,
    laser: str | None = None,
) -> dict[str, str]:
    """Return the values of every token."""
    return {
        "instrument": instrument,
        "laser": laser or "all",
        "date": when.strftime("%Y-%m-%d"),
        "yyyy": when.strftime("%Y"),
        "mm": when.strftime("%m"),
        "dd": when.strftime("%d"),
        "hhmm": when.strftime("%H%M"),
        "session": str(session or 0),
        "kind": kind,
    }


def render(template: str, root: Path, values: Mapping[str, str]) -> Path:
    """Return ``root`` joined with the filled-in template, without an extension.

    Raises
    ------
    TemplateError
        If the template is invalid.
    """
    check_template(template)
    filled = template.replace("\\", "/").format(**{k: safe(v) for k, v in values.items()})
    return root.joinpath(*[part for part in filled.split("/") if part])


def unique(path: Path) -> Path:
    """Return ``path``, or the first free ``<stem>_N<suffix>`` if it exists."""
    if not path.exists():
        return path
    number = 2
    while True:
        candidate = path.with_name(f"{path.stem}_{number}{path.suffix}")
        if not candidate.exists():
            return candidate
        number += 1
