"""Exceptions raised by PowerWidget."""

from __future__ import annotations


class PowerWidgetError(Exception):
    """Base class for all PowerWidget errors."""


class ConfigError(PowerWidgetError):
    """A mapping, profile, method, or settings file is invalid (AUT-04).

    The message names the file and the key, so that staff can fix it.
    """


class FileRejected(PowerWidgetError):  # noqa: N818 - reads as the outcome
    """A data file cannot be read or fails validation (IMP-08, NFR-05).

    Parameters
    ----------
    path
        The file, as given.
    reason
        What is wrong, in words an operator can act on.
    line
        1-based line number in the file, when the problem is on one line.
    field
        The canonical field concerned, if any.
    """

    def __init__(
        self, path: str, reason: str, *, line: int | None = None, field: str | None = None
    ) -> None:
        self.path = path
        self.reason = reason
        self.line = line
        self.field = field
        where = f" line {line}" if line is not None else ""
        what = f" [{field}]" if field else ""
        super().__init__(f"{path}{where}{what}: {reason}")
