"""Reading files as text with a list of candidate encodings (IMP-04)."""

from __future__ import annotations

import hashlib
from pathlib import Path

from powerwidget.errors import FileRejected
from powerwidget.model import SourceFile


def source_of(path: Path, data: bytes) -> SourceFile:
    """Provenance record for a file's bytes (IMP-07)."""
    return SourceFile(
        path=path, name=path.name, size=len(data), sha256=hashlib.sha256(data).hexdigest()
    )


def decode(path: Path, data: bytes, encodings: tuple[str, ...]) -> tuple[str, str]:
    r"""Decode ``data`` with the first encoding that succeeds strictly.

    Returns the text (newlines normalised to ``\\n``) and the encoding used.
    The Thorlabs Optical Power Monitor writes Windows-1252 (the degree sign is
    byte 0xB0), so a UTF-8 attempt fails cleanly and the next encoding is used.
    """
    if not data.strip():
        raise FileRejected(str(path), "the file is empty")
    for enc in encodings:
        try:
            text = data.decode(enc)
        except UnicodeDecodeError:
            continue
        return text.replace("\r\n", "\n").replace("\r", "\n"), enc
    raise FileRejected(str(path), f"cannot be decoded as any of {list(encodings)}")
