"""Interactive Levey-Jennings charts for the web interface (UI-05, TRK-03, TRK-05).

Colours and line styles follow the report figures (:mod:`powerwidget.report.figures`),
so a chart looks the same on screen and in the PDF.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import altair as alt
import pandas as pd

from powerwidget.io.values import zone
from powerwidget.report import figures as fig
from powerwidget.tracking.control import Series
from powerwidget.tracking.store import Database

SEVERITY_LABEL = {
    "ok": "in control",
    "warning": "warning",
    "rejection": "rejection",
    "none": "no rules (baseline)",
}


def shown(t: datetime, tz: str | None) -> datetime:
    """A stored time as a naive local time for display."""
    if t.tzinfo is None:
        return t
    return (t.astimezone(zone(tz)) if tz else t).replace(tzinfo=None)


def series_frame(
    db: Database,
    series: Series,
    tz: str | None = None,
    start: date | None = None,
    end: date | None = None,
) -> pd.DataFrame:
    """One row per session of a series, for the chart, the table, and the CSV download."""
    seg = {s.index: s for s in series.segments}
    rows: list[dict[str, Any]] = []
    for p in series.points:
        when = shown(p.start, tz)
        if (start and when.date() < start) or (end and when.date() > end):
            continue
        s = seg[p.segment]
        status = "excluded" if p.excluded else SEVERITY_LABEL.get(p.severity, p.severity)
        rows.append(
            {
                "session": p.session_id,
                "date": when,
                "value": p.value,
                "unit": p.unit,
                "status": status,
                "rules": ", ".join(p.rules),
                "z": p.z,
                "excluded": p.excluded or "",
                "files": ", ".join(f.name for f in db.session_files(p.session_id)),
                "segment": p.segment,
                "limits": s.status,
                "mean": s.mean,
                "sd": s.sd,
            }
        )
    return pd.DataFrame(rows)


def _segments(frame: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for index, g in frame.groupby("segment"):
        mean, sd = g["mean"].iloc[0], g["sd"].iloc[0]
        if pd.isna(mean) or pd.isna(sd):
            continue
        x0, x1 = g["date"].min(), g["date"].max()
        for k, label in ((0, "mean"), (1, "±1 SD"), (2, "±2 SD"), (3, "±3 SD")):
            for sign in (1,) if k == 0 else (1, -1):
                rows.append(
                    {
                        "x0": x0,
                        "x1": x1,
                        "y": mean + sign * k * sd,
                        "line": label,
                        "segment": index,
                    }
                )
    return pd.DataFrame(rows)


def lj_altair(series: Series, frame: pd.DataFrame, tz: str | None = None) -> Any:
    """An interactive LJ chart: hover shows date, value, status, and files; zoom on dates."""
    unit = series.unit
    y_title = fig.axis_label(series.key.metric)
    x = alt.X("date:T", title=None)
    zoom = alt.selection_interval(bind="scales", encodings=["x"])
    layers: list[Any] = []
    limits = _segments(frame) if not frame.empty else pd.DataFrame()
    if not limits.empty:
        dash = {"mean": [], "±1 SD": [2, 3], "±2 SD": [5, 3], "±3 SD": [1, 0]}
        colour = {
            "mean": fig.INK_SECONDARY,
            "±1 SD": fig.INK_MUTED,
            "±2 SD": fig.WARNING,
            "±3 SD": fig.CRITICAL,
        }
        for line, d in dash.items():
            sub = limits[limits["line"] == line]
            if sub.empty:
                continue
            layers.append(
                alt.Chart(sub)
                .mark_rule(strokeDash=d, strokeWidth=1, color=colour[line])
                .encode(
                    x="x0:T",
                    x2="x1:T",
                    y=alt.Y("y:Q"),
                    tooltip=["line", alt.Tooltip("y:Q", format=".4g")],
                )
            )
    if series.spec_min is not None:
        layers.append(
            alt.Chart(pd.DataFrame({"y": [series.spec_min], "label": ["spec minimum"]}))
            .mark_rule(color=fig.CRITICAL, strokeWidth=1.5)
            .encode(y="y:Q", tooltip=["label", alt.Tooltip("y:Q", format=".4g")])
        )
    if series.events:
        ev = pd.DataFrame(
            [
                {
                    "date": shown(e.occurred_at, tz),
                    "event": f"{e.kind}: {e.description}"
                    + (" (new baseline)" if e.rebaseline else ""),
                }
                for e in series.events
            ]
        )
        layers.append(
            alt.Chart(ev)
            .mark_rule(color=fig.INK_SECONDARY, strokeDash=[4, 4], strokeWidth=1)
            .encode(x="date:T", tooltip=[alt.Tooltip("date:T", format="%Y-%m-%d"), "event"])
        )
    status_scale = alt.Scale(
        domain=["in control", "no rules (baseline)", "warning", "rejection", "excluded"],
        range=[fig.SERIES, "#8fb8ea", fig.WARNING, fig.CRITICAL, fig.INK_MUTED],
    )
    tooltip = [
        alt.Tooltip("date:T", title="session date", format="%Y-%m-%d %H:%M"),
        alt.Tooltip("value:Q", title=f"value ({unit})", format=".5g"),
        alt.Tooltip("status:N"),
        alt.Tooltip("rules:N"),
        alt.Tooltip("session:Q"),
        alt.Tooltip("files:N", title="file(s)"),
    ]
    if not frame.empty:
        base = alt.Chart(frame).encode(
            x=x, y=alt.Y("value:Q", title=y_title, scale=alt.Scale(zero=False))
        )
        included = frame[frame["status"] != "excluded"]
        layers.append(
            alt.Chart(included)
            .mark_line(color=fig.SERIES, strokeWidth=2)
            .encode(x=x, y=alt.Y("value:Q"))
        )
        layers.append(
            base.mark_point(size=80, filled=True, opacity=1)
            .encode(
                color=alt.Color(
                    "status:N",
                    scale=status_scale,
                    legend=alt.Legend(title="Status", orient="bottom"),
                ),
                shape=alt.condition(
                    "datum.status == 'excluded'", alt.value("cross"), alt.value("circle")
                ),
                tooltip=tooltip,
            )
            .add_params(zoom)
        )
    if not layers:
        layers.append(alt.Chart(pd.DataFrame({"date": [], "value": []})).mark_point())
    return alt.layer(*layers).properties(height=360, title=series.key.label)
