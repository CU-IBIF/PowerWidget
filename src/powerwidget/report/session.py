"""The session report: one measurement session on one instrument (REP-01, REP-06, REP-07).

Contents: the overall status and why; session, method, and power-meter
metadata; a summary table with one row per laser and set point (power, % of
spec, % of nominal, % of baseline, stability, linearity, status); power
against set point where several set points were measured; the power during
each capture; warnings; exclusions; and provenance.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime

from powerwidget.__about__ import __version__
from powerwidget.metrics.power import METRIC_VERSION, Linearity, _seconds
from powerwidget.profiles import Profile
from powerwidget.report import document as doc
from powerwidget.report.figures import power_vs_set_point, stability
from powerwidget.settings import Branding, Config
from powerwidget.status import LaserStatus, overall, session_status
from powerwidget.tracking.control import Series, all_series
from powerwidget.tracking.store import Database, MetricValue, SessionRow, utc_now


def fmt(v: float | None, digits: int = 4) -> str:
    """A number for a table, or an en dash."""
    return "–" if v is None else f"{v:.{digits}g}"


def when(t: datetime, tz: str | None) -> str:
    """A time as shown on reports, in the instrument's zone when known."""
    if t.tzinfo is None:
        return t.strftime("%Y-%m-%d %H:%M:%S") + " (local time; zone not set)"
    if tz:
        from powerwidget.io.values import zone

        return t.astimezone(zone(tz)).strftime("%Y-%m-%d %H:%M:%S %Z")
    return t.strftime("%Y-%m-%d %H:%M:%S UTC")


def branding(cfg: Config) -> doc.Branding:
    """Report branding from the settings (REP-09)."""
    b: Branding = cfg.settings.branding
    return doc.Branding(facility=b.facility, logo=b.logo, footer=b.footer)


def pct_of_baseline(
    series: Sequence[Series], session_id: int, laser: str, sp: float | None
) -> float | None:
    """Power as % of its segment's baseline mean (MET-02 c), when limits exist."""
    for s in series:
        k = s.key
        if k.metric == "power_mw" and k.laser == laser and k.set_point == sp:
            p = s.point(session_id)
            if p is None:
                return None
            seg = s.segments[p.segment]
            return 100.0 * p.value / seg.mean if seg.has_limits and seg.mean else None
    return None


def build_session_report(
    db: Database,
    cfg: Config,
    session_id: int,
    *,
    series: Sequence[Series] | None = None,
    now: datetime | None = None,
) -> tuple[doc.Report, list[LaserStatus]]:
    """Build the report model of a session and return it with the laser statuses."""
    s: SessionRow = db.session(session_id)
    profile: Profile = cfg.profile(s.instrument)
    series = list(series) if series is not None else all_series(db, profile)
    statuses = session_status(db, profile, s, series)
    status_of = {st.laser: st for st in statuses}
    metrics: dict[tuple[str, float | None], dict[str, MetricValue]] = defaultdict(dict)
    for m in db.metrics(session_id):
        metrics[(m.laser, m.set_point)][m.metric] = m
    excluded_session = db.exclusions().get((session_id, None))
    blocks: list[doc.Block] = []
    if excluded_session:
        blocks.append(
            doc.StatusLine(doc.Status.NOT_EVALUATED, f"Session excluded: {excluded_session}")
        )

    # Status per laser, then measurements per laser and set point.
    status_rows = []
    rows = []
    for laser in profile.lasers:
        info = s.lasers.get(laser.id, {"measured": False, "expected": False})
        st = status_of[laser.id]
        status_rows.append(
            (laser.id, f"{laser.wavelength_nm:g}", st.status.value, "; ".join(st.reasons))
        )
        keys = sorted(
            (k for k in metrics if k[0] == laser.id and "power_mw" in metrics[k]),
            key=lambda k: (k[1] is None, k[1] or 0.0),
        )
        r2 = metrics.get((laser.id, None), {}).get("lin_r2")
        for k in keys:
            mv = metrics[k]

            def val(name: str, digits: int = 4, mv: dict[str, MetricValue] = mv) -> str:
                return fmt(mv[name].value if name in mv else None, digits)

            rows.append(
                (
                    laser.id,
                    "–" if k[1] is None else f"{k[1]:g}",
                    f"{mv['power_mw'].value:.5g}",
                    val("pct_of_spec"),
                    val("pct_of_nominal"),
                    fmt(pct_of_baseline(series, session_id, laser.id, k[1])),
                    val("cv_pct", 3),
                    val("drift_pct_per_min", 3),
                    fmt(r2.value if r2 else None, 5),
                    str(mv["power_mw"].n),
                )
            )
        if not keys and info["expected"]:
            rows.append((laser.id, "–", "not measured", "–", "–", "–", "–", "–", "–", "0"))
    blocks += [
        doc.Heading("Status"),
        doc.Table(
            header=("Laser", "nm", "Status", "Reason"),
            rows=tuple(status_rows),
            numeric=frozenset({1}),
            status_column=2,
        ),
        doc.Heading("Power"),
        doc.Table(
            header=(
                "Laser",
                "Set point %",
                "Power mW",
                "% of spec",
                "% of nominal",
                "% of baseline",
                "CV %",
                "Drift %/min",
                "Lin. R²",
                "n",
            ),
            rows=tuple(rows),
            numeric=frozenset(range(1, 10)),
            caption="Power: mean of the readings used. % of baseline: of the current baseline "
            "mean (MET-02). CV and drift: over the capture (MET-04). Set point – : not recorded "
            "in the file or the method.",
        ),
    ]

    # Session and method metadata.
    meta = db.metadata(session_id)
    kv = [
        ("Instrument", f"{profile.name} [{profile.id}]"),
        ("Session", f"{session_id}: {when(s.start, s.timezone)} – {when(s.end, s.timezone)}"),
        ("Measurement plane", s.plane),
    ]
    if s.method_id:
        kv.append(
            (
                "Method",
                f"{s.method_id} rev {s.method_revision} ({(s.method_sha256 or '')[:12]}), "
                f"{s.method_status}",
            )
        )
    else:
        kv.append(("Method", "none (set points and meter settings not checked)"))
    for fld, (v, origin, who) in meta.items():
        label = fld.replace("_", " ").capitalize()
        kv.append((label, f"{v} ({origin}{', entered by ' + who if origin == 'user' else ''})"))
    blocks += [doc.Heading("Session"), doc.KeyValues(tuple(kv))]

    # Figures: power against set point, and the power during each capture.
    captures = db.captures(session_id)
    figs: list[doc.Block] = []
    for laser in profile.lasers:
        pts = sorted(
            (k[1], metrics[k]["power_mw"].value)
            for k in metrics
            if k[0] == laser.id and k[1] is not None and k[1] > 0 and "power_mw" in metrics[k]
        )
        if len(pts) >= 2:
            lm = metrics.get((laser.id, None), {})
            fit = None
            if "lin_slope" in lm:
                fit = Linearity(
                    len(pts),
                    lm["lin_slope"].value,
                    lm["lin_intercept"].value,
                    lm["lin_r2"].value,
                    lm["lin_max_dev_pct"].value,
                )
            figs.append(
                doc.Figure(
                    power_vs_set_point(laser.id, pts, fit),
                    f"Laser {laser.id}: power against set point",
                    0.55,
                )
            )
        for c in captures:
            readings = [r for r in c.readings if r.laser == laser.id]
            if len(readings) < 3:
                continue
            secs = _seconds(readings)
            if any(x is None for x in secs):
                continue
            sp = readings[0].set_point
            if sp is None:  # then the metrics are stored under the method's set point, if any
                known = s.lasers.get(laser.id, {}).get("set_points", [])
                sp = known[0] if len(known) == 1 else None
            drift_m = metrics.get((laser.id, sp), {}).get("drift_pct_per_min")
            figs.append(
                doc.Figure(
                    stability(
                        laser.id,
                        [float(x or 0.0) for x in secs],
                        [r.power_mw for r in readings],
                        drift_m.value if drift_m else None,
                    ),
                    f"Laser {laser.id}: power during {c.source.name}",
                    0.55,
                )
            )
    if figs:
        blocks += [doc.PageBreak(), doc.Heading("Figures"), *figs]

    # Warnings and exclusions.
    if s.warnings:
        blocks += [
            doc.Heading("Warnings"),
            doc.Table(("Warning",), tuple((w,) for w in s.warnings)),
        ]
    hist = db.exclusion_history(session_id)
    if hist:
        blocks += [
            doc.Heading("Exclusions"),
            doc.Table(
                ("Action", "Laser", "Reason", "By", "When (UTC)"),
                tuple(
                    (
                        h["action"],
                        h["laser"] or "all",
                        h["reason"],
                        h["entered_by"],
                        h["entered_at"],
                    )
                    for h in hist
                ),
            ),
        ]

    # Provenance (REP-06, QA-03, QA-04).
    comp = db.computations(session_id)[-1]
    files = db.session_files(session_id)
    mappings = sorted({(c.mapping_id, c.mapping_version, c.mapping_sha256) for c in captures})
    prov = [
        ("Software", f"PowerWidget {__version__}; metric version {METRIC_VERSION}"),
        (
            "Computed",
            f"computation {comp['id']} by {comp['computed_by']} at {comp['computed_at']} "
            f"({comp['reason']})",
        ),
        ("Profile", f"{profile.id} v{profile.version}, SHA-256 {s.profile_sha256}"),
        (
            "Method",
            f"{s.method_id or '-'} rev {s.method_revision or '-'}, "
            f"SHA-256 {s.method_sha256 or '-'}",
        ),
        ("Mappings", "; ".join(f"{m} v{v}, SHA-256 {h}" for m, v, h in mappings)),
        ("Analysis settings", f"{comp['settings_json']}, SHA-256 {s.settings_sha256}"),
        (
            "Report generated",
            f"{(now or utc_now()):%Y-%m-%d %H:%M UTC} by {db.actor} on {db.host}",
        ),
    ]
    blocks += [
        doc.Heading("Provenance"),
        doc.KeyValues(tuple(prov)),
        doc.Table(
            ("File", "SHA-256", "Size", "Ingested by", "Archived copy"),
            tuple(
                (f.name, f.sha256, str(f.size), f.ingested_by, f.archived_path or "-")
                for f in files
            ),
            numeric=frozenset({2}),
            caption="Source files (QA-04)",
        ),
    ]
    status = doc.Status.NOT_EVALUATED if excluded_session else overall(statuses)
    lead = [doc.StatusLine(status, _status_text(statuses))] if not excluded_session else []
    report = doc.Report(
        title=f"Laser power session report — {profile.name}",
        subtitle=f"Session {session_id}, {when(s.start, s.timezone)}",
        status=status,
        generated_utc=now or utc_now(),
        blocks=tuple(lead + blocks),
        branding=branding(cfg),
    )
    return report, statuses


def _status_text(statuses: Sequence[LaserStatus]) -> str:
    bad = [s for s in statuses if s.status in (doc.Status.FAIL, doc.Status.WARNING)]
    if bad:
        return "; ".join(
            f"{s.laser}: {s.status.value.lower()} ({'; '.join(s.reasons)})" for s in bad
        )
    if any(s.status is doc.Status.PASS for s in statuses):
        return "All evaluated lasers passed their spec and control checks."
    return "Nothing evaluated yet: no spec limits and no control limits established."


def session_json(db: Database, cfg: Config, session_id: int) -> str:
    """The session's results as JSON, next to the report."""
    s = db.session(session_id)
    return json.dumps(
        {
            "session": session_id,
            "instrument": s.instrument,
            "start": s.start.isoformat(),
            "metrics": [
                m.__dict__ | {"start": m.start.isoformat()} for m in db.metrics(session_id)
            ],
            "warnings": list(s.warnings),
        },
        indent=2,
    )
