"""The PowerWidget web interface (UI-01).

Run with ``powerwidget gui``; the pages are thin layers over the Python API
(UI-04). Every page opens the database afresh for each interaction, as the
operator named in the sidebar (UI-06, QA-01). Nothing is written until an
operator name is given.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from powerwidget import __version__
from powerwidget.errors import PowerWidgetError
from powerwidget.settings import Config, load_config
from powerwidget.tracking.store import EVENT_KINDS, Database

PAGES = ("Data", "Sessions", "Trends", "Lookup", "Instruments", "Events & audit")
VIEWER = "(viewer)"
STATUS_ICON = {"PASS": "🟢", "WARNING": "🟠", "FAIL": "🔴", "NOT EVALUATED": "⚪"}


def config_dir() -> Path:
    """Configuration folder given to ``powerwidget gui`` (or ``./config``)."""
    from powerwidget.settings import default_config_dir

    return default_config_dir()


def operator() -> str | None:
    """The operator named in this browser session (UI-06)."""
    name = str(st.session_state.get("operator", "")).strip()
    return name or None


def need_operator() -> bool:
    """Show a hint and return False when no operator is named."""
    if operator() is None:
        st.info("Enter your name in the sidebar to make changes (UI-06).")
        return False
    return True


def badge(status: str | None) -> str:
    """A status with its icon; never colour alone."""
    if not status:
        return "–"
    return f"{STATUS_ICON.get(status, '')} {status}"


def show_time(t: datetime | None, tz: str | None) -> str:
    """A stored time for display, in the instrument's zone when known."""
    if t is None:
        return "–"
    from powerwidget.automation.db_cli import local

    return local(t, tz)


def downloads(files: dict[str, Path], key: str) -> None:
    """Download buttons for written files."""
    cols = st.columns(max(len(files), 1))
    mime = {"pdf": "application/pdf", "html": "text/html", "json": "application/json"}
    for col, (fmt, path) in zip(cols, files.items(), strict=False):
        col.download_button(
            f"Download {fmt.upper()}",
            path.read_bytes(),
            file_name=path.name,
            mime=mime.get(fmt, "application/octet-stream"),
            key=f"{key}-{fmt}",
        )


# ------------------------------------------------------------------- pages
def page_data(cfg: Config, db: Database, instrument: str) -> None:
    """Choose or drop files, ingest them, and show the summary (IMP-09, UI-03)."""
    from powerwidget.ingest import ingest

    st.header("Data")
    st.caption("Load power-meter files into the results database.")
    methods = [m for m in cfg.methods.values() if m.instrument == instrument]
    profile = cfg.profile(instrument)
    labels = [f"{m.id} rev {m.revision} ({m.status})" for m in methods]
    default = next((i for i, m in enumerate(methods) if m.id == profile.method), 0)
    choice = st.selectbox("Measurement method", labels, index=default) if methods else None
    method_id = methods[labels.index(choice)].id if choice else None
    folder = st.text_input("Folder or file path", placeholder=r"e.g. D:\PowerMeter\LSM980")
    recursive = st.checkbox("Include subfolders", value=True)
    uploads = st.file_uploader(
        "…or drop files here", type=["csv", "txt"], accept_multiple_files=True
    )
    if not st.button("Ingest", type="primary", disabled=operator() is None):
        need_operator()
        return
    paths: list[Path] = []
    if folder.strip():
        p = Path(folder.strip().strip('"'))
        if not p.exists():
            st.error(f"{p} does not exist.")
            return
        paths.append(p)
    if uploads:
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        target = cfg.settings.database.parent / "uploads" / stamp
        target.mkdir(parents=True, exist_ok=True)
        for up in uploads:
            dest = target / Path(up.name).name
            dest.write_bytes(up.getvalue())
            paths.append(dest)
    if not paths:
        st.warning("Choose a folder or drop files first.")
        return
    bar = st.progress(0.0, text="Starting…")

    def progress(i: int, n: int, name: str) -> None:
        bar.progress(i / max(n, 1), text=f"{i + 1} of {n}: {name}")

    summary = ingest(
        db,
        cfg,
        paths,
        instrument=instrument,
        method_id=method_id,
        recursive=recursive,
        progress=progress,
    )
    bar.progress(1.0, text="Done")
    c = st.columns(4)
    c[0].metric("Loaded", summary.count("loaded"))
    c[1].metric("Duplicates", summary.count("duplicate"))
    c[2].metric("Rejected", summary.count("rejected"))
    c[3].metric(
        "Sessions new / updated",
        f"{len(summary.sessions_created)} / {len(summary.sessions_updated)}",
    )
    for e in summary.errors:
        st.error(e)
    for w in summary.warnings:
        st.warning(w)
    for f in summary.rejected:
        st.error(f"Rejected {Path(f.path).name}: {f.reason}")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "file": Path(f.path).name,
                    "result": f.status,
                    "session": f.session_id,
                    "reason": f.reason,
                    "path": f.path,
                }
                for f in summary.files
            ]
        ),
        hide_index=True,
        width="stretch",
    )


def _session_statuses(cfg: Config, db: Database, instrument: str) -> dict[int, Any]:
    from powerwidget.status import overall, session_status
    from powerwidget.tracking.control import all_series

    profile = cfg.profile(instrument)
    series = all_series(db, profile)
    return {
        s.id: (overall(sts := session_status(db, profile, s, series)), sts)
        for s in db.sessions(instrument)
    }


def page_sessions(cfg: Config, db: Database, instrument: str) -> None:
    """Browse sessions, override metadata, exclude, issue the session report."""
    from powerwidget.api import issue_session_report

    st.header("Sessions")
    profile = cfg.profile(instrument)
    sessions = db.sessions(instrument)
    if not sessions:
        st.info("No sessions yet. Load files on the Data page.")
        return
    statuses = _session_statuses(cfg, db, instrument)
    excluded = db.exclusions()
    table = pd.DataFrame(
        [
            {
                "session": s.id,
                "start": show_time(s.start, profile.timezone),
                "files": len(db.session_files(s.id)),
                "method": s.method_id or "–",
                "status": badge(statuses[s.id][0].value),
                "excluded": excluded.get((s.id, None), ""),
            }
            for s in reversed(sessions)
        ]
    )
    st.dataframe(table, hide_index=True, width="stretch")
    ids = [s.id for s in reversed(sessions)]
    sid = st.selectbox(
        "Session", ids, format_func=lambda i: f"{i}: {table.set_index('session').loc[i, 'start']}"
    )
    s = db.session(sid)
    st.subheader(f"Session {sid} · {show_time(s.start, profile.timezone)}")
    st.markdown("**Status per laser**")
    st.dataframe(
        pd.DataFrame(
            [
                {"laser": x.laser, "status": badge(x.status.value), "why": "; ".join(x.reasons)}
                for x in statuses[sid][1]
            ]
        ),
        hide_index=True,
        width="stretch",
    )
    st.markdown("**Metrics**")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "laser": m.laser,
                    "set point %": m.set_point,
                    "metric": m.metric,
                    "value": m.value,
                    "unit": m.unit,
                }
                for m in db.metrics(sid)
            ]
        ),
        hide_index=True,
        width="stretch",
    )
    with st.expander("Metadata"):
        meta = db.metadata(sid)
        st.dataframe(
            pd.DataFrame(
                [{"field": k, "value": v, "origin": o, "by": b} for k, (v, o, b) in meta.items()]
            ),
            hide_index=True,
            width="stretch",
        )
        with st.form(f"meta-{sid}"):
            fld = st.text_input("Field", placeholder="e.g. operator, objective, plane")
            val = st.text_input("Value")
            if st.form_submit_button("Save value", disabled=operator() is None) and fld.strip():
                db.add_metadata(sid, fld.strip(), val.strip() or None, "user")
                st.success(f"{fld} saved; earlier values are kept in the audit trail.")
    with st.expander("Exclude or include"):
        lasers = ["whole session", *[x.id for x in profile.lasers]]
        with st.form(f"excl-{sid}"):
            which = st.selectbox("What", lasers)
            action = st.radio("Action", ("exclude", "include"), horizontal=True)
            reason = st.text_input("Reason (required)")
            if st.form_submit_button("Apply", disabled=operator() is None):
                if not reason.strip():
                    st.error("A reason is required.")
                else:
                    db.set_excluded(
                        sid,
                        action == "exclude",
                        reason.strip(),
                        laser=None if which == "whole session" else which,
                    )
                    st.success(f"{which}: {action}d.")
        hist = db.exclusion_history(sid)
        if hist:
            st.dataframe(pd.DataFrame(hist), hide_index=True, width="stretch")
    with st.expander("Source files"):
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "file": f.name,
                        "sha256": f.sha256,
                        "path": f.path,
                        "archived": f.archived_path,
                    }
                    for f in db.session_files(sid)
                ]
            ),
            hide_index=True,
            width="stretch",
        )
    if st.button("Issue session report", type="primary", disabled=operator() is None):
        with st.spinner("Rendering the report…"):
            pub, status = issue_session_report(db, cfg, sid)
        st.success(
            f"Report {pub.report_id}, issue {pub.version}: "
            f"{badge(status.value if status else None)}"
        )
        for p in pub.files.values():
            st.code(str(p), language=None)
        downloads(pub.files, f"session-{sid}")
    need_operator()


def page_trends(cfg: Config, db: Database, instrument: str) -> None:
    """Interactive LJ chart, violations, trend, and the trend report (TRK, UI-05)."""
    from powerwidget.api import issue_trend_report
    from powerwidget.gui.charts import lj_altair, series_frame
    from powerwidget.report.figures import lj_chart
    from powerwidget.tracking.control import build_series, tracked_keys

    st.header("Trends")
    profile = cfg.profile(instrument)
    keys = tracked_keys(db, profile)
    if not keys:
        st.info("No tracked values yet. Load files on the Data page.")
        return
    lasers = sorted(
        {k.laser for k in keys},
        key=lambda x: (
            [la.id for la in profile.lasers].index(x)
            if x in [la.id for la in profile.lasers]
            else 99
        ),
    )
    c = st.columns(3)
    laser = c[0].selectbox("Laser", lasers)
    mine = [k for k in keys if k.laser == laser]
    from powerwidget.tracking.metrics import METRICS

    metrics = list(dict.fromkeys(k.metric for k in mine))
    metric = c[1].selectbox("Metric", metrics, format_func=lambda m: METRICS[m].label)
    options = [k for k in mine if k.metric == metric]
    key = c[2].selectbox(
        "Set point / plane", options, format_func=lambda k: k.label.split(" · ", 2)[-1]
    )
    d = st.columns(2)
    start = d[0].date_input("From", value=None)
    end = d[1].date_input("To", value=None)
    series = build_series(db, profile, key)
    frame = series_frame(db, series, profile.timezone, start, end)
    seg = series.current_segment
    st.caption(seg.status + ("" if seg.rules_apply else " · Westgard rules are not yet evaluated"))
    st.altair_chart(lj_altair(series, frame, profile.timezone), width="stretch")
    if series.trend:
        t = series.trend
        text = f"Trend over the last {t.n} sessions: {t.pct_per_month:+.2f} % per month"
        if t.projected_crossing:
            text += f"; projected to cross {t.limit:.4g} on {t.projected_crossing:%Y-%m-%d}"
        st.write(text)
    flagged = frame[frame["rules"] != ""] if not frame.empty else frame
    st.markdown("**Rule violations**")
    if flagged.empty:
        st.write("None in this period.")
    else:
        st.dataframe(
            flagged[["session", "date", "value", "status", "rules", "files"]],
            hide_index=True,
            width="stretch",
        )
    slug = f"{instrument}_{laser}_{metric}"
    b = st.columns(3)
    b[0].download_button("Chart PNG", lj_chart(series), file_name=f"{slug}.png", mime="image/png")
    b[1].download_button(
        "Data CSV",
        frame.to_csv(index=False).encode("utf-8"),
        file_name=f"{slug}.csv",
        mime="text/csv",
    )
    scope = b[2].radio("Trend report for", ("this laser", "all lasers"), horizontal=True)
    if st.button("Issue trend report", type="primary", disabled=operator() is None):
        with st.spinner("Rendering the trend report…"):
            pub, status = issue_trend_report(
                db,
                cfg,
                instrument,
                laser=laser if scope == "this laser" else None,
                start=start,
                end=end,
            )
        st.success(
            f"Report {pub.report_id}, issue {pub.version}: "
            f"{badge(status.value if status else None)}"
        )
        for p in pub.files.values():
            st.code(str(p), language=None)
        downloads(pub.files, "trend")
    need_operator()


def page_lookup(cfg: Config, db: Database, instrument: str) -> None:
    """Latest power per laser and set point, and the power at a date (UN-09, UI-07)."""
    from powerwidget.api import latest_table, lookup

    st.header("Lookup")
    profile = cfg.profile(instrument)
    rows = latest_table(db, cfg, instrument)
    if not rows:
        st.info("No valid measurements yet.")
        return
    st.markdown("**Latest valid power**")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "laser": r["laser"],
                    "set point %": r["set_point_pct"],
                    "power mW": r["power_mw"],
                    "session": r["session"],
                    "measured": show_time(r["measured_at"], profile.timezone),
                }
                for r in rows
            ]
        ),
        hide_index=True,
        width="stretch",
    )
    st.markdown("**Power at a date**")
    c = st.columns(3)
    laser = c[0].selectbox("Laser", sorted({r["laser"] for r in rows}))
    sps = sorted(
        {
            r["set_point_pct"]
            for r in rows
            if r["laser"] == laser and r["set_point_pct"] is not None
        }
    )
    sp = c[1].selectbox(
        "Set point %", [None, *sps], format_func=lambda v: "latest" if v is None else f"{v:g}"
    )
    when = c[2].date_input("On or before", value=date.today())
    res = lookup(db, cfg, instrument, laser, sp, datetime.combine(when, time(23, 59, 59)))
    if res is None:
        st.warning("No valid measurement on or before that date.")
    else:
        st.success(
            f"{res.power_mw:.5g} mW · session {res.session_id} "
            f"({show_time(res.measured_at, profile.timezone)}) · {badge(res.status.value)}"
        )


def page_instruments(cfg: Config, db: Database, instrument: str) -> None:
    """View the profile; edit spec limits and meter data as a new profile version."""
    from powerwidget.profiles.edit import history_dir, update_profile
    from powerwidget.tracking.store import utc_now

    st.header("Instruments")
    p = cfg.profile(instrument)
    st.markdown(
        f"**{p.name}** (`{p.id}`), profile version {p.version} · SHA-256 `{p.sha256[:12]}`"
    )
    st.caption(p.source)
    c = st.columns(3)
    c[0].write(f"Time zone: {p.timezone or 'not set (Q13)'}")
    pm = p.power_meter
    c[1].write(f"Meter: {pm.console or '–'} / {pm.sensor_model or '–'} #{pm.sensor_serial or '–'}")
    c[2].write(f"Calibrated: {pm.calibration_date or 'not recorded'}")
    lasers = pd.DataFrame(
        [
            {
                "id": la.id,
                "wavelength nm": la.wavelength_nm,
                "spec min mW": la.spec_min_mw,
                "nominal mW": la.nominal_mw,
                "note": la.note or "",
            }
            for la in p.lasers
        ]
    ).astype({"spec min mW": "float64", "nominal mW": "float64"})
    st.markdown("**Lasers** (edit spec min and nominal power)")
    edited = st.data_editor(
        lasers,
        hide_index=True,
        width="stretch",
        disabled=["id", "wavelength nm", "note"],
        key=f"lasers-{instrument}",
    )
    e = st.columns(2)
    tz = e[0].text_input("Time zone (IANA, e.g. America/Denver)", value=p.timezone or "")
    cal = e[1].date_input("Power meter calibration date", value=pm.calibration_date)
    reason = st.text_input("Reason for the change (required)")
    if st.button("Save as new profile version", type="primary", disabled=operator() is None):
        changes: dict[str, Any] = {}
        for _, row in edited.iterrows():
            old = next(la for la in p.lasers if la.id == row["id"])
            for col, attr in (("spec min mW", "spec_min_mw"), ("nominal mW", "nominal_mw")):
                new = None if pd.isna(row[col]) else float(row[col])
                if new != getattr(old, attr):
                    changes[f"lasers.{old.id}.{attr}"] = new
        if (tz.strip() or None) != p.timezone:
            changes["timezone"] = tz.strip() or None
        if cal != pm.calibration_date:
            changes["power_meter.calibration_date"] = cal.isoformat() if cal else None
        if not reason.strip():
            st.error("A reason is required.")
        elif not changes:
            st.info("Nothing changed.")
        else:
            who = operator() or VIEWER
            new_p, kept = update_profile(Path(p.source), changes, who, reason.strip())
            summary = ", ".join(f"{k} = {v}" for k, v in changes.items())
            db.add_event(
                instrument,
                "profile change",
                utc_now(),
                f"profile version {new_p.version}: {summary}. {reason.strip()}",
            )
            st.success(
                f"Saved version {new_p.version}; version {p.version} kept as {kept.name}. "
                "Recompute sessions (CLI `recompute`) to apply new limits to past sessions."
            )
    need_operator()
    hist = sorted(history_dir(Path(p.source)).glob(f"{Path(p.source).stem}.v*"))
    if hist:
        st.caption("Earlier versions: " + ", ".join(h.name for h in hist))
    od = st.columns(2)
    od[0].write(f"Baseline sessions: {p.tracking.baseline_sessions}")
    od[1].write(f"Overdue after: {p.tracking.overdue_days:g} days")


def page_events(cfg: Config, db: Database, instrument: str) -> None:
    """Record events, review exclusions and reports, approve, and export the audit trail."""
    from powerwidget.api import AUDIT_COLUMNS, issue_audit_report

    st.header("Events & audit")
    profile = cfg.profile(instrument)
    st.subheader("Events")
    with st.form("event"):
        c = st.columns(3)
        kind = c[0].selectbox("Kind", EVENT_KINDS)
        when = c[1].date_input("Date", value=date.today())
        laser = c[2].selectbox("Laser", ["whole instrument", *[x.id for x in profile.lasers]])
        text = st.text_input("Description")
        rebase = st.checkbox("Start a new baseline from this event (TRK-07)")
        if st.form_submit_button("Record event", disabled=operator() is None):
            if not text.strip():
                st.error("A description is required.")
            else:
                db.add_event(
                    instrument,
                    kind,
                    datetime.combine(when, time()),
                    text.strip(),
                    laser=None if laser == "whole instrument" else laser,
                    rebaseline=rebase,
                )
                st.success("Event recorded.")
    events = db.events(instrument)
    if events:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "date": f"{e.occurred_at:%Y-%m-%d}",
                        "kind": e.kind,
                        "laser": e.laser or "all",
                        "description": e.description,
                        "new baseline": e.rebaseline,
                        "by": e.entered_by,
                    }
                    for e in reversed(events)
                ]
            ),
            hide_index=True,
            width="stretch",
        )
    st.subheader("Current exclusions")
    ex = db.exclusions()
    if ex:
        st.dataframe(
            pd.DataFrame(
                [
                    {"session": s, "laser": la or "whole session", "reason": r}
                    for (s, la), r in sorted(ex.items(), key=lambda kv: (kv[0][0], kv[0][1] or ""))
                ]
            ),
            hide_index=True,
            width="stretch",
        )
    else:
        st.write("None.")
    st.subheader("Reports and approvals")
    reports = db.reports()
    if reports:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "id": r["id"],
                        "kind": r["kind"],
                        "subject": r["subject"],
                        "issue": r["version"],
                        "status": badge(r["status"]),
                        "decision": r["decision"] or "not reviewed",
                        "signed by": r["signed_by"] or "",
                        "path": r["path"],
                    }
                    for r in reversed(reports)
                ]
            ),
            hide_index=True,
            width="stretch",
        )
        with st.form("approve"):
            fc = st.columns(2)
            rid = fc[0].selectbox("Report", [r["id"] for r in reversed(reports)])
            decision = fc[1].radio("Decision", ("approved", "rejected"), horizontal=True)
            meaning = st.text_input("Meaning of signature", value="reviewed and approved")
            comment = st.text_input("Comment (optional)")
            if st.form_submit_button("Sign", disabled=operator() is None):
                db.approve(int(rid), decision, meaning.strip(), comment.strip())
                st.success(f"Report {rid} {decision} by {operator()}.")
    else:
        st.write("No reports issued yet.")
    st.subheader("Audit trail")
    ac = st.columns(2)
    start = ac[0].date_input("From", value=None, key="audit-from")
    end = ac[1].date_input("To", value=None, key="audit-to")
    rows = db.audit_log(start, end)
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=300)
    b = st.columns(2)
    b[0].download_button(
        "Audit trail CSV",
        pd.DataFrame(rows, columns=list(AUDIT_COLUMNS)).to_csv(index=False).encode("utf-8"),
        file_name=f"powerwidget_audit_{date.today():%Y-%m-%d}.csv",
        mime="text/csv",
    )
    if b[1].button("Issue audit report", disabled=operator() is None):
        pub = issue_audit_report(db, cfg, start, end)
        st.success(f"Wrote {pub.main}")
        downloads(pub.files, "audit")
    need_operator()


RENDER: dict[str, Callable[[Config, Database, str], None]] = {
    "Data": page_data,
    "Sessions": page_sessions,
    "Trends": page_trends,
    "Lookup": page_lookup,
    "Instruments": page_instruments,
    "Events & audit": page_events,
}


def main() -> None:
    """Draw the app."""
    st.set_page_config(page_title="PowerWidget", page_icon="🔆", layout="wide")
    folder = config_dir()
    try:
        cfg = load_config(folder)
    except PowerWidgetError as exc:
        st.error(f"The configuration in {folder} cannot be loaded: {exc}")
        return
    with st.sidebar:
        st.title("PowerWidget")
        st.caption(f"Laser power QC · version {__version__}")
        st.text_input("Your name", key="operator", help="Attached to every change you make.")
        if not cfg.profiles:
            st.error("No instrument profiles in the configuration.")
            return
        instrument = st.selectbox(
            "Instrument", sorted(cfg.profiles), format_func=lambda i: cfg.profiles[i].name
        )
        page = st.radio("Page", PAGES)
        st.divider()
        st.caption(f"Database: {cfg.settings.database}")
        st.caption(f"Configuration: {folder.resolve()}")
    try:
        with Database(cfg.settings.database, operator() or VIEWER) as db:
            RENDER[page](cfg, db, instrument)
    except (PowerWidgetError, KeyError, ValueError) as exc:
        st.error(str(exc).strip("'\""))
