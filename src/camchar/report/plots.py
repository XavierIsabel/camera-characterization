"""Inline SVG charts for the report.

SVG rather than raster images, for three reasons that matter here: the page must
be self-contained with no external requests, the charts must restyle themselves
for the reader's light or dark theme (a PNG cannot), and the marks need to be
hoverable.

Colour follows the reference categorical palette by role, via CSS custom
properties defined once in the template, so every chart re-themes in one place.
Hues are assigned in fixed slot order and never cycled.

One deliberate choice worth flagging: the noise budget stacks **variance
fractions**, not RMS values. Noise terms add in quadrature, so stacking their
RMS values would draw a total that is not the real total and would overstate
every band. Variances *do* add linearly, so a stack of variance shares is
arithmetically honest and answers the question being asked -- which term
dominates, and where -- more directly than the RMS view does.
"""

from __future__ import annotations

import html
import json
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np

# Categorical slot roles. The template maps these to hexes for both themes.
SERIES = [f"var(--series-{i})" for i in range(1, 9)]

PLOT_WIDTH = 640
PLOT_HEIGHT = 340
MARGIN = {"top": 18, "right": 20, "bottom": 46, "left": 66}


@dataclass
class Series:
    """One line or scatter series."""

    name: str
    x: Sequence[float]
    y: Sequence[float]
    slot: int = 0
    dashed: bool = False
    marker: bool = False
    width: float = 2.0
    #: Optional per-point label shown on hover in place of the y value.
    unit: str = ""


@dataclass
class Axis:
    label: str
    log: bool = False
    domain: tuple[float, float] | None = None
    unit: str = ""


def _finite(values: Iterable[float]) -> np.ndarray:
    array = np.asarray(list(values), dtype=np.float64)
    return array[np.isfinite(array)]


def _domain(series: Sequence[Series], axis: Axis, which: str) -> tuple[float, float]:
    if axis.domain:
        return axis.domain
    values = np.concatenate(
        [_finite(s.x if which == "x" else s.y) for s in series if len(s.x)]
        or [np.array([0.0, 1.0])]
    )
    if axis.log:
        values = values[values > 0]
    if values.size == 0:
        return (1.0, 10.0) if axis.log else (0.0, 1.0)
    low, high = float(np.min(values)), float(np.max(values))
    if axis.log:
        return (low / 1.4, high * 1.4)
    if low == high:
        return (low - 0.5, high + 0.5)
    pad = 0.06 * (high - low)
    return (low - pad, high + pad)


class _Scale:
    def __init__(self, domain: tuple[float, float], pixels: tuple[float, float], log: bool):
        self.log = log
        self.d0, self.d1 = domain
        self.p0, self.p1 = pixels
        if log:
            self.d0 = max(self.d0, 1e-300)
            self.d1 = max(self.d1, self.d0 * 10)
            self._l0, self._l1 = math.log10(self.d0), math.log10(self.d1)

    def __call__(self, value: float) -> float:
        if not math.isfinite(value):
            return math.nan
        if self.log:
            if value <= 0:
                return math.nan
            t = (math.log10(value) - self._l0) / (self._l1 - self._l0)
        else:
            span = self.d1 - self.d0
            t = (value - self.d0) / span if span else 0.5
        return self.p0 + t * (self.p1 - self.p0)

    def ticks(self, count: int = 5) -> list[float]:
        if self.log:
            lo, hi = math.floor(self._l0), math.ceil(self._l1)
            decades = [10.0**e for e in range(int(lo), int(hi) + 1)]
            inside = [d for d in decades if self.d0 <= d <= self.d1]
            if len(inside) >= 3:
                return inside
            # A range spanning under a couple of decades gets no decade ticks at
            # all, leaving an axis with one label or none. Fall back to 1-2-5
            # steps so a narrow log axis is still readable.
            fine = [
                mantissa * 10.0**e
                for e in range(int(lo) - 1, int(hi) + 1)
                for mantissa in (1.0, 2.0, 5.0)
            ]
            inside = [v for v in fine if self.d0 <= v <= self.d1]
            return inside or [self.d0, self.d1]
        return list(np.linspace(self.d0, self.d1, count))


def _fmt(value: float, unit: str = "") -> str:
    if not math.isfinite(value):
        return "-"
    magnitude = abs(value)
    if magnitude >= 1e5 or (0 < magnitude < 1e-3):
        text = f"{value:.1e}".replace("e+0", "e").replace("e-0", "e-")
    elif magnitude >= 100:
        text = f"{value:,.0f}"
    elif magnitude >= 1:
        text = f"{value:.2f}".rstrip("0").rstrip(".")
    else:
        text = f"{value:.3g}"
    return f"{text} {unit}".strip() if unit else text


def _esc(text: str) -> str:
    return html.escape(str(text), quote=True)


def _annotation_label(px: float, label: str, width: int) -> str:
    """Place an annotation label inside the plot, flipping side near the edge.

    Without the flip a label on a rule near the right margin runs off the SVG
    and is clipped mid-word.
    """
    right_edge = width - MARGIN["right"]
    if px > right_edge - 90:
        anchor, dx = "end", -5
    else:
        anchor, dx = "start", 4
    return (
        f'<text class="annotation-label" x="{px + dx:.1f}" y="{MARGIN["top"] + 12}" '
        f'text-anchor="{anchor}">{_esc(label)}</text>'
    )


def _runs(row: np.ndarray) -> list[tuple[int, int, int]]:
    """Split a row of integers into ``(start, stop, value)`` runs of equal value."""
    values = np.asarray(row).ravel()
    if values.size == 0:
        return []
    boundaries = np.nonzero(np.diff(values))[0] + 1
    starts = np.concatenate([[0], boundaries])
    stops = np.concatenate([boundaries, [values.size]])
    return [(int(a), int(b), int(values[a])) for a, b in zip(starts, stops, strict=True)]


def _frame(
    chart_id: str,
    title: str,
    x_axis: Axis,
    y_axis: Axis,
    sx: _Scale,
    sy: _Scale,
    body: str,
    legend: str = "",
    caption: str = "",
    width: int = PLOT_WIDTH,
    height: int = PLOT_HEIGHT,
) -> str:
    """Wrap plotted marks in gridlines, axes and labels."""
    left, right = MARGIN["left"], width - MARGIN["right"]
    top, bottom = MARGIN["top"], height - MARGIN["bottom"]

    grid = []
    for tick in sy.ticks():
        y = sy(tick)
        if not math.isfinite(y):
            continue
        grid.append(f'<line class="grid" x1="{left}" x2="{right}" y1="{y:.1f}" y2="{y:.1f}"/>')
        grid.append(
            f'<text class="tick" x="{left - 8}" y="{y + 4:.1f}" text-anchor="end">'
            f"{_esc(_fmt(tick))}</text>"
        )
    for tick in sx.ticks():
        x = sx(tick)
        if not math.isfinite(x):
            continue
        grid.append(f'<line class="grid" x1="{x:.1f}" x2="{x:.1f}" y1="{top}" y2="{bottom}"/>')
        grid.append(
            f'<text class="tick" x="{x:.1f}" y="{bottom + 18}" text-anchor="middle">'
            f"{_esc(_fmt(tick))}</text>"
        )

    axis_x = f'<line class="axis" x1="{left}" x2="{right}" y1="{bottom}" y2="{bottom}"/>'
    axis_y = f'<line class="axis" x1="{left}" x2="{left}" y1="{top}" y2="{bottom}"/>'

    x_label = (
        f'<text class="axis-label" x="{(left + right) / 2:.0f}" y="{height - 6}" '
        f'text-anchor="middle">{_esc(x_axis.label)}</text>'
    )
    y_label = (
        f'<text class="axis-label" transform="translate(14,{(top + bottom) / 2:.0f}) rotate(-90)" '
        f'text-anchor="middle">{_esc(y_axis.label)}</text>'
    )

    caption_html = f'<p class="chart-caption">{caption}</p>' if caption else ""
    return f"""<figure class="chart" id="{_esc(chart_id)}">
  <figcaption class="chart-title">{_esc(title)}</figcaption>
  {legend}
  <svg viewBox="0 0 {width} {height}" role="img" aria-label="{_esc(title)}"
       class="chart-svg" data-left="{left}" data-right="{right}"
       data-top="{top}" data-bottom="{bottom}">
    <g class="gridlines">{"".join(grid)}</g>
    {axis_x}{axis_y}
    <g class="marks" clip-path="inset(0)">{body}</g>
    {x_label}{y_label}
    <g class="hover-layer"></g>
  </svg>
  {caption_html}
</figure>"""


def _legend(series: Sequence[Series]) -> str:
    """Always present for two or more series; identity never by colour alone."""
    if len(series) < 2:
        return ""
    items = []
    for s in series:
        dash = ' style="border-top-style:dashed"' if s.dashed else ""
        items.append(
            f'<li><span class="swatch" style="--swatch:{SERIES[s.slot % 8]}"{dash}></span>'
            f"{_esc(s.name)}</li>"
        )
    return f'<ul class="legend">{"".join(items)}</ul>'


def line_chart(
    chart_id: str,
    title: str,
    series: Sequence[Series],
    x_axis: Axis,
    y_axis: Axis,
    caption: str = "",
    annotations: Sequence[tuple[float, str]] = (),
    reference_y: tuple[float, str] | None = None,
    width: int = PLOT_WIDTH,
    height: int = PLOT_HEIGHT,
) -> str:
    """Line chart with optional annotation rules and a hover layer.

    ``reference_y`` draws a horizontal baseline in the muted rule colour rather
    than a categorical hue: a reference is not one of the things being compared,
    and giving it a series colour would say that it is.
    """
    usable = [s for s in series if len(s.x) and len(s.y)]
    if not usable:
        return (
            f'<figure class="chart empty"><figcaption>{_esc(title)}</figcaption>'
            f'<p class="chart-caption">No data.</p></figure>'
        )

    sx = _Scale(_domain(usable, x_axis, "x"), (MARGIN["left"], width - MARGIN["right"]), x_axis.log)
    sy = _Scale(
        _domain(usable, y_axis, "y"), (height - MARGIN["bottom"], MARGIN["top"]), y_axis.log
    )

    parts = []
    if reference_y is not None:
        ref_value, ref_label = reference_y
        ry = sy(float(ref_value))
        if math.isfinite(ry):
            parts.append(
                f'<line class="reference" x1="{MARGIN["left"]}" '
                f'x2="{width - MARGIN["right"]}" y1="{ry:.1f}" y2="{ry:.1f}"/>'
            )
            parts.append(
                f'<text class="annotation-label" x="{width - MARGIN["right"] - 4}" '
                f'y="{ry - 6:.1f}" text-anchor="end">{_esc(ref_label)}</text>'
            )

    for index, s in enumerate(usable):
        points = []
        for xv, yv in zip(s.x, s.y, strict=False):
            px, py = sx(float(xv)), sy(float(yv))
            points.append(None if not (math.isfinite(px) and math.isfinite(py)) else (px, py))

        path, pen_down = [], False
        for point in points:
            if point is None:
                pen_down = False
                continue
            path.append(f"{'L' if pen_down else 'M'}{point[0]:.1f},{point[1]:.1f}")
            pen_down = True
        if path:
            dash = ' stroke-dasharray="6 4"' if s.dashed else ""
            parts.append(
                f'<path class="series" d="{"".join(path)}" fill="none" '
                f'stroke="{SERIES[s.slot % 8]}" stroke-width="{s.width}" '
                f'stroke-linejoin="round" stroke-linecap="round"{dash}/>'
            )
        if s.marker:
            for point in points:
                if point:
                    parts.append(
                        f'<circle class="dot" cx="{point[0]:.1f}" cy="{point[1]:.1f}" r="4" '
                        f'fill="{SERIES[s.slot % 8]}"/>'
                    )

    for value, label in annotations:
        px = sx(float(value))
        if not math.isfinite(px):
            continue
        parts.append(
            f'<line class="annotation" x1="{px:.1f}" x2="{px:.1f}" '
            f'y1="{MARGIN["top"]}" y2="{height - MARGIN["bottom"]}"/>'
        )
        parts.append(_annotation_label(px, label, width))

    payload = json.dumps(
        {
            "xLog": x_axis.log,
            "yLog": y_axis.log,
            "xUnit": x_axis.unit,
            "yUnit": y_axis.unit,
            "domainX": [sx.d0, sx.d1],
            "domainY": [sy.d0, sy.d1],
            "series": [
                {
                    "name": s.name,
                    "color": SERIES[s.slot % 8],
                    "unit": s.unit or y_axis.unit,
                    "points": [
                        [float(a), float(b)]
                        for a, b in zip(s.x, s.y, strict=False)
                        if math.isfinite(float(a)) and math.isfinite(float(b))
                    ],
                }
                for s in usable
            ],
        }
    )
    body = "".join(parts) + f'<script type="application/json" class="chart-data">{payload}</script>'
    return _frame(
        chart_id, title, x_axis, y_axis, sx, sy, body, _legend(usable), caption, width, height
    )


def stacked_share_chart(
    chart_id: str,
    title: str,
    x: Sequence[float],
    shares: dict[str, Sequence[float]],
    x_axis: Axis,
    caption: str = "",
    annotations: Sequence[tuple[float, str]] = (),
    width: int = PLOT_WIDTH,
    height: int = PLOT_HEIGHT,
) -> str:
    """100% stacked area of variance shares.

    Every column sums to 1 by construction, so the chart reads as "which term
    owns this signal level" without the reader having to compare heights across
    a changing total.
    """
    xs = np.asarray(list(x), dtype=np.float64)
    names = list(shares)
    matrix = np.vstack([np.asarray(shares[n], dtype=np.float64) for n in names])
    totals = np.sum(matrix, axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        fractions = np.where(totals > 0, matrix / totals, 0.0)

    sx = _Scale(
        (float(np.min(xs)), float(np.max(xs))),
        (MARGIN["left"], width - MARGIN["right"]),
        x_axis.log,
    )
    sy = _Scale((0.0, 1.0), (height - MARGIN["bottom"], MARGIN["top"]), False)

    parts = []
    cumulative = np.zeros_like(xs)
    for index, name in enumerate(names):
        lower = cumulative.copy()
        cumulative = cumulative + fractions[index]
        top_points = [f"{sx(float(a)):.1f},{sy(float(b)):.1f}" for a, b in zip(xs, cumulative)]
        bottom_points = [
            f"{sx(float(a)):.1f},{sy(float(b)):.1f}" for a, b in zip(xs[::-1], lower[::-1])
        ]
        parts.append(
            f'<polygon class="band" points="{" ".join(top_points + bottom_points)}" '
            f'fill="{SERIES[index % 8]}" fill-opacity="0.85" '
            f'stroke="var(--surface-1)" stroke-width="2"/>'
        )

    for value, label in annotations:
        px = sx(float(value))
        if math.isfinite(px):
            parts.append(
                f'<line class="annotation" x1="{px:.1f}" x2="{px:.1f}" '
                f'y1="{MARGIN["top"]}" y2="{height - MARGIN["bottom"]}"/>'
            )
            parts.append(_annotation_label(px, label, width))

    legend = (
        '<ul class="legend">'
        + "".join(
            f'<li><span class="swatch" style="--swatch:{SERIES[i % 8]}"></span>{_esc(n)}</li>'
            for i, n in enumerate(names)
        )
        + "</ul>"
    )

    payload = json.dumps(
        {
            "xLog": x_axis.log,
            "stacked": True,
            "x": xs.tolist(),
            "names": names,
            "fractions": fractions.tolist(),
            "colors": [SERIES[i % 8] for i in range(len(names))],
        }
    )
    body = "".join(parts) + f'<script type="application/json" class="chart-data">{payload}</script>'
    y_axis = Axis("share of total noise variance", domain=(0.0, 1.0))
    return _frame(chart_id, title, x_axis, y_axis, sx, sy, body, legend, caption, width, height)


def categorical_heatmap(
    chart_id: str,
    title: str,
    x: Sequence[float],
    y: Sequence[float],
    categories: Sequence[Sequence[int]],
    names: Sequence[str],
    x_axis: Axis,
    y_axis: Axis,
    caption: str = "",
    width: int = PLOT_WIDTH,
    height: int = PLOT_HEIGHT,
) -> str:
    """Grid coloured by which named category owns each cell.

    Categorical rather than sequential: the cell value is an identity (which
    noise term dominates), not a magnitude, so a value ramp would be wrong.
    """
    xs = np.asarray(list(x), dtype=np.float64)
    ys = np.asarray(list(y), dtype=np.float64)
    grid = np.asarray(categories, dtype=int)

    sx = _Scale(
        (float(xs.min()), float(xs.max())), (MARGIN["left"], width - MARGIN["right"]), x_axis.log
    )
    sy = _Scale(
        (float(ys.min()), float(ys.max())), (height - MARGIN["bottom"], MARGIN["top"]), y_axis.log
    )

    cell_w = (sx(float(xs[1])) - sx(float(xs[0]))) if xs.size > 1 else 6.0
    cell_h = abs(sy(float(ys[1])) - sy(float(ys[0]))) if ys.size > 1 else 6.0

    present = sorted({int(v) for v in grid.ravel()})

    # Merge runs of identical category along each row. Regime regions are large
    # and contiguous, so this turns thousands of one-pixel rects into a few
    # hundred bands -- the difference between a 1.6 MB page and a 60 KB one --
    # with no change to what is drawn.
    cells = []
    for i, yv in enumerate(ys):
        py = sy(float(yv))
        if not math.isfinite(py):
            continue
        for start, stop, index in _runs(grid[i]):
            px = sx(float(xs[start]))
            px_end = sx(float(xs[stop])) if stop < xs.size else px + cell_w * (stop - start)
            if not math.isfinite(px):
                continue
            width = max(px_end - px, cell_w) + 0.6
            cells.append(
                f'<rect class="cell" x="{px:.1f}" y="{py - cell_h:.1f}" '
                f'width="{width:.1f}" height="{cell_h + 0.6:.1f}" '
                f'fill="{SERIES[index % 8]}" fill-opacity="0.9">'
                f"<title>{_esc(names[index])} &mdash; {_fmt(float(xs[start]))} to "
                f"{_fmt(float(xs[min(stop, xs.size - 1)]))} s at "
                f"{_fmt(float(yv))} e-/s</title></rect>"
            )

    legend = (
        '<ul class="legend">'
        + "".join(
            f'<li><span class="swatch" style="--swatch:{SERIES[i % 8]}"></span>{_esc(names[i])}</li>'
            for i in present
        )
        + "</ul>"
    )
    return _frame(
        chart_id, title, x_axis, y_axis, sx, sy, "".join(cells), legend, caption, width, height
    )


def bar_chart(
    chart_id: str,
    title: str,
    labels: Sequence[str],
    values: Sequence[float],
    notes: Sequence[str] = (),
    units: Sequence[str] = (),
    caption: str = "",
) -> str:
    """Horizontal bars, one hue for all -- a single series is a single colour."""
    rows = []
    finite = [v for v in values if math.isfinite(v)]
    scale_max = max(finite) if finite else 1.0
    for index, (label, value) in enumerate(zip(labels, values, strict=False)):
        unit = units[index] if index < len(units) else ""
        note = notes[index] if index < len(notes) else ""
        width_pct = (
            100.0 * max(value, 0.0) / scale_max if scale_max > 0 and math.isfinite(value) else 0.0
        )
        rows.append(
            f'<div class="bar-row">'
            f'<div class="bar-label">{_esc(label)}</div>'
            f'<div class="bar-track"><div class="bar-fill" style="width:{width_pct:.1f}%"></div></div>'
            f'<div class="bar-value">{_esc(_fmt(value, unit))}</div>'
            f"</div>" + (f'<p class="bar-note">{_esc(note)}</p>' if note else "")
        )
    caption_html = f'<p class="chart-caption">{caption}</p>' if caption else ""
    return (
        f'<figure class="chart bars" id="{_esc(chart_id)}">'
        f'<figcaption class="chart-title">{_esc(title)}</figcaption>'
        f'<div class="bar-list">{"".join(rows)}</div>{caption_html}</figure>'
    )


def image_map(chart_id: str, title: str, data: np.ndarray, caption: str = "") -> str:
    """A small sensor-plane map rendered as an inline sequential-ramp grid.

    One hue, light to dark: this is a magnitude, so a sequential ramp is correct
    and a categorical palette would not be.
    """
    array = np.asarray(data, dtype=np.float64)
    if array.size == 0:
        return ""
    low, high = float(np.nanmin(array)), float(np.nanmax(array))
    span = high - low if high > low else 1.0
    rows, cols = array.shape

    # Quantize to the seven ramp steps, then merge runs along each row: a smooth
    # surface collapses to a handful of bands per row instead of one rect per
    # pixel.
    levels = np.clip(((array - low) / span * 6).astype(int) + 1, 1, 7)
    cells = []
    for i in range(rows):
        for start, stop, level in _runs(levels[i]):
            cells.append(
                f'<rect x="{start}" y="{i}" width="{stop - start + 0.02:.2f}" '
                f'height="1.02" fill="var(--seq-{level})"/>'
            )
    return f"""<figure class="chart map" id="{_esc(chart_id)}">
  <figcaption class="chart-title">{_esc(title)}</figcaption>
  <svg viewBox="0 0 {cols} {rows}" class="map-svg" preserveAspectRatio="xMidYMid meet"
       role="img" aria-label="{_esc(title)}">{"".join(cells)}</svg>
  <div class="map-scale"><span>{_esc(_fmt(low))}</span>
    <span class="map-ramp"></span><span>{_esc(_fmt(high))}</span></div>
  {f'<p class="chart-caption">{caption}</p>' if caption else ""}
</figure>"""
