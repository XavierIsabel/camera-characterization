"""Modulation transfer function: how much contrast survives at each detail size.

Pixel count does not tell you what a camera can resolve. A 1920x1200 sensor
behind a soft lens, or one whose charge diffuses between neighbouring pixels,
resolves far less than its pixel count implies. MTF is the honest answer: for
each spatial frequency, what fraction of the scene's contrast reaches the image.

Measured by the slanted-edge method (ISO 12233), which gets sub-pixel resolution
out of a sensor that samples at whole pixels. The trick is that a slightly
tilted edge crosses each row at a slightly different sub-pixel position, so the
rows together sample the edge profile far more finely than any one row does.
Projecting all rows onto the edge normal gives an oversampled edge profile; its
derivative is the line spread function; the magnitude of its Fourier transform
is the MTF.

The tilt matters. Too close to vertical and every row samples the same phase, so
there is no oversampling; too far and the projection smears. Five to ten degrees
is the usable band, and the measured angle is reported so the result can be
judged.

Frequencies are in cycles per pixel, where 0.5 is the Nyquist limit -- the
finest detail a sampled grid can represent at all. MTF50, the frequency at which
contrast falls to half, is the single most useful summary.
"""

from __future__ import annotations

import math

import numpy as np
from numpy.typing import NDArray

from camchar.core.uncertainty import ErrorTerm, Estimate
from camchar.metrics.common import as_float, fit_line

#: Usable slant range in degrees. Outside it the method degrades.
MIN_ANGLE_DEG = 2.0
MAX_ANGLE_DEG = 20.0
#: Sub-pixel bins per pixel in the oversampled edge profile.
OVERSAMPLING = 4
#: The finest frequency a pixel grid can represent, in cycles per pixel.
NYQUIST_CYCLES_PER_PIXEL = 0.5
#: Fewest samples worth transforming, in the region and in the edge profile.
MIN_SAMPLES = 16
#: Slanted-edge repeatability, as a fraction of MTF50.
EDGE_FIT_REPEATABILITY = 0.03


def slanted_edge_mtf(region: NDArray, oversampling: int = OVERSAMPLING) -> dict[str, object]:
    """MTF from a region containing a single near-vertical slanted edge.

    ``region`` should be a crop containing only the edge, with the dark side on
    one side and the light side on the other, and no other structure.
    """
    image = as_float(region)
    if image.ndim != 2 or min(image.shape) < MIN_SAMPLES:
        raise ValueError("slanted-edge region must be 2-D and at least 16x16")

    centroids = _edge_centroids(image)
    rows = np.arange(image.shape[0], dtype=np.float64)
    valid = np.isfinite(centroids)
    if np.count_nonzero(valid) < 8:
        raise ValueError("could not locate the edge in enough rows")

    slope, intercept, slope_u, _ = fit_line(rows[valid], centroids[valid])
    angle_deg = math.degrees(math.atan(abs(slope)))

    # Project every pixel onto the edge normal and bin at sub-pixel resolution.
    profile = _oversampled_profile(image, slope, intercept, oversampling)
    if profile.size < MIN_SAMPLES:
        raise ValueError("oversampled edge profile too short to transform")

    # Line spread function, windowed to suppress the transform's edge artifacts.
    lsf = np.gradient(profile)
    lsf -= np.mean(lsf[:3])
    window = np.hanning(lsf.size)
    spectrum = np.abs(np.fft.rfft(lsf * window))
    if spectrum[0] <= 0:
        raise ValueError("degenerate edge: no contrast across it")
    mtf = spectrum / spectrum[0]

    frequency = np.fft.rfftfreq(lsf.size, d=1.0 / oversampling)
    keep = frequency <= NYQUIST_CYCLES_PER_PIXEL  # beyond it: aliases, not signal
    frequency, mtf = frequency[keep], mtf[keep]

    return {
        "frequency_cycles_per_pixel": frequency,
        "mtf": mtf,
        "angle_deg": angle_deg,
        "angle_u_deg": math.degrees(math.atan(slope_u)) if slope_u else 0.0,
        "mtf50": _crossing(frequency, mtf, 0.5),
        "mtf20": _crossing(frequency, mtf, 0.2),
        "mtf_at_nyquist": float(mtf[-1]) if mtf.size else math.nan,
    }


def _edge_centroids(image: NDArray) -> NDArray[np.float64]:
    """Sub-pixel edge position in each row, from the centroid of its derivative."""
    derivative = np.abs(np.diff(image, axis=1))
    columns = np.arange(derivative.shape[1], dtype=np.float64)
    weights = derivative.sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        centroids = (derivative * columns).sum(axis=1) / weights
    return np.where(weights > 0, centroids, np.nan)


def _oversampled_profile(
    image: NDArray, slope: float, intercept: float, oversampling: int
) -> NDArray:
    """Bin every pixel by its distance from the fitted edge, at sub-pixel spacing.

    This is where the resolution beyond the pixel grid comes from: each row
    crosses the edge at a different sub-pixel phase, so pooling all rows samples
    the edge profile ``oversampling`` times more finely than the sensor does.
    """
    rows, cols = image.shape
    row_index, col_index = np.mgrid[0:rows, 0:cols]
    edge_position = slope * row_index + intercept
    distance = (col_index - edge_position).ravel()
    values = image.ravel()

    low, high = float(np.min(distance)), float(np.max(distance))
    n_bins = int((high - low) * oversampling)
    if n_bins < MIN_SAMPLES:
        return np.array([])

    bins = np.linspace(low, high, n_bins + 1)
    which = np.clip(np.digitize(distance, bins) - 1, 0, n_bins - 1)
    totals = np.bincount(which, weights=values, minlength=n_bins)
    counts = np.bincount(which, minlength=n_bins)
    occupied = counts > 0
    profile = np.zeros(n_bins)
    profile[occupied] = totals[occupied] / counts[occupied]
    # Fill any empty bin by interpolation so the transform sees no holes.
    if not np.all(occupied):
        centers = 0.5 * (bins[:-1] + bins[1:])
        profile = np.interp(centers, centers[occupied], profile[occupied])
    return profile


def _crossing(frequency: NDArray, mtf: NDArray, level: float) -> float:
    """Frequency at which the MTF first falls below ``level``, interpolated."""
    below = np.nonzero(mtf < level)[0]
    if below.size == 0:
        return float(frequency[-1])
    index = int(below[0])
    if index == 0:
        return float(frequency[0])
    x0, x1 = frequency[index - 1], frequency[index]
    y0, y1 = mtf[index - 1], mtf[index]
    if y0 == y1:
        return float(x1)
    return float(x0 + (y0 - level) * (x1 - x0) / (y0 - y1))


def summarize(
    result: dict[str, object], pixel_pitch_um: float | None = None
) -> dict[str, Estimate]:
    """Package MTF results, with the physical Nyquist limit for scale."""
    angle = float(result["angle_deg"])
    mtf50 = float(result["mtf50"])

    metrics: dict[str, Estimate] = {
        "mtf50_cycles_per_pixel": Estimate.from_terms(
            value=mtf50,
            terms=[
                ErrorTerm(
                    "edge fit",
                    mtf50 * EDGE_FIT_REPEATABILITY,
                    "B",
                    "slanted-edge repeatability; typically a few percent",
                )
            ],
            unit="cy/px",
            note=(
                "spatial frequency at which contrast falls to half. 0.5 cy/px is "
                "the Nyquist limit of the pixel grid"
            ),
        ),
        "mtf_at_nyquist": Estimate.exact(
            float(result["mtf_at_nyquist"]),
            "",
            note=(
                "contrast surviving at the Nyquist frequency. A high value means "
                "detail finer than the pixel grid is reaching the sensor and will "
                "alias rather than resolve"
            ),
        ),
        "slanted_edge_angle_deg": Estimate.exact(
            angle, "deg", note="measured tilt of the test edge"
        ),
    }

    if pixel_pitch_um:
        nyquist_lp_mm = NYQUIST_CYCLES_PER_PIXEL * 1000.0 / pixel_pitch_um
        metrics["nyquist_lp_mm"] = Estimate.exact(
            nyquist_lp_mm,
            "lp/mm",
            note=(
                f"the finest detail a {pixel_pitch_um:.2f} um pixel grid can "
                "represent at all, regardless of optics"
            ),
        )
        metrics["mtf50_lp_mm"] = Estimate.exact(
            mtf50 * 1000.0 / pixel_pitch_um,
            "lp/mm",
            note="MTF50 expressed at the sensor plane",
        )

    if not (MIN_ANGLE_DEG <= angle <= MAX_ANGLE_DEG):
        reason = (
            f"the test edge is tilted {angle:.1f} deg, outside the "
            f"{MIN_ANGLE_DEG:.0f}-{MAX_ANGLE_DEG:.0f} deg band the slanted-edge "
            "method needs. Too straight and the rows all sample the same "
            "sub-pixel phase, so there is no oversampling; too steep and the "
            "projection smears. Re-shoot with the target tilted about 5 deg"
        )
        for key in ("mtf50_cycles_per_pixel", "mtf50_lp_mm"):
            if key in metrics:
                metrics[key] = metrics[key].degraded(reason)
    return metrics
