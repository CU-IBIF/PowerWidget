"""Status, session and trend reports, publishing, exports, lookup, status file (REP, MET-02, UI-07)."""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path

import pytest

from powerwidget.api import latest_table, lookup, status_document, write_status
from powerwidget.errors import ConfigError
from powerwidget.exports import export_bundle, export_tables, import_bundle, parse_day
from powerwidget.ingest import ingest
from powerwidget.report.document import Status
from powerwidget.report.publish import free_base, publish
from powerwidget.report.render_html import render_html
from powerwidget.report.session import build_session_report
from powerwidget.report.trend import build_trend_report
from powerwidget.status import overall, session_status
from powerwidget.tracking.control import all_series
from powerwidget.tracking.store import Database


def statuses(cfg, db, sid):
    profile = cfg.profile("lsm980")
    return {
        s.laser: s for s in session_status(db, profile, db.session(sid), all_series(db, profile))
    }


@pytest.mark.req("REP-07", "MET-07")
def test_status_nothing_evaluated_is_never_pass(db, cfg, gold_dir) -> None:
    ingest(db, cfg, [gold_dir], instrument="lsm980")
    st = statuses(cfg, db, 1)
    assert st["405"].status is Status.NOT_EVALUATED
    assert "no spec limit" in st["405"].reasons[0]
    assert st["561"].reasons == ("not in the method; not measured",)
    assert overall(list(st.values())) is Status.NOT_EVALUATED


@pytest.mark.req("REP-07", "MET-07")
def test_status_expected_but_not_measured_warns(db, cfg, opm_session) -> None:
    ingest(db, cfg, [opm_session(lasers=((405, 3e-3),))], instrument="lsm980")
    st = statuses(cfg, db, 1)
    assert st["488"].status is Status.WARNING and st["488"].reasons == (
        "not measured in this session",
    )


@pytest.mark.req("REP-07", "TRK-09")
def test_status_spec_and_westgard(history) -> None:
    cfg, db = history(sessions=24, spec_488=0.85, step={405: (22, -10.0)})
    st = statuses(cfg, db, 24)
    assert st["488"].status is Status.FAIL and "below spec 0.85 mW" in st["488"].reasons[0]
    assert st["405"].status is Status.FAIL and "Westgard" in st["405"].reasons[0]
    assert st["639"].status is Status.PASS
    db.set_excluded(24, True, "wrong plane", laser="405")
    assert statuses(cfg, db, 24)["405"].status is Status.NOT_EVALUATED


@pytest.mark.req("REP-01", "REP-03", "REP-06", "MET-02")
def test_session_report(history) -> None:
    cfg, db = history(sessions=21)
    rep, _ = build_session_report(db, cfg, 21, now=datetime(2026, 6, 1))
    html = render_html(rep)
    for text in (
        "Status",
        "Power",
        "Session",
        "Figures",
        "Provenance",
        "% of baseline",
        "lsm980-open-aperture rev 1",
        "SHA-256",
        "Source files",
        "noise_floor_mw",
    ):
        assert text in html, text
    assert rep.status is Status.PASS
    assert "power during" in html
    blocks = {type(b).__name__ for b in rep.blocks}
    assert {"Table", "Figure", "KeyValues", "StatusLine"} <= blocks


@pytest.mark.req("REP-02", "TRK-03", "TRK-05")
def test_trend_report(history) -> None:
    cfg, db = history(sessions=8)
    db.add_event("lsm980", "service", datetime(2026, 2, 3), "visit")
    rep, _ = build_trend_report(
        db, cfg, "lsm980", start=parse_day("2026-01-20"), now=datetime(2026, 3, 1)
    )
    html = render_html(rep)
    assert "Provisional limits from 8 of 20 sessions" in html
    assert "Levey-Jennings charts" in html and "Events" in html and "visit" in html
    assert "Rule violations" in html and "None in this period." in html
    assert "2026-01-20 to latest; 5 session(s)" in rep.subtitle
    rep2, series2 = build_trend_report(db, cfg, "lsm980", laser="488", now=datetime(2026, 3, 1))
    assert "488" in rep2.title
    assert series2 and all(s.key.laser == "488" for s in series2)


@pytest.mark.req("REP-03", "REP-05", "QA-02")
def test_publish_never_overwrites_and_versions(history) -> None:
    cfg, db = history(sessions=3)
    rep, _ = build_session_report(db, cfg, 3)
    kw = dict(
        kind="session",
        subject="lsm980/3",
        template="session_report",
        when=db.session(3).start,
        instrument="lsm980",
        session=3,
    )
    first = publish(db, cfg, rep, **kw)
    assert first.version == 1 and first.files["pdf"].read_bytes().startswith(b"%PDF")
    assert first.files["html"].name == "2026-01-19_0900_power_session.html"
    db.approve(first.report_id, "approved", "reviewed and approved")
    before = first.files["pdf"].read_bytes()
    second = publish(db, cfg, rep, **kw)
    assert second.version == 2 and second.files["html"].name.endswith("_2.html")
    assert first.files["pdf"].read_bytes() == before  # approved issue untouched
    assert "replaces issue 1 (approved by Test Operator" in second.files["html"].read_text(
        encoding="utf-8"
    )
    row = db.report_version("session", "lsm980/3")
    assert row["replaces"] == first.report_id and row["sha256"]


def test_free_base(tmp_path: Path) -> None:
    (tmp_path / "a.pdf").write_text("x")
    assert free_base(tmp_path / "a", ("html", "pdf")) == tmp_path / "a_2"
    assert free_base(tmp_path / "b", ("html",)) == tmp_path / "b"


@pytest.mark.req("REP-04")
def test_exports(history, tmp_path: Path) -> None:
    _, db = history(sessions=3)
    files = export_tables(
        db, "lsm980", tmp_path / "x", lasers=["488"], start=parse_day("2026-01-10")
    )
    readings = list(csv.DictReader(files[0].open(encoding="utf-8")))
    metrics = list(csv.DictReader(files[1].open(encoding="utf-8")))
    assert {r["laser"] for r in readings} == {"488"} and len(readings) == 2 * 99
    assert {m["session"] for m in metrics} == {"2", "3"}
    assert metrics[0]["method_sha256"] and metrics[0]["profile_sha256"]
    (xlsx,) = export_tables(db, "lsm980", tmp_path / "y", fmt="xlsx")
    from openpyxl import load_workbook

    wb = load_workbook(xlsx)
    assert wb.sheetnames == ["Metrics", "Readings"] and wb["Readings"].max_row == 1 + 3 * 5 * 99
    with pytest.raises(ValueError, match="csv or xlsx"):
        export_tables(db, "lsm980", tmp_path / "z", fmt="ods")


@pytest.mark.req("TRK-11")
def test_bundle_round_trip(history, tmp_path: Path) -> None:
    cfg, db = history(sessions=4)
    db.add_event("lsm980", "service", datetime(2026, 1, 20), "visit", rebaseline=True)
    db.set_excluded(2, True, "bumped", laser="405")
    db.add_metadata(2, "operator", "A. B.", "user")
    export_bundle(db, tmp_path / "bundle")
    with Database(tmp_path / "other.sqlite", "Importer") as other:
        counts = import_bundle(other, cfg, tmp_path / "bundle")
        assert counts == {
            "files": 20,
            "duplicates": 0,
            "rejected": 0,
            "events": 1,
            "exclusions": 1,
            "metadata": 1,
        }
        a = [(m.laser, m.metric, m.value) for m in db.metrics(3)]
        b = [(m.laser, m.metric, m.value) for m in other.metrics(3)]
        assert a == b
        assert other.is_excluded(2, "405").startswith("bumped (by Test Operator")
        assert other.events("lsm980")[0].rebaseline
        again = import_bundle(other, cfg, tmp_path / "bundle")
        assert again["duplicates"] == 20 and again["events"] == 0
    (tmp_path / "bundle" / "manifest.json").write_text('{"format": "x"}')
    with pytest.raises(ConfigError, match="not a PowerWidget bundle"):
        import_bundle(db, cfg, tmp_path / "bundle")


@pytest.mark.req("UI-07", "MET-05", "UI-04")
def test_lookup(history) -> None:
    cfg, db = history(sessions=5)
    latest = lookup(db, cfg, "lsm980", "488")
    assert latest.session_id == 5 and latest.status is Status.NOT_EVALUATED
    early = lookup(db, cfg, "lsm980", "488 nm", at=datetime(2026, 1, 13))
    assert early.session_id == 2
    db.set_excluded(5, True, "x")
    assert lookup(db, cfg, "lsm980", "488").session_id == 4
    assert lookup(db, cfg, "lsm980", "488", at=datetime(2025, 1, 1)) is None
    assert lookup(db, cfg, "lsm980", "488", set_point=50) is None
    table = latest_table(db, cfg, "lsm980")
    assert [r["laser"] for r in table] == ["405", "445", "488", "514", "639"]
    assert {r["session"] for r in table} == {4}


@pytest.mark.req("REP-08", "AUT-05", "TRK-12")
def test_status_file_and_alert(history, tmp_path: Path) -> None:
    cfg, db = history(sessions=24, spec_488=0.85)
    doc = status_document(db, cfg, "lsm980", now=datetime(2026, 7, 1))
    assert set(doc) >= {"updated_utc", "overall", "run_errors", "configurations", "last_runs"}
    assert doc["overall"] == "FAIL"
    c488 = next(c for c in doc["configurations"] if c["laser"] == "488")
    assert c488["status"] == "FAIL" and c488["overdue"] is False
    status, alert = write_status(db, cfg, "lsm980", tmp_path, now=datetime(2026, 7, 1))
    assert json.loads(status.read_text(encoding="utf-8"))["instrument"] == "lsm980"
    assert alert is not None and "FAIL  lsm980 · 488" in alert.read_text(encoding="utf-8")
    db.set_excluded(24, True, "known", laser="488")
    db.set_excluded(23, True, "known", laser="488")
    late = status_document(db, cfg, "lsm980", now=datetime(2026, 12, 1))
    c405 = next(c for c in late["configurations"] if c["laser"] == "405")
    assert c405["overdue"] and any("overdue" in r for r in c405["reasons"])


@pytest.mark.req("MET-08", "QA-03")
def test_metrics_carry_unit_count_and_settings(history) -> None:
    _, db = history(sessions=1)
    metrics = db.metrics(1)
    power = next(m for m in metrics if m.metric == "power_mw" and m.laser == "488")
    assert power.unit == "mW" and power.n == 99
    comp = db.computations(1)[-1]
    settings = json.loads(comp["settings_json"])
    assert "noise_floor_mw" in settings and len(comp["settings_sha256"]) == 64
    assert comp["profile_sha256"] and comp["software_version"] and comp["metric_version"] == 1


@pytest.mark.req("REP-09")
def test_branding_on_reports(history, tmp_config: Path) -> None:
    import matplotlib.pyplot as plt

    fig = plt.figure(figsize=(1, 0.4))
    fig.savefig(tmp_config / "logo.png")
    plt.close(fig)
    p = tmp_config / "settings.yaml"
    text = p.read_text(encoding="utf-8")
    text = text.replace("  logo: null", "  logo: config/logo.png").replace(
        'footer: ""', 'footer: "Internal QC record"'
    )
    p.write_text(text, encoding="utf-8")
    cfg, db = history(sessions=1)
    rep, _ = build_session_report(db, cfg, 1)
    html = render_html(rep)
    assert "CU-IBIF" in html and "Internal QC record" in html and 'alt="logo"' in html
    pub = publish(
        db,
        cfg,
        rep,
        kind="session",
        subject="lsm980/1",
        template="session_report",
        when=db.session(1).start,
        instrument="lsm980",
        session=1,
    )
    assert pub.files["pdf"].stat().st_size > 10_000
