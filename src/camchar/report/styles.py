"""Inline CSS and JavaScript for the report page.

Kept as Python strings so the rendered file needs no external resources at all --
it must survive being archived and opened years later with no network.

Colour roles come from the validated reference categorical palette. Both themes
are *selected* rather than flipped: the dark column is the same eight hues
re-stepped for a dark surface. The theme responds to the OS setting and to an
explicit ``data-theme`` stamp, with the stamp winning in both directions.
"""

from __future__ import annotations

PAGE_CSS = """
:root { color-scheme: light dark; }

.viz-root {
  color-scheme: light;
  --surface-1: #fcfcfb;
  --plane: #f9f9f7;
  --text-primary: #0b0b0b;
  --text-secondary: #52514e;
  --muted: #898781;
  --grid: #e1e0d9;
  --axis: #c3c2b7;
  --border: rgba(11,11,11,0.10);
  --series-1: #2a78d6;
  --series-2: #eb6834;
  --series-3: #1baf7a;
  --series-4: #eda100;
  --series-5: #e87ba4;
  --series-6: #008300;
  --series-7: #4a3aa7;
  --series-8: #e34948;
  --seq-1: #cde2fb; --seq-2: #9ec5f4; --seq-3: #6da7ec; --seq-4: #3987e5;
  --seq-5: #256abf; --seq-6: #184f95; --seq-7: #0d366b;
  --good: #0ca30c; --warning: #fab219; --serious: #ec835a; --critical: #d03b3b;
}

@media (prefers-color-scheme: dark) {
  :root:where(:not([data-theme="light"])) .viz-root {
    color-scheme: dark;
    --surface-1: #1a1a19;
    --plane: #0d0d0d;
    --text-primary: #ffffff;
    --text-secondary: #c3c2b7;
    --muted: #898781;
    --grid: #2c2c2a;
    --axis: #383835;
    --border: rgba(255,255,255,0.10);
    --series-1: #3987e5;
    --series-2: #d95926;
    --series-3: #199e70;
    --series-4: #c98500;
    --series-5: #d55181;
    --series-6: #008300;
    --series-7: #9085e9;
    --series-8: #e66767;
    --seq-1: #0d366b; --seq-2: #184f95; --seq-3: #256abf; --seq-4: #3987e5;
    --seq-5: #6da7ec; --seq-6: #9ec5f4; --seq-7: #cde2fb;
  }
}
:root[data-theme="dark"] .viz-root {
  color-scheme: dark;
  --surface-1: #1a1a19; --plane: #0d0d0d; --text-primary: #ffffff;
  --text-secondary: #c3c2b7; --grid: #2c2c2a; --axis: #383835;
  --border: rgba(255,255,255,0.10);
  --series-1: #3987e5; --series-2: #d95926; --series-3: #199e70; --series-4: #c98500;
  --series-5: #d55181; --series-6: #008300; --series-7: #9085e9; --series-8: #e66767;
  --seq-1: #0d366b; --seq-2: #184f95; --seq-3: #256abf; --seq-4: #3987e5;
  --seq-5: #6da7ec; --seq-6: #9ec5f4; --seq-7: #cde2fb;
}

* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body {
  background: var(--plane, #f9f9f7);
  font: 15px/1.6 system-ui, -apple-system, "Segoe UI", sans-serif;
}
.viz-root {
  max-width: 1100px; margin: 0 auto; padding: 32px 24px 96px;
  background: var(--plane); color: var(--text-primary);
}

h1 { font-size: 28px; line-height: 1.25; margin: 4px 0 20px; font-weight: 650; }
h2 { font-size: 20px; margin: 44px 0 6px; font-weight: 620; }
h3 { font-size: 16px; margin: 28px 0 4px; font-weight: 620; }
h4 { font-size: 13px; margin: 0 0 4px; font-weight: 620; color: var(--text-secondary);
     text-transform: uppercase; letter-spacing: 0.04em; }
p { margin: 0 0 12px; }
.eyebrow { font-size: 12px; letter-spacing: 0.08em; text-transform: uppercase;
           color: var(--muted); margin: 0; }
.muted { color: var(--muted); font-size: 13px; }
.section-intro, .group-blurb { color: var(--text-secondary); max-width: 68ch; }
.group-blurb { font-size: 13px; margin-bottom: 12px; }

/* identity strip */
.identity { display: grid; gap: 10px 28px; margin: 0 0 8px;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); }
.identity div { border-top: 1px solid var(--border); padding-top: 7px; }
.identity dt { font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em;
  color: var(--muted); margin: 0 0 2px; }
.identity dd { margin: 0; font-size: 14px; font-variant-numeric: tabular-nums; }

/* hero */
.hero { margin: 32px 0 8px; padding: 20px 22px; background: var(--surface-1);
  border: 1px solid var(--border); border-radius: 10px; }
.headline { font-size: 19px; line-height: 1.45; margin: 0 0 10px; font-weight: 550; }
.hero-note { color: var(--text-secondary); font-size: 13px; margin: 0; max-width: 70ch; }

.caveats { margin: 24px 0; padding: 16px 20px; border-radius: 10px;
  background: var(--surface-1); border: 1px solid var(--border);
  border-left: 3px solid var(--warning); }
.caveats h3 { margin-top: 0; }
.caveats ul { margin: 0; padding-left: 20px; color: var(--text-secondary); font-size: 14px; }
.caveats li { margin-bottom: 6px; }

/* charts */
.chart { margin: 28px 0 36px; padding: 18px 20px 14px; background: var(--surface-1);
  border: 1px solid var(--border); border-radius: 10px; overflow-x: auto; }
.chart-title { font-size: 15px; font-weight: 620; margin: 0 0 2px; }
.chart-caption { font-size: 13px; color: var(--text-secondary); margin: 10px 0 0;
  max-width: 74ch; }
.chart-svg { width: 100%; height: auto; display: block; overflow: visible; }
.chart.empty { color: var(--muted); }

.grid { stroke: var(--grid); stroke-width: 1; }
.axis { stroke: var(--axis); stroke-width: 1; }
.tick { fill: var(--muted); font-size: 11px; font-variant-numeric: tabular-nums; }
.axis-label { fill: var(--text-secondary); font-size: 12px; }
.annotation { stroke: var(--muted); stroke-width: 1; stroke-dasharray: 3 3; }
.reference { stroke: var(--axis); stroke-width: 1.5; }
.annotation-label { fill: var(--muted); font-size: 11px; }
.dot { stroke: var(--surface-1); stroke-width: 2; }

.legend { list-style: none; display: flex; flex-wrap: wrap; gap: 6px 18px;
  margin: 6px 0 12px; padding: 0; font-size: 12.5px; color: var(--text-secondary); }
.legend li { display: flex; align-items: center; gap: 7px; }
.swatch { width: 12px; height: 12px; border-radius: 3px; background: var(--swatch);
  flex: none; display: inline-block; }

/* bars */
.bar-list { margin-top: 10px; }
.bar-row { display: grid; grid-template-columns: 200px 1fr 130px; align-items: center;
  gap: 14px; margin-top: 12px; }
.bar-label { font-size: 13.5px; }
.bar-track { background: var(--grid); border-radius: 4px; height: 10px; overflow: hidden; }
.bar-fill { background: var(--series-1); height: 100%; border-radius: 4px; }
.bar-value { font-size: 13.5px; font-variant-numeric: tabular-nums; text-align: right;
  color: var(--text-secondary); }
.bar-note { grid-column: 1 / -1; font-size: 12.5px; color: var(--muted);
  margin: 3px 0 0 0; padding-left: 0; max-width: 74ch; }

/* sensor maps */
.map-svg { width: 100%; max-width: 320px; height: auto; display: block;
  image-rendering: pixelated; border-radius: 4px; }
.map-scale { display: flex; align-items: center; gap: 8px; margin-top: 8px;
  font-size: 11px; color: var(--muted); font-variant-numeric: tabular-nums; }
.map-ramp { flex: 1; max-width: 220px; height: 8px; border-radius: 4px;
  background: linear-gradient(to right, var(--seq-1), var(--seq-4), var(--seq-7)); }

/* metrics */
.metric-group { margin-bottom: 26px; }
.metric { border: 1px solid var(--border); border-radius: 8px; background: var(--surface-1);
  margin-bottom: 6px; }
.metric > summary { cursor: pointer; padding: 11px 14px; display: grid;
  grid-template-columns: 1fr auto auto; gap: 14px; align-items: center;
  list-style: none; }
.metric > summary::-webkit-details-marker { display: none; }
.metric > summary::before { content: "+"; position: absolute; margin-left: -13px;
  color: var(--muted); font-size: 13px; }
.metric[open] > summary::before { content: "\\2212"; }
.metric > summary { position: relative; padding-left: 24px; }
.metric-name { font-size: 14.5px; }
.metric-value { font-variant-numeric: tabular-nums; font-size: 14.5px;
  color: var(--text-primary); }
.rel { color: var(--muted); font-size: 12px; margin-left: 4px; }
.metric-detail { padding: 4px 18px 16px 24px; border-top: 1px solid var(--border); }
.detail-block { margin-top: 14px; }
.detail-block p { font-size: 14px; color: var(--text-secondary); max-width: 74ch;
  margin-bottom: 8px; }
.detail-block.reason p { color: var(--text-primary); }
.metric-more { margin-top: 8px; }
.metric-more > summary { cursor: pointer; font-size: 13px; color: var(--text-secondary);
  padding: 6px 0; }

.chip { font-size: 11px; padding: 2px 8px; border-radius: 999px; font-weight: 600;
  letter-spacing: 0.02em; white-space: nowrap; }
.chip-ok { background: color-mix(in srgb, var(--good) 16%, transparent); color: var(--good); }
.chip-degraded { background: color-mix(in srgb, var(--warning) 22%, transparent);
  color: var(--text-primary); }
.chip-not_measured { background: color-mix(in srgb, var(--muted) 20%, transparent);
  color: var(--text-secondary); }
.chip-invalid { background: color-mix(in srgb, var(--critical) 16%, transparent);
  color: var(--critical); }

table { border-collapse: collapse; width: 100%; font-size: 13px; margin: 8px 0 0; }
th { text-align: left; font-weight: 600; color: var(--muted); font-size: 11px;
  text-transform: uppercase; letter-spacing: 0.04em; padding: 4px 10px 4px 0;
  border-bottom: 1px solid var(--border); }
td { padding: 6px 10px 6px 0; border-bottom: 1px solid var(--border);
  color: var(--text-secondary); vertical-align: top; }
td.num { font-variant-numeric: tabular-nums; text-align: right; white-space: nowrap; }
td.kind, td.note { font-size: 12.5px; }
.gates tr.pass td:nth-child(2) { color: var(--good); font-weight: 600; }
.gates tr.fail td:nth-child(2) { color: var(--critical); font-weight: 700; }
.gates tr.warn td:nth-child(2) { color: var(--serious); font-weight: 600; }

.counterfactual-notes { list-style: none; padding: 0; margin: -18px 0 30px;
  font-size: 13px; color: var(--text-secondary); }
.counterfactual-notes li { display: grid; grid-template-columns: 14px minmax(0, 1fr);
  gap: 9px; margin-bottom: 10px; max-width: 78ch; align-items: start; }
.counterfactual-notes li > div { min-width: 0; }
.counterfactual-notes .swatch { margin-top: 4px; }
.counterfactual-notes em { color: var(--muted); font-style: normal; }

/* operating point panel */
.panel { margin: 40px 0; padding: 20px 22px; background: var(--surface-1);
  border: 1px solid var(--border); border-radius: 10px; }
.panel h2 { margin-top: 0; }
.panel-grid { display: grid; gap: 26px; grid-template-columns: minmax(220px, 1fr)
  minmax(240px, 1.2fr) auto; align-items: start; margin-top: 16px; }
.controls label { display: block; font-size: 13px; color: var(--text-secondary);
  margin-bottom: 16px; }
.controls input[type=range] { width: 100%; margin: 6px 0 2px; accent-color: var(--series-1); }
.controls output { font-variant-numeric: tabular-nums; font-size: 13px;
  color: var(--text-primary); }
.readout { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.stat { border-top: 1px solid var(--border); padding-top: 8px; }
.stat.wide { grid-column: 1 / -1; }
.stat-value { display: block; font-size: 22px; font-weight: 600;
  font-variant-numeric: tabular-nums; }
.stat.wide .stat-value { font-size: 15px; font-weight: 550; }
.stat-label { font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em;
  color: var(--muted); }
.preview figcaption { font-size: 11.5px; color: var(--muted); margin-top: 6px;
  max-width: 190px; }
#op-canvas { border-radius: 6px; border: 1px solid var(--border);
  image-rendering: pixelated; width: 180px; height: 180px; }
.op-note { font-size: 13px; color: var(--text-secondary); margin-top: 14px;
  max-width: 76ch; }

.raw-config pre { background: var(--surface-1); border: 1px solid var(--border);
  border-radius: 8px; padding: 14px; overflow-x: auto; font-size: 11.5px;
  color: var(--text-secondary); }
.raw-config > summary { cursor: pointer; font-size: 13px; color: var(--text-secondary);
  margin: 10px 0; }

/* hover tooltip */
.tooltip { position: fixed; pointer-events: none; z-index: 40; background: var(--surface-1);
  border: 1px solid var(--border); border-radius: 7px; padding: 8px 11px; font-size: 12.5px;
  box-shadow: 0 6px 20px rgba(0,0,0,0.16); display: none; max-width: 260px; }
.tooltip .tt-x { color: var(--muted); font-size: 11px; margin-bottom: 4px;
  font-variant-numeric: tabular-nums; }
.tooltip .tt-row { display: flex; align-items: center; gap: 7px;
  font-variant-numeric: tabular-nums; }
.crosshair { stroke: var(--muted); stroke-width: 1; }

@media (max-width: 820px) {
  .panel-grid { grid-template-columns: 1fr; }
  .bar-row { grid-template-columns: 1fr; gap: 4px; }
  .bar-value { text-align: left; }
}

@media print {
  .viz-root { max-width: none; padding: 0; }
  .metric-detail, .raw-config, #operating-point, .supporting { display: none; }
  .metric > summary { padding: 4px 0 4px 0; }
  .metric { border: none; border-bottom: 1px solid var(--border); border-radius: 0; }
  .chart { break-inside: avoid; border: none; padding: 0; margin: 12px 0; }
  h2 { margin-top: 16px; }
  .hero { border: 1px solid #ccc; }
}
"""


PAGE_JS = """
(function () {
  'use strict';

  // ---- hover crosshair + tooltip on line and stacked charts ----
  var tip = document.createElement('div');
  tip.className = 'tooltip';
  document.body.appendChild(tip);

  function fmt(v) {
    if (v === null || v === undefined || !isFinite(v)) return '-';
    var m = Math.abs(v);
    if (m >= 1e5 || (m > 0 && m < 1e-3)) return v.toExponential(2);
    if (m >= 100) return v.toFixed(0);
    if (m >= 1) return v.toFixed(2);
    return v.toPrecision(3);
  }

  function invert(px, left, right, d0, d1, log) {
    var t = (px - left) / (right - left);
    if (log) return Math.pow(10, Math.log10(d0) + t * (Math.log10(d1) - Math.log10(d0)));
    return d0 + t * (d1 - d0);
  }

  document.querySelectorAll('.chart-svg').forEach(function (svg) {
    var holder = svg.querySelector('.chart-data');
    if (!holder) return;
    var data;
    try { data = JSON.parse(holder.textContent); } catch (e) { return; }

    var left = +svg.dataset.left, right = +svg.dataset.right;
    var top = +svg.dataset.top, bottom = +svg.dataset.bottom;
    var layer = svg.querySelector('.hover-layer');

    function clear() {
      layer.innerHTML = '';
      tip.style.display = 'none';
    }

    svg.addEventListener('mouseleave', clear);
    svg.addEventListener('mousemove', function (event) {
      var box = svg.getBoundingClientRect();
      var scale = svg.viewBox.baseVal.width / box.width;
      var px = (event.clientX - box.left) * scale;
      if (px < left || px > right) { clear(); return; }

      var xValue = invert(px, left, right,
        data.stacked ? data.x[0] : data.domainX[0],
        data.stacked ? data.x[data.x.length - 1] : data.domainX[1],
        data.xLog);

      var rows = [];
      if (data.stacked) {
        var best = 0, bestGap = Infinity;
        data.x.forEach(function (xv, i) {
          var gap = Math.abs(Math.log10(Math.max(xv, 1e-12)) - Math.log10(Math.max(xValue, 1e-12)));
          if (gap < bestGap) { bestGap = gap; best = i; }
        });
        xValue = data.x[best];
        data.names.forEach(function (name, s) {
          rows.push({ name: name, color: data.colors[s],
                      text: (data.fractions[s][best] * 100).toFixed(0) + '%' });
        });
      } else {
        data.series.forEach(function (s) {
          if (!s.points.length) return;
          var best = null, bestGap = Infinity;
          s.points.forEach(function (p) {
            var gap = data.xLog
              ? Math.abs(Math.log10(Math.max(p[0], 1e-12)) - Math.log10(Math.max(xValue, 1e-12)))
              : Math.abs(p[0] - xValue);
            if (gap < bestGap) { bestGap = gap; best = p; }
          });
          if (best) rows.push({ name: s.name, color: s.color,
                                text: fmt(best[1]) + (s.unit ? ' ' + s.unit : '') });
        });
      }
      if (!rows.length) { clear(); return; }

      layer.innerHTML = '<line class="crosshair" x1="' + px.toFixed(1) + '" x2="' +
        px.toFixed(1) + '" y1="' + top + '" y2="' + bottom + '"/>';

      tip.innerHTML = '<div class="tt-x">' + fmt(xValue) +
        (data.xUnit ? ' ' + data.xUnit : '') + '</div>' +
        rows.map(function (r) {
          return '<div class="tt-row"><span class="swatch" style="--swatch:' + r.color +
            '"></span><span>' + r.name + '</span><strong>' + r.text + '</strong></div>';
        }).join('');
      tip.style.display = 'block';
      var tb = tip.getBoundingClientRect();
      var x = event.clientX + 16, y = event.clientY - tb.height / 2;
      if (x + tb.width > window.innerWidth - 8) x = event.clientX - tb.width - 16;
      tip.style.left = Math.max(8, x) + 'px';
      tip.style.top = Math.max(8, Math.min(y, window.innerHeight - tb.height - 8)) + 'px';
    });
  });

  // ---- operating point panel ----
  var modelNode = document.getElementById('camera-model');
  if (!modelNode) return;
  var model = JSON.parse(modelNode.textContent);

  var exposure = document.getElementById('op-exposure');
  var illum = document.getElementById('op-illum');
  var frames = document.getElementById('op-frames');
  var canvas = document.getElementById('op-canvas');
  var ctx = canvas.getContext('2d');

  var REGIMES = {
    read: 'read noise \\u2014 the camera\\u2019s own electronics',
    shot: 'shot noise \\u2014 the physics limit, as good as it gets',
    dark: 'dark current \\u2014 shorten the exposure or cool the sensor',
    photo_fpn: 'PRNU \\u2014 frozen pattern; only flat-fielding helps',
    dark_fpn: 'DSNU \\u2014 frozen dark pattern; subtract a dark frame',
    saturated: 'saturated \\u2014 the well is full and detail is lost'
  };

  function terms(signal, t, n) {
    var s = Math.min(signal, model.full_well_e);
    // Temporal terms average down as 1/sqrt(n); frozen ones do not move at all.
    return {
      read: model.read_noise_e / Math.sqrt(n),
      shot: Math.sqrt(Math.max(s, 0)) / Math.sqrt(n),
      dark: Math.sqrt(Math.max(model.dark_current_e_per_s * t, 0)) / Math.sqrt(n),
      photo_fpn: model.prnu_fraction * s,
      dark_fpn: model.dsnu_e
    };
  }

  function update() {
    var t = Math.pow(10, +exposure.value);
    var rate = Math.pow(10, +illum.value);
    var n = Math.round(Math.pow(10, +frames.value));
    var signal = rate * t;
    var filled = Math.min(signal / model.full_well_e, 1);
    var clipped = Math.min(signal, model.full_well_e);

    var parts = terms(signal, t, n);
    var total = Math.sqrt(Object.keys(parts).reduce(function (a, k) {
      return a + parts[k] * parts[k];
    }, 0));
    var snr = total > 0 ? clipped / total : 0;

    var dominant = 'read', best = -1;
    Object.keys(parts).forEach(function (k) {
      if (parts[k] > best) { best = parts[k]; dominant = k; }
    });
    if (signal >= model.full_well_e) dominant = 'saturated';

    document.getElementById('op-exposure-out').textContent =
      t >= 1 ? t.toFixed(2) + ' s' : (t * 1000).toFixed(2) + ' ms';
    document.getElementById('op-illum-out').textContent =
      rate.toExponential(1) + ' e\\u207b/s';
    document.getElementById('op-frames-out').textContent =
      n + (n === 1 ? ' frame' : ' frames');

    document.getElementById('op-signal').textContent = fmt(clipped);
    document.getElementById('op-snr').textContent = snr >= 1 ? snr.toFixed(0) : snr.toFixed(2);
    document.getElementById('op-fill').textContent = (filled * 100).toFixed(0) + '%';
    document.getElementById('op-regime').textContent = REGIMES[dominant];

    var note = '';
    if (dominant === 'photo_fpn') {
      note = 'Averaging more frames will not help here: the pattern is identical in ' +
        'every frame, so it survives the average. The ceiling is about ' +
        (1 / model.prnu_fraction).toFixed(0) + ':1 until a flat field is applied.';
    } else if (dominant === 'shot') {
      note = 'This is the physics floor. No camera would do better at this signal ' +
        'level \\u2014 only more light or more frames improves it.';
    } else if (dominant === 'read') {
      note = 'The camera\\u2019s electronics dominate. More light helps most; averaging ' +
        'helps as the square root of the frame count.';
    } else if (dominant === 'dark') {
      note = 'Thermal charge is outrunning the signal. This is a limit on exposure ' +
        'time, not on brightness \\u2014 a shorter exposure with a brighter source wins.';
    } else if (dominant === 'dark_fpn') {
      note = 'The frozen dark pattern is the floor. Subtracting a dark frame removes ' +
        'it; averaging alone does not.';
    } else {
      note = 'Beyond full well the pixel stops responding and scene detail there is ' +
        'unrecoverable. Shorten the exposure or dim the source.';
    }
    document.getElementById('op-note').textContent = note;

    drawPatch(rate, t, n);
  }

  function gaussian() {
    var u = 0, v = 0;
    while (u === 0) u = Math.random();
    while (v === 0) v = Math.random();
    return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
  }

  var SIZE = 60;
  var fixedGain = [], fixedOffset = [];
  for (var i = 0; i < SIZE * SIZE; i++) { fixedGain.push(gaussian()); fixedOffset.push(gaussian()); }

  function drawPatch(rate, t, n) {
    var image = ctx.createImageData(SIZE, SIZE);
    var full = model.full_well_e;
    for (var y = 0; y < SIZE; y++) {
      for (var x = 0; x < SIZE; x++) {
        var k = y * SIZE + x;
        // A smooth left-to-right gradient stands in for scene structure.
        var scene = rate * t * (0.15 + 0.85 * (x / (SIZE - 1)));
        var mu = scene * (1 + model.prnu_fraction * fixedGain[k]);
        var value = Math.min(mu, full);
        value += gaussian() * Math.sqrt(Math.max(value, 0)) / Math.sqrt(n);
        value += gaussian() * model.read_noise_e / Math.sqrt(n);
        value += gaussian() * Math.sqrt(Math.max(model.dark_current_e_per_s * t, 0)) / Math.sqrt(n);
        value += model.dsnu_e * fixedOffset[k];
        var level = Math.max(0, Math.min(1, value / full));
        var shade = Math.round(255 * Math.pow(level, 0.45));
        image.data[k * 4] = shade;
        image.data[k * 4 + 1] = shade;
        image.data[k * 4 + 2] = shade;
        image.data[k * 4 + 3] = 255;
      }
    }
    ctx.putImageData(image, 0, 0);
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(canvas, 0, 0, SIZE, SIZE, 0, 0, canvas.width, canvas.height);
  }

  [exposure, illum, frames].forEach(function (control) {
    control.addEventListener('input', update);
  });
  update();
})();
"""
