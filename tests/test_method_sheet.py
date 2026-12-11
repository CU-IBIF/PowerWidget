"""Printable method sheet (REP-10)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from powerwidget.methods import load_methods
from powerwidget.methods.sheet import render_method_sheet
from powerwidget.profiles import load_profiles


@pytest.fixture
def method(config_dir):
    return load_methods(config_dir)["lsm980-open-aperture"]


@pytest.mark.req("REP-10", "MDA-08")
def test_sheet_contents(method, config_dir) -> None:
    html = render_method_sheet(
        method, load_profiles(config_dir)["lsm980"], now=datetime(2026, 12, 8, tzinfo=UTC)
    )
    assert html.startswith("<!DOCTYPE html>")
    assert "Laser power at open aperture, LSM 980" in html and "DRAFT" in html
    assert method.sha256 in html and f"revision <b>{method.revision}</b>" in html
    assert "Thorlabs PM400" in html and "1925510" in html
    for laser in ("405", "445", "488", "514", "639"):
        assert f"<td>{laser}</td>" in html
    assert "to be filled from the ZEN export" in html  # set points pending
    assert "Record (fill in on the day)" in html and "Signature (operator)" in html
    assert "Open items in this method" in html
    assert "printed 2026-12-08 00:00 UTC" in html
    assert "<script" not in html and "http" not in html  # self-contained, prints offline


@pytest.mark.req("REP-10")
def test_sheet_shows_set_points_and_escapes(method) -> None:
    steps = (replace(method.lasers[0], set_point_pct=2.5, zen_settings={"Gain": "<600>"}),)
    html = render_method_sheet(
        replace(method, lasers=steps, status="approved", approved_by="A. Manager")
    )
    assert "<td>2.5</td>" in html
    assert "Gain: &lt;600&gt;" in html
    assert "DRAFT" not in html and "A. Manager" in html
