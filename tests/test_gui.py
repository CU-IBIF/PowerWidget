"""Web interface (UI-01, UI-03, UI-05, UI-06) with Streamlit's AppTest."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import powerwidget.gui.app as gui_app
from powerwidget.automation.cli import main
from powerwidget.gui.launch import streamlit_args

SCRIPT = str(Path(gui_app.__file__).with_name("streamlit_app.py"))


@pytest.fixture
def app(tmp_config: Path, monkeypatch):
    monkeypatch.setenv("POWERWIDGET_CONFIG", str(tmp_config))

    def make(page: str = "Data", operator: str = "") -> AppTest:
        at = AppTest.from_file(SCRIPT, default_timeout=60)
        at.run()
        if operator:
            at.sidebar.text_input(key="operator").input(operator).run()
        at.sidebar.radio[0].set_value(page).run()
        assert not at.exception, at.exception
        return at

    return make


def button(at: AppTest, label: str):
    return next(b for b in at.button if b.label == label)


def field(at: AppTest, label: str):
    return next(t for t in at.text_input if t.label == label)


def texts(at: AppTest) -> str:
    parts = [m.value for m in at.markdown] + [s.value for s in at.success]
    parts += [str(e.value) for e in at.error] + [str(i.value) for i in at.info]
    return "\n".join(map(str, parts))


@pytest.mark.req("UI-01", "UI-06")
@pytest.mark.parametrize("page", gui_app.PAGES)
def test_pages_render_without_operator(app, history, page: str) -> None:
    history(sessions=6)
    at = app(page)
    assert at.title[0].value == "PowerWidget"
    assert at.header[0].value == page
    for b in at.button:
        if b.label in ("Ingest", "Issue session report", "Issue trend report", "Record event",
                       "Save as new profile version", "Sign", "Issue audit report", "Apply",
                       "Save value"):  # fmt: skip
            assert b.disabled, b.label


@pytest.mark.req("UI-01", "UI-03", "IMP-09", "UI-06")
def test_data_page_ingests(app, gold_dir, cfg) -> None:
    at = app("Data", operator="GUI Tester")
    field(at, "Folder or file path").input(str(gold_dir)).run()
    button(at, "Ingest").click().run()
    assert not at.exception
    assert [m.value for m in at.metric][:3] == ["5", "0", "0"]
    from powerwidget.tracking.store import Database

    with Database(cfg.settings.database, "check") as db:
        assert db.session(1).created_by == "GUI Tester"
    field(at, "Folder or file path").input(str(gold_dir / "missing")).run()
    button(at, "Ingest").click().run()
    assert "does not exist" in texts(at)


@pytest.mark.req("UI-01", "REP-01", "TRK-08")
def test_sessions_page(app, history) -> None:
    _, db = history(sessions=6)
    at = app("Sessions", operator="GUI Tester")
    assert "Session 6" in at.subheader[0].value
    button(at, "Issue session report").click().run()
    assert not at.exception
    assert "Report 1, issue 1" in texts(at)
    assert db.report_version("session", "lsm980/6") is not None
    field(at, "Reason (required)").input("bumped")
    button(at, "Apply").click().run()
    assert db.exclusions()[(6, None)] == "bumped"
    assert "GUI Tester" in str(db.exclusion_history(6))


@pytest.mark.req("UI-01", "UI-05", "REP-02")
def test_trends_page(app, history) -> None:
    history(sessions=8)
    at = app("Trends", operator="GUI Tester")
    assert "Provisional limits from 8 of 20 sessions" in at.caption[0].value
    button(at, "Issue trend report").click().run()
    assert not at.exception and "issue 1" in texts(at)


@pytest.mark.req("UI-01", "UI-07")
def test_lookup_page(app, history) -> None:
    history(sessions=4)
    at = app("Lookup")
    assert any("mW · session 4" in s.value for s in at.success)


@pytest.mark.req("UI-01", "QA-03")
def test_instruments_page_writes_new_version(app, history, tmp_config: Path) -> None:
    _, db = history(sessions=2)
    at = app("Instruments", operator="GUI Tester")
    next(t for t in at.text_input if t.label.startswith("Time zone")).input("America/Denver")
    button(at, "Save as new profile version").click().run()
    assert "A reason is required." in texts(at)
    next(t for t in at.text_input if t.label.startswith("Reason")).input("Q13 answered")
    button(at, "Save as new profile version").click().run()
    assert not at.exception and "Saved version 2" in texts(at)
    assert (tmp_config / "instruments" / "history" / "lsm980.v1.yaml").exists()
    ev = db.events("lsm980")[-1]
    assert ev.kind == "profile change" and "timezone = America/Denver" in ev.description


@pytest.mark.req("UI-01", "TRK-07", "QA-02", "QA-06")
def test_events_page(app, history) -> None:
    cfg, db = history(sessions=3)
    from powerwidget.api import issue_session_report

    issue_session_report(db, cfg, 3, ("html",))
    at = app("Events & audit", operator="GUI Tester")
    field(at, "Description").input("Zeiss visit")
    at.checkbox[0].check()
    button(at, "Record event").click().run()
    assert db.events("lsm980")[-1].rebaseline
    button(at, "Sign").click().run()
    assert db.reports()[0]["decision"] == "approved"
    assert db.reports()[0]["signed_by"] == "GUI Tester"
    button(at, "Issue audit report").click().run()
    assert not at.exception and "Wrote" in texts(at)


def test_broken_config_is_reported(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("POWERWIDGET_CONFIG", str(tmp_path / "nowhere"))
    at = AppTest.from_file(SCRIPT, default_timeout=60).run()
    assert not at.exception and "cannot be loaded" in at.error[0].value


@pytest.mark.req("NFR-11", "UI-01", "UI-02")
def test_launch_is_local_only(tmp_config: Path, monkeypatch) -> None:
    args = streamlit_args(8600)
    assert "--server.address=127.0.0.1" in args
    assert "--browser.gatherUsageStats=false" in args
    seen = {}

    def fake(config, port, *, open_browser):
        seen.update(config=config, port=port, open_browser=open_browser)
        return 0

    monkeypatch.setattr("powerwidget.gui.launch.launch", fake)
    assert main(["gui", "--config", str(tmp_config), "--port", "8600", "--no-browser"]) == 0
    assert seen == {"config": tmp_config, "port": 8600, "open_browser": False}
