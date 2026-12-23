"""Report figures: LJ charts, power against set point, stability (REP-01, REP-02, TRK-03).

Same light theme and marks as PSFWidget's charts, so the two tools' reports
read alike: one blue series, Westgard warnings as amber triangles and
rejections as red diamonds (shape and colour, never colour alone), excluded
sessions hollow and unconnected, events as vertical lines (solid when they
start a new baseline), the spec limit as a dash-dot line, and the baseline
period shaded. Until limits exist, the chart says so in its subtitle (TRK-05).
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from powerwidget.metrics.power import Linearity
from powerwidget.tracking.control import Series
from powerwidget.tracking.metrics import METRICS

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_SECONDARY = "#52514e"
INK_MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
SERIES = "#2a78d6"
WARNING = "#fab219"
CRITICAL = "#d03b3b"
BASELINE_SHADE = "#f0efec"


def _figure(width: float, height: float) -> Any:
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    fig = Figure(figsize=(width, height), facecolor=SURFACE)
    FigureCanvasAgg(fig)
    return fig


def _png(fig: Any, dpi: int = 130) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, facecolor=SURFACE)
    return buf.getvalue()


def _axes(fig: Any, rect: tuple[float, float, float, float]) -> Any:
    ax = fig.add_axes(rect, facecolor=SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)
    ax.tick_params(colors=INK_MUTED, labelsize=8, length=3)
    ax.grid(axis="y", color=GRID, linewidth=0.6, zorder=0)
    ax.set_axisbelow(True)
    return ax


def _naive(t: datetime) -> datetime:
    return t.astimezone(UTC).replace(tzinfo=None) if t.tzinfo is not None else t


def _x(t: datetime) -> float:
    """Matplotlib's date number of a time."""
    from matplotlib.dates import date2num

    return float(date2num(t))  # type: ignore[no-untyped-call]


def axis_label(metric: str) -> str:
    """e.g. ``Power (mW)``."""
    info = METRICS[metric]
    return f"{info.label} ({info.unit})" if info.unit else info.label


def lj_chart(series: Series) -> bytes:
    """A Levey-Jennings chart of a series as PNG (TRK-03, TRK-05, TRK-07 … TRK-09)."""
    from matplotlib.dates import AutoDateLocator, ConciseDateFormatter
    from matplotlib.lines import Line2D

    fig = _figure(8.0, 3.6)
    ax = _axes(fig, (0.09, 0.2, 0.69, 0.62))
    pts = series.points
    times = [_naive(p.start) for p in pts]
    spread = (max(times) - min(times)) if times else timedelta(0)
    pad = max(spread / 40, timedelta(hours=12))
    bounds = [*times]
    for e in series.events:
        bounds.append(_naive(e.occurred_at))
    xmin, xmax = min(bounds) - pad, max(bounds) + pad
    limits: list[float] = []
    handles: list[Any] = [
        Line2D([], [], color=SERIES, lw=2, marker="o", ms=5, label="session value")
    ]
    seg_bounds = [xmin] + [_naive(s.event.occurred_at) for s in series.segments[1:] if s.event]
    seg_bounds.append(xmax)
    shaded = provisional = False
    for i, seg in enumerate(series.segments):
        x0, x1 = seg_bounds[i], seg_bounds[i + 1]
        if seg.baseline_span is not None:
            # From the segment, not the points: a date range may hide baseline sessions.
            bx0 = _naive(seg.baseline_span[0]) - pad / 2
            bx1 = _naive(seg.baseline_span[1]) + pad / 2
        if seg.baseline_span is not None and bx1 > xmin and bx0 < xmax:
            ax.axvspan(_x(bx0), _x(bx1), color=BASELINE_SHADE, zorder=0, lw=0)
            shaded = True
        if seg.has_limits:
            assert seg.mean is not None and seg.sd is not None
            style = "--" if seg.state == "provisional" else "-"
            provisional |= seg.state == "provisional"
            ax.hlines(seg.mean, _x(x0), _x(x1), color=INK_SECONDARY, lw=1.1, ls=style)
            for k, alpha in ((1, 0.35), (2, 0.6), (3, 0.9)):
                for sign in (1, -1):
                    y = seg.mean + sign * k * seg.sd
                    ax.hlines(
                        y,
                        _x(x0),
                        _x(x1),
                        color=INK_MUTED,
                        lw=0.8,
                        ls=style,
                        alpha=alpha,
                    )
                    limits.append(y)
            if seg.state == "provisional":
                ax.annotate(
                    "provisional limits",
                    (_x(x1), seg.mean + 3 * seg.sd),
                    xytext=(-2, 3),
                    textcoords="offset points",
                    ha="right",
                    fontsize=7,
                    color=INK_SECONDARY,
                )
    for e in series.events:
        x = _x(_naive(e.occurred_at))
        ax.axvline(
            x,
            color=INK_SECONDARY,
            lw=1.2 if e.rebaseline else 0.8,
            ls="-" if e.rebaseline else ":",
            zorder=2,
        )
        ax.annotate(
            e.kind + (" · new baseline" if e.rebaseline else ""),
            (x, 1.0),
            xycoords=("data", "axes fraction"),
            xytext=(3, -2),
            textcoords="offset points",
            rotation=90,
            va="top",
            fontsize=6.5,
            color=INK_SECONDARY,
        )
    for seg in series.segments:
        members = [p for p in pts if p.segment == seg.index and p.excluded is None]
        if members:
            ax.plot(
                [_x(_naive(p.start)) for p in members],
                [p.value for p in members],
                color=SERIES,
                lw=2,
                marker="o",
                ms=5,
                mec=SURFACE,
                mew=1.0,
                zorder=4,
            )
    warn = [p for p in pts if p.excluded is None and p.severity == "warning"]
    rej = [p for p in pts if p.excluded is None and p.severity == "rejection"]
    exc = [p for p in pts if p.excluded is not None]
    if warn:
        ax.scatter(
            [_x(_naive(p.start)) for p in warn],
            [p.value for p in warn],
            marker="^",
            s=70,
            color=WARNING,
            edgecolors=INK,
            linewidths=0.6,
            zorder=5,
        )
        handles.append(
            Line2D(
                [],
                [],
                ls="",
                marker="^",
                ms=7,
                color=WARNING,
                mec=INK,
                label="Westgard warning (1_2s)",
            )
        )
    if rej:
        ax.scatter(
            [_x(_naive(p.start)) for p in rej],
            [p.value for p in rej],
            marker="D",
            s=55,
            color=CRITICAL,
            edgecolors=SURFACE,
            linewidths=1.2,
            zorder=6,
        )
        last = rej[-1]
        ax.annotate(
            ", ".join(r for r in last.rules if r != "1_2s"),
            (_x(_naive(last.start)), last.value),
            xytext=(4, 8),
            textcoords="offset points",
            ha="right",
            fontsize=7.5,
            color=INK,
            zorder=7,
        )
        handles.append(
            Line2D([], [], ls="", marker="D", ms=6, color=CRITICAL, label="Westgard rejection")
        )
    if exc:
        ax.scatter(
            [_x(_naive(p.start)) for p in exc],
            [p.value for p in exc],
            marker="o",
            s=40,
            facecolors=SURFACE,
            edgecolors=INK_MUTED,
            linewidths=1.2,
            zorder=4,
        )
        handles.append(
            Line2D([], [], ls="", marker="o", ms=6, mfc=SURFACE, mec=INK_MUTED, label="excluded")
        )
    if series.spec_min is not None:
        ax.axhline(series.spec_min, color=INK, ls="-.", lw=1.2, zorder=3)
        limits.append(series.spec_min)
        handles.append(Line2D([], [], color=INK, ls="-.", lw=1.2, label="spec minimum"))
    if any(s.has_limits for s in series.segments):
        handles.append(Line2D([], [], color=INK_SECONDARY, lw=1.1, label="mean"))
        handles.append(Line2D([], [], color=INK_MUTED, lw=0.8, label="±1, 2, 3 SD"))
    if shaded:
        from matplotlib.patches import Patch

        handles.append(Patch(color=BASELINE_SHADE, label="baseline sessions"))
    values = [p.value for p in pts] + limits
    lo, hi = min(values), max(values)
    margin = (hi - lo) * 0.08 or abs(hi) * 0.05 or 1.0
    ax.set_ylim(lo - margin, hi + 2 * margin)
    ax.set_xlim(_x(xmin), _x(xmax))
    loc = AutoDateLocator()  # type: ignore[no-untyped-call]
    ax.xaxis.set_major_locator(loc)
    ax.xaxis.set_major_formatter(ConciseDateFormatter(loc))  # type: ignore[no-untyped-call]
    ax.set_ylabel(axis_label(series.key.metric), color=INK_SECONDARY, fontsize=9)
    fig.text(0.09, 0.96, series.key.label, fontsize=11, color=INK, ha="left", va="top")
    fig.text(
        0.09,
        0.9,
        series.current_segment.status + _trend_text(series),
        fontsize=8,
        color=INK_SECONDARY,
        ha="left",
        va="top",
    )
    if len(handles) > 1:
        ax.legend(
            handles=handles,
            loc="upper left",
            bbox_to_anchor=(1.01, 1.0),
            frameon=False,
            fontsize=7,
            labelcolor=INK_SECONDARY,
        )
    return _png(fig)


def _trend_text(series: Series) -> str:
    t = series.trend
    if t is None:
        return ""
    text = f" · trend {t.pct_per_month:+.2f} %/month over {t.n} sessions"
    if t.projected_crossing is not None:
        text += f", reaches spec about {t.projected_crossing:%Y-%m-%d}"
    return text


def power_vs_set_point(
    laser: str, points: Sequence[tuple[float, float]], lin: Linearity | None
) -> bytes:
    """Mean power against set point with the fitted line (REP-01, MET-03)."""
    fig = _figure(4.2, 3.0)
    ax = _axes(fig, (0.16, 0.17, 0.78, 0.68))
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    ax.plot(xs, ys, ls="", marker="o", ms=6, color=SERIES, mec=SURFACE, zorder=4)
    if lin is not None:
        x = [0.0, max(xs)]
        ax.plot(
            x,
            [lin.intercept_mw + lin.slope_mw_per_pct * v for v in x],
            color=INK_SECONDARY,
            lw=1.2,
            zorder=3,
        )
        sub = f"slope {lin.slope_mw_per_pct:.4g} mW/%, R² {lin.r_squared:.5f}"
    else:
        sub = "fewer than 3 set points: no line fitted"
    ax.set_xlabel("Set point (%)", color=INK_SECONDARY, fontsize=9)
    ax.set_ylabel("Power (mW)", color=INK_SECONDARY, fontsize=9)
    ax.set_xlim(left=0)
    ax.set_ylim(bottom=0)
    fig.text(
        0.16, 0.97, f"Laser {laser}: power against set point", fontsize=10, color=INK, va="top"
    )
    fig.text(0.16, 0.9, sub, fontsize=7.5, color=INK_SECONDARY, va="top")
    return _png(fig)


def stability(
    laser: str, seconds: Sequence[float], power_mw: Sequence[float], drift: float | None
) -> bytes:
    """Power over a capture (MET-04)."""
    fig = _figure(4.2, 3.0)
    ax = _axes(fig, (0.2, 0.17, 0.74, 0.68))
    ax.plot(seconds, power_mw, color=SERIES, lw=1.2, drawstyle="steps-post", zorder=4)
    mean = sum(power_mw) / len(power_mw)
    ax.axhline(mean, color=INK_SECONDARY, lw=0.9, ls="--", zorder=3)
    ax.set_xlabel("Time from start (s)", color=INK_SECONDARY, fontsize=9)
    ax.set_ylabel("Power (mW)", color=INK_SECONDARY, fontsize=9)
    ax.ticklabel_format(axis="y", useOffset=False)
    fig.text(
        0.2, 0.97, f"Laser {laser}: power during the capture", fontsize=10, color=INK, va="top"
    )
    sub = "dashed: mean" + ("" if drift is None else f"; drift {drift:+.3f} %/min")
    fig.text(0.2, 0.9, sub, fontsize=7.5, color=INK_SECONDARY, va="top")
    return _png(fig)
