"""Linearity, decomposed rather than summarised.

A single "worst deviation from a straight line" tells you as much about the
line as about the camera. On the reference sensor it reported -8.01%, which
sounds like a defect at the faint end and is not: the local slope is flat to
±0.8% from 6% to 35% of saturation and a faint-only fit passes through the
origin at -0.31 DN. The response is a smooth compressive curve -- 0.45%
residual to a quadratic against 6.33% to a line -- and the -8.01% is what
fitting a line to a curve does to the smallest signal in the range.

So the report keeps the EMVA-style linear residual, because that is the number
people quote, and adds the three that say what it is made of:

* how much the response compresses between the faint end and saturation,
* what irregularity is left once smooth curvature is accounted for,
* and how far up the range you can go while staying linear to 1%.
"""

from __future__ import annotations

import numpy as np
import pytest

from camchar.metrics.gain import decompose_linearity

SATURATION = 4000.0


def _exposures(n: int = 24) -> np.ndarray:
    return np.linspace(500.0, 13000.0, n)


def _linear(t: np.ndarray) -> np.ndarray:
    return 0.30 * t


def _compressive(t: np.ndarray, curvature: float) -> np.ndarray:
    """Signal that bends over as the well fills, by a known amount.

    ``curvature`` is the fractional loss of slope at the top of the range,
    so 0.05 means the response is 5% less steep at saturation than at zero.
    """
    top = t.max()
    return 0.30 * t * (1.0 - curvature * t / top)


def test_a_linear_response_reports_no_compression():
    t = _exposures()
    out = decompose_linearity(t, _linear(t), SATURATION)
    assert out["linearity_compression_pct"] == pytest.approx(0.0, abs=0.5)
    assert out["linearity_residual_quadratic_pct"] == pytest.approx(0.0, abs=0.2)


def test_compression_tracks_the_injected_curvature():
    """Compression is measured between the bottom and top thirds, not between
    the endpoints, so it is a fixed fraction of the curvature rather than
    equal to it. What must hold is that it scales: twice the curvature is
    twice the compression, and the sign is a loss of slope, not a gain.
    """
    t = _exposures()
    gentle = decompose_linearity(t, _compressive(t, 0.025), SATURATION)
    steep = decompose_linearity(t, _compressive(t, 0.050), SATURATION)

    assert gentle["linearity_compression_pct"] > 0, "compression must lose slope"
    assert steep["linearity_compression_pct"] == pytest.approx(
        2 * gentle["linearity_compression_pct"], rel=0.10
    ), (
        f"doubling curvature gave {steep['linearity_compression_pct']:.2f}% "
        f"against {gentle['linearity_compression_pct']:.2f}%"
    )

    # And it agrees with the model's own slopes across the measured span.
    slope = lambda x: 0.30 * (1 - 2 * 0.050 * x / t.max())
    lo, hi = t.min() + (t.max() - t.min()) / 6, t.max() - (t.max() - t.min()) / 6
    expected = 100 * (1 - slope(hi) / slope(lo))
    assert steep["linearity_compression_pct"] == pytest.approx(expected, rel=0.25), (
        f"measured {steep['linearity_compression_pct']:.2f}%, model says {expected:.2f}%"
    )


def test_smooth_curvature_is_absorbed_by_the_quadratic():
    """The point of the second number: it separates curvature you can correct
    from irregularity you cannot."""
    t = _exposures()
    out = decompose_linearity(t, _compressive(t, 0.06), SATURATION)

    linear_span = out["linearity_error_max_pct"] - out["linearity_error_min_pct"]
    assert linear_span > 2.0, "a 6% compression should show as a large linear residual"
    assert out["linearity_residual_quadratic_pct"] < 0.3, (
        "a purely quadratic response must leave almost nothing after a "
        f"quadratic fit, got {out['linearity_residual_quadratic_pct']:.2f}%"
    )


def test_irregularity_survives_the_quadratic():
    """A kink is not smooth compression and must not be explained away."""
    t = _exposures()
    signal = _linear(t)
    signal[len(signal) // 2 :] *= 0.97  # a 3% step partway up
    out = decompose_linearity(t, signal, SATURATION)

    assert out["linearity_residual_quadratic_pct"] > 0.5, (
        "a step discontinuity must survive a smooth fit, got "
        f"{out['linearity_residual_quadratic_pct']:.2f}%"
    )


def test_linear_range_is_full_for_a_linear_response():
    t = _exposures()
    out = decompose_linearity(t, _linear(t), SATURATION)
    assert out["linearity_range_1pct_frac"] > 0.9, (
        "a linear response should be usable across essentially the whole range"
    )


def test_linear_range_shrinks_as_compression_grows():
    """The actionable number: how far up can you work and stay linear to 1%."""
    t = _exposures()
    gentle = decompose_linearity(t, _compressive(t, 0.02), SATURATION)
    harsh = decompose_linearity(t, _compressive(t, 0.15), SATURATION)
    assert gentle["linearity_range_1pct_frac"] > harsh["linearity_range_1pct_frac"], (
        f"gentle {gentle['linearity_range_1pct_frac']:.2f} should exceed "
        f"harsh {harsh['linearity_range_1pct_frac']:.2f}"
    )
    assert harsh["linearity_range_1pct_frac"] < 0.6


def test_too_few_points_returns_nan_rather_than_a_guess():
    t = np.array([1000.0, 2000.0])
    out = decompose_linearity(t, _linear(t), SATURATION)
    assert np.isnan(out["linearity_compression_pct"])
    assert np.isnan(out["linearity_residual_quadratic_pct"])


def test_matches_the_reference_sensor():
    """The measured acA1920 sweep: compressive, smooth, linear low down.

    Rebuilt from the 2026-08-03 evening run -- 0.30 DN/us falling about 3%
    toward saturation, which a quadratic should absorb almost entirely.
    """
    t = np.array(
        [
            774,
            1508,
            2242,
            2976,
            3710,
            4444,
            5178,
            5912,
            6646,
            7380,
            8114,
            8848,
            9582,
            10316,
            11050,
            11538,
            12025,
            12512,
        ],
        float,
    )
    signal = np.array(
        [
            237.2,
            463.4,
            689.8,
            915.4,
            1141.5,
            1367.2,
            1591.2,
            1814.0,
            2035.3,
            2254.7,
            2472.0,
            2687.5,
            2902.7,
            3118.5,
            3334.6,
            3477.7,
            3618.7,
            3763.0,
        ],
        float,
    )
    out = decompose_linearity(t, signal, 3968.0)

    assert 2.0 < out["linearity_compression_pct"] < 6.0, (
        f"expected ~3% compression, got {out['linearity_compression_pct']:.2f}%"
    )
    assert out["linearity_residual_quadratic_pct"] < 1.0, (
        "the reference response is smooth; a quadratic should absorb it, got "
        f"{out['linearity_residual_quadratic_pct']:.2f}%"
    )
    assert out["linearity_range_1pct_frac"] > 0.3, (
        "the reference sensor is linear well past a third of full scale, got "
        f"{out['linearity_range_1pct_frac']:.2f}"
    )


def test_quadratic_residual_never_exceeds_the_linear_one():
    """A line is a special case of a quadratic, so the smooth fit cannot be
    the worse of the two -- provided both optimise the same thing.

    They did not. ``polyfit`` minimises *absolute* squared error while the
    metric reports a *relative* residual, so an unweighted quadratic bent to
    reduce absolute error at the bright end and paid for it at the faint end,
    where a small absolute miss is a large relative one. On the CS505MUP1,
    whose sweep spans 204 DN to 3900 DN, that reported 2.42% after a quadratic
    against 0.69% after a line -- which reads as "irregular" and actually meant
    "the two fits were solving different problems".
    """
    t = np.linspace(2857.0, 48125.0, 20)  # the CS505MUP1's span
    signal = _compressive(t, 0.02)
    signal *= 4079.0 / signal.max() * 0.95  # 5%..95% of a 4079 DN range
    out = decompose_linearity(t, signal, 4079.0)

    worst_line = max(abs(out["linearity_error_min_pct"]), abs(out["linearity_error_max_pct"]))
    assert out["linearity_residual_quadratic_pct"] <= worst_line + 1e-9, (
        f"quadratic residual {out['linearity_residual_quadratic_pct']:.3f}% "
        f"exceeds the linear one {worst_line:.3f}%"
    )


def test_wide_dynamic_range_sweeps_stay_consistent():
    """The failure only appeared on a sweep spanning a large signal ratio."""
    for span in (5.0, 20.0, 100.0):
        t = np.linspace(1000.0, 1000.0 * span, 24)
        s = _compressive(t, 0.03)
        out = decompose_linearity(t, s, s.max() / 0.95)
        worst_line = max(abs(out["linearity_error_min_pct"]), abs(out["linearity_error_max_pct"]))
        assert out["linearity_residual_quadratic_pct"] <= worst_line + 1e-9, (
            f"span {span}x: quad {out['linearity_residual_quadratic_pct']:.3f}% "
            f"> line {worst_line:.3f}%"
        )
