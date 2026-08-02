"""Frame statistics shared by the estimators.

Two conventions run through everything here and are worth stating once.

**Temporal noise comes from the difference of two frames.** For frames ``a``
and ``b`` of the same scene, ``var(a - b) / 2`` is the temporal variance of a
single frame with every fixed pattern removed exactly -- DSNU, PRNU, dust,
lamp structure, all of it cancels in the subtraction because it is identical in
both frames. Computing ``var(a)`` instead would measure temporal noise *plus*
the entire fixed pattern, which on a real sensor is far larger. The factor 2 is
because differencing two independent samples doubles the variance.

**Spatial noise must have its temporal part removed.** The mean of ``L`` frames
still carries ``sigma_temporal^2 / L`` of residual temporal noise, and a naive
spatial variance of that mean would count it as fixed-pattern. Every spatial
statistic here subtracts it. With ``L = 100`` and a 1% PRNU the correction is
small but not negligible; with ``L = 4`` it dominates.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray


def as_float(frames: NDArray) -> NDArray[np.float64]:
    """Cast to float64. Guards against uint16 subtraction wrapping around."""
    return np.asarray(frames, dtype=np.float64)


def pair_mean(a: NDArray, b: NDArray) -> float:
    """Mean DN of two frames of the same scene."""
    return float((np.mean(as_float(a)) + np.mean(as_float(b))) / 2.0)


def pair_temporal_variance(a: NDArray, b: NDArray) -> float:
    """Temporal variance of a single frame, fixed pattern removed.

    ``var(a - b) / 2``. See the module docstring for why this and not ``var(a)``.
    """
    diff = as_float(a) - as_float(b)
    return float(np.var(diff, ddof=1) / 2.0)


def pair_temporal_variance_map(a: NDArray, b: NDArray) -> NDArray[np.float64]:
    """Per-pixel squared temporal deviation from a single frame pair.

    Very noisy per pixel (one degree of freedom); useful only when averaged or
    when hunting outliers.
    """
    diff = as_float(a) - as_float(b)
    return diff**2 / 2.0


def stack_mean(frames: NDArray) -> NDArray[np.float64]:
    """Per-pixel mean over a stack of shape ``(L, H, W)``."""
    return np.mean(as_float(frames), axis=0)


def stack_temporal_variance(frames: NDArray) -> float:
    """Spatially averaged temporal variance of a single frame from a stack.

    Uses the per-pixel variance over the stack axis, then averages over pixels,
    so fixed pattern never enters.
    """
    arr = as_float(frames)
    if arr.shape[0] < 2:
        raise ValueError("need at least 2 frames for a temporal variance")
    return float(np.mean(np.var(arr, axis=0, ddof=1)))


def per_pixel_temporal_sigma(frames: NDArray) -> NDArray[np.float64]:
    """Per-pixel temporal standard deviation over a stack of shape ``(L, H, W)``.

    This is what reveals RTS pixels: on a well-behaved sensor the histogram of
    this map is tight, and a heavy right tail means a subpopulation of pixels
    is switching between discrete levels rather than sitting in Gaussian noise.
    """
    arr = as_float(frames)
    if arr.shape[0] < 2:
        raise ValueError("need at least 2 frames for a temporal sigma")
    return np.std(arr, axis=0, ddof=1)


def spatial_variance_corrected(
    mean_frame: NDArray, temporal_variance: float, n_frames: int
) -> float:
    """Fixed-pattern spatial variance, with the residual temporal part removed.

    ``var(mean_frame) - temporal_variance / n_frames``. Can come out slightly
    negative when the true fixed pattern is near zero; callers clamp at zero and
    should flag it, because a negative result means the correction is doing all
    the work and the measurement has no headroom.
    """
    if n_frames < 1:
        raise ValueError("n_frames must be >= 1")
    return float(np.var(as_float(mean_frame), ddof=1) - temporal_variance / n_frames)


def fit_line(
    x: NDArray, y: NDArray, weights: NDArray | None = None
) -> tuple[float, float, float, float]:
    """Weighted least-squares fit of ``y = slope * x + intercept``.

    Returns ``(slope, intercept, slope_stderr, intercept_stderr)``. Standard
    errors come from the residual scatter, so they mean "how well determined is
    the slope by these points", which is what the bootstrap cross-checks.
    """
    x = as_float(x).ravel()
    y = as_float(y).ravel()
    if x.size != y.size:
        raise ValueError(f"x and y must match in length, got {x.size} and {y.size}")
    if x.size < 3:
        raise ValueError(f"need at least 3 points to fit a line with errors, got {x.size}")

    w = np.ones_like(x) if weights is None else as_float(weights).ravel()
    design = np.vstack([x, np.ones_like(x)]).T
    sqrt_w = np.sqrt(w)
    coeffs, *_ = np.linalg.lstsq(design * sqrt_w[:, None], y * sqrt_w, rcond=None)
    slope, intercept = float(coeffs[0]), float(coeffs[1])

    residuals = y - (slope * x + intercept)
    dof = max(x.size - 2, 1)
    resid_var = float(np.sum(w * residuals**2) / dof)
    covariance = resid_var * np.linalg.inv((design * w[:, None]).T @ design)
    return slope, intercept, float(np.sqrt(covariance[0, 0])), float(np.sqrt(covariance[1, 1]))


def robust_sigma(values: NDArray) -> float:
    """Standard deviation estimated from the median absolute deviation.

    Immune to the outliers we are usually trying to *find* (hot pixels,
    defects), so it gives an honest baseline to compare them against. The
    1.4826 factor makes it agree with the standard deviation for Gaussian data.
    """
    arr = as_float(values).ravel()
    median = float(np.median(arr))
    mad = float(np.median(np.abs(arr - median)))
    return 1.4826 * mad


def excess_kurtosis(values: NDArray) -> float:
    """Kurtosis minus 3: zero for a Gaussian, positive for heavy tails.

    Used as the read-noise Gaussianity check. A CMOS sensor with RTS pixels
    shows a clearly positive value even when its RMS read noise looks fine.
    """
    arr = as_float(values).ravel()
    centered = arr - np.mean(arr)
    variance = float(np.mean(centered**2))
    if variance <= 0:
        return float("nan")
    return float(np.mean(centered**4) / variance**2 - 3.0)


def fit_low_order_surface(image: NDArray, order: int = 2) -> NDArray[np.float64]:
    """Fit and return a smooth 2-D polynomial surface over ``image``.

    This is how the lamp's own non-uniformity is separated from the sensor's
    pixel-to-pixel PRNU: illumination structure is smooth and low-order, PRNU is
    pixel-to-pixel and white. Removing the fitted surface leaves the latter.

    The separation is imperfect by construction -- any genuinely low-order
    sensor shading is removed along with the lamp -- which is why the report
    shows PRNU both before and after, plus the surface itself.
    """
    img = as_float(image)
    rows, cols = img.shape
    yy, xx = np.mgrid[0:rows, 0:cols]
    # Normalize coordinates to [-1, 1] so the design matrix stays conditioned.
    yn = (yy / max(rows - 1, 1)) * 2.0 - 1.0
    xn = (xx / max(cols - 1, 1)) * 2.0 - 1.0

    columns = [
        (xn**i * yn**j).ravel()
        for i in range(order + 1)
        for j in range(order + 1 - i)
    ]
    design = np.vstack(columns).T
    coeffs, *_ = np.linalg.lstsq(design, img.ravel(), rcond=None)
    return (design @ coeffs).reshape(rows, cols)
