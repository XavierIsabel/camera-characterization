"""Render a completed run as a single self-contained HTML page.

No external requests: styles, scripts and every chart are inline, so the file
can be archived, emailed or opened offline years later and still be the report.

Layout follows the design's principle of showing the decomposition and never the
conclusion. The reasoning views come before the metric tables, because the
question a reader arrives with is "where is this camera limited", not "what is
its DSNU"; the tables are there to be consulted once the charts have raised a
question.
"""

from __future__ import annotations

import html
import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from camchar.report import plots
from camchar.report.explanations import EXPLANATIONS, GROUPS, explanation_for
from camchar.report.primer import write_primer
from camchar.report.styles import PAGE_CSS, PAGE_JS


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _fmt_estimate(payload: dict[str, Any]) -> str:
    """``value +/- u unit`` with sensible significant figures."""
    value, u, unit = payload.get("value"), payload.get("u"), payload.get("unit") or ""
    if value is None:
        return "-"
    if u is None or u == 0:
        return f"{plots._fmt(value)} {unit}".strip()
    return f"{plots._fmt(value)} &plusmn; {plots._fmt(u)} {unit}".strip()


def _status_chip(payload: dict[str, Any]) -> str:
    status = payload.get("status", "OK")
    label = {
        "OK": "ok",
        "DEGRADED": "degraded",
        "NOT_MEASURED": "not measured",
        "INVALID": "invalid",
    }.get(status, status.lower())
    return f'<span class="chip chip-{status.lower()}">{_esc(label)}</span>'


def _budget_rows(payload: dict[str, Any]) -> str:
    budget = payload.get("budget") or []
    if not budget:
        return "<p class='muted'>No uncertainty terms recorded.</p>"
    rows = []
    for term in budget:
        share = term.get("variance_fraction", 0.0) * 100.0
        kind = "statistical" if term.get("kind") == "A" else "systematic"
        rows.append(
            f"<tr><td>{_esc(term['name'])}</td>"
            f"<td class='num'>{share:.0f}%</td>"
            f"<td class='kind'>{kind}</td>"
            f"<td class='note'>{_esc(term.get('note', ''))}</td></tr>"
        )
    return (
        "<table class='budget'><thead><tr><th>contribution</th>"
        "<th class='num'>share of variance</th><th>type</th><th>note</th>"
        f"</tr></thead><tbody>{''.join(rows)}</tbody></table>"
    )


def _metric_row(name: str, payload: dict[str, Any]) -> str:
    explanation = explanation_for(name)
    title = explanation.title if explanation else name.replace("_", " ")
    note = (payload.get("meta") or {}).get("note", "")

    detail_sections = []
    if explanation:
        detail_sections.append(
            f"<div class='detail-block'><h4>What this is</h4><p>{_esc(explanation.what)}</p></div>"
            f"<div class='detail-block'><h4>How it was measured</h4><p>{_esc(explanation.how)}</p></div>"
            f"<div class='detail-block'><h4>Where its error comes from</h4>"
            f"<p>{_esc(explanation.error)}</p>{_budget_rows(payload)}</div>"
            f"<div class='detail-block'><h4>How to read it</h4><p>{_esc(explanation.read)}</p></div>"
        )
    else:
        detail_sections.append(
            f"<div class='detail-block'><h4>Uncertainty</h4>{_budget_rows(payload)}</div>"
        )
    if note:
        detail_sections.append(f"<div class='detail-block'><h4>Note</h4><p>{_esc(note)}</p></div>")
    if payload.get("reason"):
        detail_sections.append(
            f"<div class='detail-block reason'><h4>Why this status</h4>"
            f"<p>{_esc(payload['reason'])}</p></div>"
        )

    # A relative uncertainty is only meaningful on a ratio-scale quantity that
    # is comfortably away from zero. It is nonsense as a percentage of a
    # decibel figure (already logarithmic), and it explodes uninformatively on
    # a quantity like linearity error whose ideal value *is* zero.
    relative = payload.get("relative_u")
    unit = (payload.get("unit") or "").lower()
    show_relative = relative is not None and 0 < relative < 0.5 and unit not in {"db", "", "x", "%"}
    relative_html = (
        f"<span class='rel'>&plusmn;{relative * 100:.2g}%</span>" if show_relative else ""
    )

    return f"""<details class="metric" id="m-{_esc(name)}">
  <summary>
    <span class="metric-name">{_esc(title)}</span>
    <span class="metric-value">{_fmt_estimate(payload)} {relative_html}</span>
    {_status_chip(payload)}
  </summary>
  <div class="metric-detail">{"".join(detail_sections)}</div>
</details>"""


def _metric_groups(metrics: dict[str, dict[str, Any]]) -> str:
    sections = []
    claimed: set[str] = set()
    for key, title, blurb in GROUPS:
        names = [
            name
            for name in metrics
            if (explanation_for(name).group if explanation_for(name) else None) == key
        ]
        if not names:
            continue
        claimed.update(names)
        order = list(EXPLANATIONS)
        names.sort(key=lambda n: order.index(n) if n in order else 999)
        rows = "".join(_metric_row(n, metrics[n]) for n in names)
        sections.append(
            f"<section class='metric-group'><h3>{_esc(title)}</h3>"
            f"<p class='group-blurb'>{_esc(blurb)}</p>{rows}</section>"
        )

    remainder = sorted(set(metrics) - claimed)
    if remainder:
        rows = "".join(_metric_row(n, metrics[n]) for n in remainder)
        sections.append(
            "<section class='metric-group'><h3>Supporting quantities</h3>"
            "<p class='group-blurb'>Intermediate values and diagnostics, kept so "
            "the headline figures can be checked.</p>"
            f"<details class='metric-more'><summary>Show {len(remainder)} more</summary>{rows}</details></section>"
        )
    return "".join(sections)


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------


def _chart_noise_budget(figures: dict[str, Any], metrics: dict[str, Any]) -> str:
    budget = figures.get("noise_budget")
    if not budget:
        return ""
    signal = budget["signal_e"]
    components = budget["components"]
    # Variances add linearly; RMS values do not. Stacking variance shares is the
    # arithmetically honest version of "which term dominates here".
    shares = {
        "read noise": np.square(components["read"]),
        "shot noise (physics)": np.square(components["shot"]),
        "dark current": np.square(components["dark"]),
        "PRNU (frozen)": np.square(components["photo_fpn"]),
        "DSNU (frozen)": np.square(components["dark_fpn"]),
    }
    annotations = []
    for key, label in (
        ("read_shot_crossover_e", "read = shot"),
        ("shot_fpn_crossover_e", "shot = PRNU"),
    ):
        value = (metrics.get(key) or {}).get("value")
        if value and math.isfinite(value) and min(signal) < value < max(signal):
            annotations.append((value, label))

    return plots.stacked_share_chart(
        "noise-budget",
        "Noise budget: which term owns each signal level",
        signal,
        shares,
        plots.Axis("signal (electrons)", log=True, unit="e-"),
        caption=(
            "Share of total noise <em>variance</em>, not RMS &mdash; noise terms add in "
            "quadrature, so only variances stack honestly. The widest band at your "
            "working signal level is what limits you. The two frozen terms, PRNU and "
            "DSNU, are the ones frame averaging cannot touch."
        ),
        annotations=annotations,
    )


def _chart_snr(figures: dict[str, Any]) -> str:
    budget = figures.get("noise_budget")
    if not budget:
        return ""
    signal = budget["signal_e"]
    series = [
        plots.Series("measured camera", signal, budget["snr"], slot=0),
        plots.Series(
            "shot-noise limit (physics)", signal, budget["snr_shot_limited"], slot=1, dashed=True
        ),
        plots.Series("with flat-field correction", signal, budget["snr_flat_fielded"], slot=2),
    ]
    return plots.line_chart(
        "snr-curve",
        "Signal-to-noise against signal level",
        series,
        plots.Axis("signal (electrons)", log=True, unit="e-"),
        plots.Axis("SNR", log=True),
        caption=(
            "Where the measured curve meets the dashed physics limit, the camera is "
            "as good as any camera could be and no upgrade changes the answer. Where "
            "it falls away, something in the hardware is responsible. The third curve "
            "shows what flat-fielding recovers at the bright end."
        ),
    )


def _chart_ptc(figures: dict[str, Any]) -> str:
    curve = figures.get("ptc_curve")
    if not curve:
        return ""
    signal = curve["signal_dn"]
    variance = curve["photo_variance_dn2"]
    fit_mask = curve.get("fit_mask") or [True] * len(signal)

    # Rungs on the saturated plateau all sit at the same signal, and their
    # photo variance is a near-zero difference of two collapsed variances --
    # noise, not measurement. Plotting them stacks a column at the right edge
    # and drags the log axis down several empty decades. They are dropped; the
    # dashed saturation rule already marks where the response ends.
    plateau = max(signal) if signal else 0.0
    keep = [
        index for index, value in enumerate(signal) if not (plateau > 0 and value >= 0.99 * plateau)
    ]

    fitted_x = [signal[i] for i in keep if fit_mask[i]]
    fitted_y = [variance[i] for i in keep if fit_mask[i]]
    other_x = [signal[i] for i in keep if not fit_mask[i]]
    other_y = [variance[i] for i in keep if not fit_mask[i]]

    series = [
        plots.Series("used in the gain fit", fitted_x, fitted_y, slot=0, marker=True, width=0),
        plots.Series("above the fit ceiling", other_x, other_y, slot=3, marker=True, width=0),
    ]
    return plots.line_chart(
        "ptc",
        "Photon transfer: variance against signal",
        series,
        plots.Axis("signal (counts)", log=True, unit="DN"),
        plots.Axis("temporal variance (counts\u00b2)", log=True),
        annotations=[(curve["saturation_signal_dn"], "saturation")],
        caption=(
            "Photon arrival is random, so in electrons the variance equals the mean. "
            "The slope of this line is therefore the conversion between counts and "
            "electrons &mdash; the light's own shot noise is the ruler, and no "
            "calibrated source is involved. Points turn over at saturation, where "
            "the pixel stops accepting charge."
        ),
    )


def _chart_regime_map(figures: dict[str, Any]) -> str:
    regime = figures.get("regime_map")
    if not regime:
        return ""
    pretty = {
        "read": "read-noise limited",
        "shot": "shot-noise limited (physics)",
        "dark": "dark-current limited",
        "photo_fpn": "PRNU limited",
        "dark_fpn": "DSNU limited",
        "saturated": "saturated",
    }
    names = [pretty.get(n, n) for n in regime["regime_names"]]
    return plots.categorical_heatmap(
        "regime-map",
        "Operating plane: what limits you, where",
        regime["exposures_s"],
        regime["photon_rates_e_per_s"],
        regime["regime_index"],
        names,
        plots.Axis("exposure (s)", log=True, unit="s"),
        plots.Axis("illumination (electrons/s)", log=True),
        caption=(
            "Each cell is coloured by whichever noise term is largest there. The "
            "shot-noise region is where the camera is at the physics limit; every "
            "other colour marks a region where the hardware, not the light, is the "
            "constraint. Find where you operate and read off what is in your way."
        ),
    )


def _chart_counterfactuals(figures: dict[str, Any]) -> str:
    data = figures.get("counterfactuals")
    if not data:
        return ""
    signal = data["signal_e"]
    series = [
        plots.Series(variant["name"], signal, variant["gain_ratio"], slot=index, dashed=True)
        for index, variant in enumerate(data["variants"])
    ]

    rows = "".join(
        f"<li><span class='swatch' style='--swatch:{plots.SERIES[i % 8]}'></span>"
        f"<div><strong>{_esc(v['name'])}</strong> &mdash; {_esc(v['description'])} "
        f"<em>Best case anywhere in range: &times;{v['max_gain']:.2f} at "
        f"{plots._fmt(v['signal_at_max_gain_e'])} e-.</em></div></li>"
        for i, v in enumerate(data["variants"])
    )

    chart = plots.line_chart(
        "counterfactuals",
        "What each hypothetical improvement would change",
        series,
        plots.Axis("signal (electrons)", log=True, unit="e-"),
        plots.Axis("SNR relative to this camera"),
        # The baseline is a reference, not a category, so it takes the muted
        # rule treatment rather than a categorical hue -- a series colour here
        # would imply it is one of the things being compared.
        reference_y=(1.0, "this camera, unchanged"),
        caption=(
            "Each dashed curve is this camera with one property improved and "
            "everything else held fixed. A curve sitting on 1.0 means that change "
            "would do nothing at that signal level. Nothing here is ranked or "
            "recommended &mdash; which improvement matters depends on where you work, "
            "and only you know that."
        ),
    )
    return chart + f"<ul class='counterfactual-notes'>{rows}</ul>"


def _chart_allan(figures: dict[str, Any]) -> str:
    allan = figures.get("allan")
    if not allan:
        return ""
    series = [
        plots.Series("Allan deviation", allan["tau_s"], allan["deviation"], slot=0, marker=False)
    ]
    return plots.line_chart(
        "allan",
        "How long averaging keeps paying",
        series,
        plots.Axis("averaging time (s)", log=True, unit="s"),
        plots.Axis(f"Allan deviation ({allan.get('unit', 'DN')})", log=True),
        annotations=[(allan["optimal_tau_s"], "optimum")],
        caption=(
            "Falling with a &minus;&frac12; slope means averaging is working as pure "
            "noise reduction. The minimum is the longest averaging time that still "
            "helps; beyond it the camera's drift is accumulating faster than the "
            "noise is falling, and averaging longer makes the measurement worse."
        ),
    )


def _chart_spectrogram(figures: dict[str, Any]) -> str:
    horizontal = figures.get("spectrogram_horizontal")
    vertical = figures.get("spectrogram_vertical")
    if not horizontal:
        return ""
    series = [
        plots.Series(
            "along rows (finds column structure)",
            horizontal["frequency"][1:],
            horizontal["power_dn2"][1:],
            slot=0,
        )
    ]
    if vertical:
        series.append(
            plots.Series(
                "along columns (finds row structure)",
                vertical["frequency"][1:],
                vertical["power_dn2"][1:],
                slot=1,
            )
        )
    return plots.line_chart(
        "spectrogram",
        "Fixed-pattern noise by spatial frequency",
        series,
        plots.Axis("spatial frequency (cycles/pixel)", log=True),
        plots.Axis("power (counts\u00b2)", log=True),
        caption=(
            "A flat spectrum is genuine pixel-to-pixel variation &mdash; a property "
            "of the silicon, and irreducible. Peaks are structure with a cause: "
            "column-amplifier mismatch, readout timing, or interference coupling in "
            "from a supply or transfer clock. Structure has a fix; flatness does not."
        ),
    )


def _headroom_bars(figures: dict[str, Any]) -> str:
    bars = figures.get("headroom")
    if not bars:
        return ""
    return plots.bar_chart(
        "headroom",
        "Headroom: where the camera has slack, and where it is pinned",
        [b["name"] for b in bars],
        [b["value"] for b in bars],
        notes=[b.get("note", "") for b in bars],
        units=[b.get("unit", "") for b in bars],
    )


def _illumination_map(figures: dict[str, Any]) -> str:
    surface = figures.get("illumination_surface")
    if not surface:
        return ""
    data = np.asarray(surface["surface"], dtype=float)
    return plots.image_map(
        "illumination",
        "Lamp profile removed before computing PRNU",
        data,
        caption=(
            f"Peak-to-peak {surface['peak_to_peak_pct']:.1f}% across the frame. This "
            "smooth surface was fitted and divided out so that the lamp's own "
            "unevenness is not counted as pixel-to-pixel sensitivity variation. It "
            "is shown so the separation can be judged rather than trusted &mdash; "
            "any genuinely smooth sensor shading was removed along with it."
        ),
    )


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------


def _header(manifest: dict[str, Any], figures: dict[str, Any]) -> str:
    capabilities = manifest["capabilities"]
    bench = manifest["bench"]
    provenance = manifest["provenance"]
    classes = capabilities["pixel_classes"]

    facts = [
        ("Camera", f"{capabilities['model']} &middot; {capabilities['driver']}"),
        ("Serial", capabilities["serial"]),
        (
            "Sensor",
            (
                f"{capabilities['resolution'][0]} &times; {capabilities['resolution'][1]}, "
                f"{capabilities['bit_depth']}-bit"
            ),
        ),
        ("Pixel classes", f"{classes['kind']} ({classes['n_classes']})"),
        (
            "Source",
            f"{bench['source']}"
            + (f", {bench['wavelength_nm']:.0f} nm" if bench.get("wavelength_nm") else "")
            + (
                f" &plusmn; {bench['source_fwhm_nm']:.0f} nm FWHM"
                if bench.get("source_fwhm_nm")
                else ""
            ),
        ),
        ("Run", provenance["run_id"]),
        ("Started", provenance["started_utc"]),
        (
            "Tool",
            f"camchar {provenance['camchar_version']}"
            + (f" &middot; {provenance['git_commit']}" if provenance.get("git_commit") else ""),
        ),
    ]
    items = "".join(f"<div><dt>{_esc(label)}</dt><dd>{value}</dd></div>" for label, value in facts)
    return f"<dl class='identity'>{items}</dl>"


def _warnings(manifest: dict[str, Any]) -> str:
    issues = list(manifest.get("bench_warnings") or [])
    issues += [n for n in (manifest["capabilities"].get("notes") or [])]
    skipped = manifest.get("blocks_skipped") or {}
    if not issues and not skipped:
        return ""
    items = "".join(f"<li>{_esc(text)}</li>" for text in issues)
    items += "".join(
        f"<li><strong>{_esc(block)} not run.</strong> {_esc(reason)}</li>"
        for block, reason in skipped.items()
    )
    return (
        "<section class='caveats'><h3>What this run could not establish</h3>"
        f"<ul>{items}</ul></section>"
    )


def _gates(manifest: dict[str, Any]) -> str:
    gates = manifest.get("gates") or []
    if not gates:
        return ""
    rows = "".join(
        f"<tr class='{'pass' if g['passed'] else ('fail' if g.get('fatal') else 'warn')}'>"
        f"<td>{_esc(g['name'])}</td>"
        f"<td>{'pass' if g['passed'] else ('FAIL' if g.get('fatal') else 'warn')}</td>"
        f"<td>{_esc(g['detail'])}</td></tr>"
        for g in gates
    )
    return (
        "<table class='gates'><thead><tr><th>check</th><th>result</th>"
        f"<th>what it means</th></tr></thead><tbody>{rows}</tbody></table>"
    )


def _operating_panel(figures: dict[str, Any]) -> str:
    model = figures.get("model")
    if not model:
        return ""
    payload = json.dumps(model)
    return f"""<section class="panel" id="operating-point">
  <h2>Try an operating point</h2>
  <p class="section-intro">
    The measured parameters above, run forward. Move the sliders to a condition you
    care about and read what the camera would do there. The prediction is the same
    noise model the charts use, so it is only as good as the measurements feeding
    it &mdash; which is the point: where it disagrees with a real capture, the
    camera is doing something the textbook does not describe.
  </p>
  <div class="panel-grid">
    <div class="controls">
      <label>Exposure
        <input type="range" id="op-exposure" min="-5" max="1" step="0.05" value="-2">
        <output id="op-exposure-out"></output>
      </label>
      <label>Illumination
        <input type="range" id="op-illum" min="1" max="9" step="0.05" value="6">
        <output id="op-illum-out"></output>
      </label>
      <label>Frames averaged
        <input type="range" id="op-frames" min="0" max="3" step="0.05" value="0">
        <output id="op-frames-out"></output>
      </label>
    </div>
    <div class="readout">
      <div class="stat"><span class="stat-value" id="op-signal">-</span>
        <span class="stat-label">signal (electrons)</span></div>
      <div class="stat"><span class="stat-value" id="op-snr">-</span>
        <span class="stat-label">signal-to-noise</span></div>
      <div class="stat"><span class="stat-value" id="op-fill">-</span>
        <span class="stat-label">well filled</span></div>
      <div class="stat wide"><span class="stat-value" id="op-regime">-</span>
        <span class="stat-label">what limits you here</span></div>
    </div>
    <figure class="preview">
      <canvas id="op-canvas" width="180" height="180" aria-label="simulated image patch"></canvas>
      <figcaption>Simulated patch: a smooth gradient with this operating point's
        noise, fixed pattern and clipping applied.</figcaption>
    </figure>
  </div>
  <p class="op-note" id="op-note"></p>
  <script type="application/json" id="camera-model">{payload}</script>
</section>"""


def render(results: dict[str, Any]) -> str:
    """Build the complete HTML page from a loaded run."""
    manifest = results["manifest"]
    metrics = results["metrics"]
    figures = results["figures"]

    headline = figures.get("headline") or (
        "The noise model could not be built from this run &mdash; see what this run "
        "could not establish, below."
    )

    reasoning = "".join(
        filter(
            None,
            [
                _chart_noise_budget(figures, metrics),
                _chart_snr(figures),
                _chart_regime_map(figures),
                _chart_counterfactuals(figures),
                _headroom_bars(figures),
            ],
        )
    )
    supporting = "".join(
        filter(
            None,
            [
                _chart_ptc(figures),
                _chart_allan(figures),
                _chart_spectrogram(figures),
                _illumination_map(figures),
            ],
        )
    )

    model = manifest["capabilities"]["model"]
    title = f"Camera characterization &mdash; {_esc(model)}"

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Camera characterization - {_esc(model)}</title>
<style>{PAGE_CSS}</style>
</head>
<body>
<main class="viz-root">
  <header class="page-header">
    <p class="eyebrow">Camera characterization</p>
    <h1>{title}</h1>
    {_header(manifest, figures)}
  </header>

  <section class="hero">
    <p class="headline">{_esc(headline)}</p>
    <p class="hero-note">
      This report shows decompositions, not verdicts. Every number is broken into
      the terms that produced it so you can see which one is in your way; nothing
      here recommends a change.
    </p>
    <p class="hero-note">
      New to this? <a href="primer.html"><strong>Why these measurements
      work</strong></a> explains the physics underneath every number here &mdash;
      how a camera can be calibrated in electrons with no calibrated lamp, the
      five noise sources and how each one grows, and why averaging has a floor.
      It sits in this directory and needs no network.
    </p>
  </section>

  {_warnings(manifest)}

  <section class="views">
    <h2>Where this camera is limited</h2>
    <p class="section-intro">
      Read these four together. The first says which noise source dominates at each
      brightness; the second says how far that is from the physics limit; the third
      maps it across exposure and illumination; the fourth shows what would change
      if one property were improved.
    </p>
    {reasoning}
  </section>

  {_operating_panel(figures)}

  <section class="metrics">
    <h2>Every metric, with its uncertainty</h2>
    <p class="section-intro">
      Each row opens to four things: what the quantity is in plain language, how it
      was measured, where its uncertainty comes from ranked by contribution, and how
      to read it. A metric that could not be measured says so, and says what it
      would take.
    </p>
    {_metric_groups(metrics)}
  </section>

  <section class="supporting">
    <h2>Underlying measurements</h2>
    <p class="section-intro">The raw evidence the figures above are derived from.</p>
    {supporting}
  </section>

  <section class="provenance">
    <h2>How this run was made</h2>
    {_gates(manifest)}
    <details class="raw-config">
      <summary>Full configuration and event log</summary>
      <pre>{_esc(json.dumps(manifest, indent=2))}</pre>
    </details>
    <p class="muted">
      Raw frames are retained alongside this report, so every metric can be
      re-derived with improved estimators without touching the camera again.
    </p>
  </section>
</main>
<script>{PAGE_JS}</script>
</body>
</html>"""


def write_report(results: dict[str, Any], path: Path | str | None = None) -> Path:
    """Render and write ``report.html`` into the run directory."""
    target = Path(path) if path else Path(results["directory"]) / "report.html"
    target.write_text(render(results), encoding="utf-8")
    # The primer travels with the report. A report that outlives the person who
    # ran it is only useful if the reasoning goes with it.
    write_primer(target.parent)
    return target
