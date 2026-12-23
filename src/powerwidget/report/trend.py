"""The trend report: one instrument (or one laser) over a date range (REP-02, TRK-03 … TRK-12).

Contents: the latest status per laser; a summary table per tracked series
(latest value, limits state, mean and SD, rules, trend, projected spec
crossing); an LJ chart per series (or the interim chart while the baseline
is in progress); rule violations; events; exclusions; overdue lasers.
Limits are computed from the whole history, so a date range only selects
what is shown, never what the limits are.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from powerwidget.io.values import wall_time
from powerwidget.report import document as doc
from powerwidget.report.figures import lj_chart
from powerwidget.report.session import branding, fmt, when
from powerwidget.settings import Config
from powerwidget.status import overall, session_status
from powerwidget.tracking.control import Series, all_series, overdue
from powerwidget.tracking.metrics import METRICS
from powerwidget.tracking.store import Database, utc_now


def _in_range(t: datetime, start: date | None, end: date | None, tz: str | None) -> bool:
    d = wall_time(t, tz).date()  # the date at the instrument, not in UTC
    return (start is None or d >= start) and (end is None or d <= end)


def crop(series: Series, start: date | None, end: date | None, tz: str | None) -> Series:
    """A copy of ``series`` showing only points and events in the date range."""
    return replace(
        series,
        points=[p for p in series.points if _in_range(p.start, start, end, tz)],
        events=[e for e in series.events if _in_range(e.occurred_at, start, end, tz)],
    )


def build_trend_report(
    db: Database,
    cfg: Config,
    instrument: str,
    *,
    laser: str | None = None,
    start: date | None = None,
    end: date | None = None,
    now: datetime | None = None,
) -> tuple[doc.Report, list[Series]]:
    """Build the trend report model; returns it with the (uncropped) series."""
    profile = cfg.profile(instrument)
    if laser is not None:
        laser = profile.laser(laser).id
    series = [s for s in all_series(db, profile) if laser is None or s.key.laser == laser]
    tz = profile.timezone
    shown = [c for c in (crop(s, start, end, tz) for s in series) if c.points]
    sessions = [s for s in db.sessions(instrument) if _in_range(s.start, start, end, tz)]
    blocks: list[doc.Block] = []
    status = doc.Status.NOT_EVALUATED
    if sessions:
        latest = sessions[-1]
        statuses = [
            st
            for st in session_status(db, profile, latest, series)
            if laser is None or st.laser == laser
        ]
        status = overall(statuses)
        blocks += [
            doc.Heading("Latest session"),
            doc.Paragraph(f"Session {latest.id}, {when(latest.start, latest.timezone)}"),
            doc.Table(
                ("Laser", "Status", "Reason"),
                tuple((st.laser, st.status.value, "; ".join(st.reasons)) for st in statuses),
                status_column=1,
            ),
        ]
    late = [o for o in overdue(db, profile, now) if laser is None or o.laser == laser]
    if late:
        blocks += [
            doc.Heading("Overdue lasers"),
            doc.Table(
                ("Laser", "Last valid session", "Days"),
                tuple(
                    (
                        o.laser,
                        "never" if o.last is None else when(o.last, profile.timezone),
                        "–" if o.days is None else f"{o.days:.0f}",
                    )
                    for o in late
                ),
                caption=f"No valid session within {profile.tracking.overdue_days:g} days (TRK-12)",
            ),
        ]
    rows = []
    for s in series:
        last = s.latest
        seg = s.current_segment
        t = s.trend
        rows.append(
            (
                s.key.laser,
                "–" if s.key.set_point is None else f"{s.key.set_point:g}",
                METRICS[s.key.metric].label + (f" ({s.unit})" if s.unit else ""),
                "–" if last is None else f"{last.value:.5g}",
                seg.status,
                fmt(seg.mean, 5),
                fmt(seg.sd, 3),
                "–" if last is None or not last.rules else ", ".join(last.rules),
                "–" if t is None else f"{t.pct_per_month:+.2f}",
                "–"
                if t is None or t.projected_crossing is None
                else f"{t.projected_crossing:%Y-%m-%d}",
            )
        )
    blocks += [
        doc.Heading("Summary"),
        doc.Table(
            (
                "Laser",
                "Set pt %",
                "Metric",
                "Latest",
                "Limits",
                "Mean",
                "SD",
                "Rules",
                "Trend %/month",
                "Reaches spec",
            ),
            tuple(rows),
            numeric=frozenset({1, 3, 5, 6, 8}),
            caption=f"Trend: least-squares slope over the last {profile.tracking.trend_sessions} "
            "included sessions of the current baseline segment (TRK-10).",
        ),
    ]
    if shown:
        blocks.append(doc.PageBreak())
        blocks.append(doc.Heading("Levey-Jennings charts"))
        for s in shown:
            blocks.append(doc.Figure(lj_chart(s), s.key.label, 1.0))
    violations = [
        (
            s.key.label,
            str(p.session_id),
            when(p.start, profile.timezone),
            f"{p.value:.5g}",
            ", ".join(p.rules),
            p.severity,
        )
        for s in shown
        for p in s.points
        if p.rules
    ]
    blocks += [doc.Heading("Rule violations")]
    blocks.append(
        doc.Table(("Series", "Session", "Date", "Value", "Rules", "Severity"), tuple(violations))
        if violations
        else doc.Paragraph("None in this period.", muted=True)
    )
    events = [
        e
        for e in db.events(instrument)
        if _in_range(e.occurred_at, start, end, tz) and (laser is None or e.laser in (None, laser))
    ]
    blocks += [doc.Heading("Events")]
    blocks.append(
        doc.Table(
            ("Date", "Laser", "Kind", "Description", "New baseline", "Entered by"),
            tuple(
                (
                    f"{wall_time(e.occurred_at, tz):%Y-%m-%d}",
                    e.laser or "all",
                    e.kind,
                    e.description,
                    "yes" if e.rebaseline else "no",
                    e.entered_by,
                )
                for e in events
            ),
        )
        if events
        else doc.Paragraph("None in this period.", muted=True)
    )
    excl = [
        (str(sid), lz or "all", reason)
        for (sid, lz), reason in sorted(db.exclusions().items(), key=lambda kv: kv[0][0])
        if any(s.id == sid for s in sessions) and (laser is None or lz in (None, laser))
    ]
    blocks += [doc.Heading("Exclusions")]
    blocks.append(
        doc.Table(("Session", "Laser", "Reason"), tuple(excl))
        if excl
        else doc.Paragraph("None in this period.", muted=True)
    )
    period = f"{start or 'start'} to {end or 'latest'}"
    blocks += [
        doc.Heading("Provenance"),
        doc.KeyValues(
            (
                ("Profile", f"{profile.id} v{profile.version}, SHA-256 {profile.sha256}"),
                (
                    "Baseline",
                    f"first {profile.tracking.baseline_sessions} included sessions per "
                    "segment; provisional limits "
                    + ("shown" if profile.tracking.provisional else "not shown"),
                ),
                ("Sessions in period", str(len(sessions))),
                ("Report generated", f"{(now or utc_now()):%Y-%m-%d %H:%M UTC} by {db.actor}"),
            )
        ),
    ]
    title = f"Laser power trend report — {profile.name}" + (f", laser {laser}" if laser else "")
    report = doc.Report(
        title=title,
        subtitle=f"{period}; {len(sessions)} session(s)",
        status=status,
        generated_utc=now or utc_now(),
        blocks=tuple(blocks),
        branding=branding(cfg),
    )
    return report, series
