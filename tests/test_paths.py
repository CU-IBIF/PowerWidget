"""Output file name templates (REP-05)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from powerwidget.report.paths import (
    TemplateError,
    check_template,
    render,
    safe,
    token_values,
    unique,
)


@pytest.mark.req("REP-05")
def test_render_tokens(tmp_path: Path) -> None:
    values = token_values(
        instrument="lsm980", when=datetime(2026, 3, 4, 9, 5), kind="session", session=7
    )
    path = render(
        "{instrument}/{yyyy}/{mm}/{date}_{hhmm}_{kind}_{session}_{laser}", tmp_path, values
    )
    assert path == tmp_path / "lsm980" / "2026" / "03" / "2026-03-04_0905_session_7_all"
    assert safe("a:b/c*d") == "a-b-c-d" and safe(" . ") == "-"


@pytest.mark.req("REP-05")
@pytest.mark.parametrize("bad", ["", "{nope}", "/abs/{date}", "C:/x", "../{date}", "{date"])
def test_bad_templates(bad: str) -> None:
    with pytest.raises(TemplateError):
        check_template(bad)


@pytest.mark.req("REP-05", "QA-02")
def test_unique(tmp_path: Path) -> None:
    p = tmp_path / "r.pdf"
    assert unique(p) == p
    p.write_text("x")
    (tmp_path / "r_2.pdf").write_text("x")
    assert unique(p) == tmp_path / "r_3.pdf"
