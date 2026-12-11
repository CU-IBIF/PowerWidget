"""Printable method sheet for data collection days (REP-10).

One self-contained HTML file: the method (equipment, meter settings, Zen
experiment, steps, per-laser set points) and a blank record table to fill in
by hand. It names the method revision and SHA-256, so a printed sheet can be
matched to the sessions measured with it. Print from any browser; the page
is laid out for A4 and US Letter.
"""

from __future__ import annotations

from datetime import UTC, datetime
from html import escape

from powerwidget.__about__ import __version__
from powerwidget.methods import Method
from powerwidget.profiles import Profile

_CSS = """
@page { size: auto; margin: 14mm 12mm; }
body { font: 10.5pt/1.35 "Segoe UI", Arial, sans-serif; color: #111; margin: 0 auto; max-width: 190mm; }
h1 { font-size: 16pt; margin: 0 0 2pt; }
h2 { font-size: 11.5pt; margin: 12pt 0 4pt; border-bottom: 1px solid #555; padding-bottom: 1pt; }
.meta { color: #333; font-size: 9.5pt; }
.draft { display: inline-block; border: 2px solid #111; padding: 1pt 6pt; font-weight: 700; letter-spacing: .08em; margin-left: 6pt; }
table { border-collapse: collapse; width: 100%; margin: 2pt 0 4pt; }
th, td { border: 1px solid #444; padding: 3pt 5pt; text-align: left; vertical-align: top; }
th { background: #eee; font-weight: 600; }
table.kv th { width: 34%; }
table.record td { height: 22pt; }
.pending { font-style: italic; color: #444; }
ol li { margin-bottom: 3pt; }
.sign td { height: 26pt; }
footer { margin-top: 12pt; font-size: 8.5pt; color: #444; border-top: 1px solid #999; padding-top: 3pt; word-break: break-all; }
@media print { h2 { break-after: avoid; } table { break-inside: auto; } tr { break-inside: avoid; } .no-print { display: none; } }
"""

PENDING = '<span class="pending">to be filled from the ZEN export</span>'


def _v(value: object, pending: str = '<span class="pending">not yet specified</span>') -> str:
    if value is None or value == "":
        return pending
    if isinstance(value, float):
        return escape(f"{value:g}")
    return escape(str(value))


def _kv(rows: list[tuple[str, str]]) -> str:
    body = "".join(f"<tr><th>{escape(k)}</th><td>{v}</td></tr>" for k, v in rows)
    return f'<table class="kv">{body}</table>'


def render_method_sheet(
    method: Method, profile: Profile | None = None, *, now: datetime | None = None
) -> str:
    """Return the method sheet as a self-contained HTML document."""
    now = now or datetime.now(UTC)
    instrument = profile.name if profile else method.instrument
    draft = '<span class="draft">DRAFT</span>' if method.status == "draft" else ""
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        f"<title>{escape(method.title)}: method sheet</title>",
        f"<style>{_CSS}</style></head><body>",
        f"<h1>{escape(method.title)}{draft}</h1>",
        f'<div class="meta">Instrument: <b>{escape(instrument)}</b> ({escape(method.instrument)}) · '
        f"Method <b>{escape(method.id)}</b>, revision <b>{method.revision}</b> ({escape(method.status)}) · "
        f"Effective from {_v(method.effective_from.isoformat() if method.effective_from else None)} · "
        f"Approval: {_v(method.approved_by, 'not yet approved')}</div>",
    ]
    if method.purpose:
        parts.append(f"<h2>Purpose</h2><p>{escape(method.purpose)}</p>")

    parts.append("<h2>Equipment and settings</h2>")
    parts.append(
        _kv(
            [
                ("Power meter console", _v(method.console)),
                ("Sensor", f"{_v(method.sensor_model)}, serial {_v(method.sensor_serial)}"),
                ("Meter wavelength", "Set to each laser line (see the laser table)"),
                ("Range mode", _v(method.meter.range_mode)),
                (
                    "Attenuation",
                    _v(
                        None
                        if method.meter.attenuation_db is None
                        else f"{method.meter.attenuation_db:g} dB"
                    ),
                ),
                ("Power unit", _v(method.meter.unit)),
                (
                    "Sample interval",
                    _v(
                        None
                        if method.meter.sample_interval_ms is None
                        else f"{method.meter.sample_interval_ms:g} ms"
                    ),
                ),
                (
                    "Capture per laser",
                    _v(None if method.duration_s is None else f"{method.duration_s:g} s")
                    + (
                        ""
                        if method.min_samples is None
                        else f" (at least {method.min_samples} samples)"
                    ),
                ),
                ("Warm-up excluded from metrics", f"{method.warmup_s:g} s"),
                ("Measurement plane", _v(method.measurement_plane)),
            ]
        )
    )
    parts.append("<h2>ZEN experiment</h2>")
    parts.append(
        _kv(
            [
                ("Software", _v(method.zen.get("software"))),
                ("Experiment", _v(method.zen.get("experiment"), PENDING)),
                ("Export file", _v(method.zen.get("export_file"), PENDING)),
                ("Note", _v(method.zen.get("note"), "")),
            ]
        )
    )

    if method.steps:
        parts.append("<h2>Procedure</h2><ol>")
        parts.extend(f"<li>{escape(s)}</li>" for s in method.steps)
        parts.append("</ol>")

    parts.append(
        "<h2>Lasers</h2><table><tr><th>Laser</th><th>Line (nm)</th><th>Meter λ (nm)</th><th>ZEN set point (%)</th><th>Other ZEN settings</th></tr>"
    )
    for step in method.lasers:
        nominal = None
        if profile is not None:
            try:
                nominal = profile.laser(step.laser).wavelength_nm
            except KeyError:
                nominal = None
        zs = (
            "; ".join(f"{escape(k)}: {escape(v)}" for k, v in step.zen_settings.items()) or PENDING
        )
        note = f"<br><small>{escape(step.note)}</small>" if step.note else ""
        parts.append(
            f"<tr><td>{escape(step.laser)}{note}</td><td>{_v(nominal, '')}</td><td>{_v(step.meter_wavelength_nm)}</td>"
            f"<td>{_v(step.set_point_pct, PENDING)}</td><td>{zs}</td></tr>"
        )
    parts.append("</table>")

    parts.append("<h2>Record (fill in on the day)</h2>")
    parts.append(_kv([("Date", ""), ("Operator", ""), ("Sensor serial on the sensor head", "")]))
    head = "".join(f"<th>{escape(c)}</th>" for c in method.record_columns)
    rows = []
    for step in method.lasers:
        cells = [
            f"<td>{escape(step.laser)}</td>" if c.lower() == "laser" else "<td></td>"
            for c in method.record_columns
        ]
        rows.append("<tr>" + "".join(cells) + "</tr>")
    parts.append(f'<table class="record"><tr>{head}</tr>{"".join(rows)}</table>')
    parts.append(
        '<table class="sign"><tr><th>Deviations from the method</th></tr><tr><td></td></tr></table>'
    )
    parts.append(
        '<table class="sign"><tr><th style="width:50%">Signature (operator)</th><th>Reviewed by / date</th></tr><tr><td></td><td></td></tr></table>'
    )

    if method.open_items:
        parts.append("<h2>Open items in this method</h2><ul>")
        parts.extend(f"<li>{escape(s)}</li>" for s in method.open_items)
        parts.append("</ul>")

    parts.append(
        f"<footer>Method {escape(method.id)} revision {method.revision} · SHA-256 {method.sha256} · "
        f"source {escape(method.source)} · printed {now.strftime('%Y-%m-%d %H:%M UTC')} by PowerWidget {escape(__version__)}</footer>"
    )
    parts.append("</body></html>")
    return "\n".join(parts) + "\n"
