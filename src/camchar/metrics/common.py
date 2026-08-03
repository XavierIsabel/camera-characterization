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

#: Fraction of each image dimension used for photon-transfer statistics.
DEFAULT_ANALYSIS_FRACTION = 0.5


def central_region(
    frames: NDArray, fraction: float = DEFAULT_ANALYSIS_FRACTION
) -> NDArray:
    """Crop to the central ``fraction`` of each image dimension.

    Photon-transfer statistics need *uniform* illumination, and this is the
    cheapest way to get it. The reason is saturation: full well is located by
    the turnover of the temporal variance, and with a lamp that falls off toward
    the edges the central pixels clip while the corners are still responding.
    The spatially-averaged variance then peaks before the mean plateaus, and
    full well reads low -- by about 18% for a 12% falloff, which is a realistic
    diffuser.

    EMVA 1288 handles this by requiring the illumination to be uniform within
    3% over the measured area. Rather than requiring a better diffuser, the
    measurement is simply taken where the diffuser is already good enough: the
    central half in each dimension cuts a quadratic 12% falloff to about 3%.

    Only the photon-transfer statistics are cropped. DSNU, PRNU and the defect
    maps still use every pixel, because those are per-pixel quantities and
    illumination structure is separated from them a different way.
    """
    if fraction >= 1.0:
        return frames
    rows, cols = frames.shape[-2], frames.shape[-1]
    row_margin = int(rows * (1.0 - fraction) / 2)
    col_margin = int(cols * (1.0 - fraction) / 2)
    return frames[..., row_margin : rows - row_margin, col_margin : cols - col_margin]


def box_blur(image: NDArray, size: int) -> NDArray[np.float64]:
    """Separable moving average, so PRNU does not read as lamp structure.

    ``uniform_filter`` with edge extension is the same operation as padding
    and convolving, but runs the separable pass in C. That matters because the
    aim view calls this on every displayed frame: the naive version cost 53 ms
    on a 1200x1920 frame, which is most of a live-view frame budget.
    """
    from scipy.ndimage import uniform_filter

    size = max(int(size) | 1, 3)
    return uniform_filter(
        np.asarray(image, dtype=np.float64), size=size, mode="nearest"
    )


def field_uniformity(
    lit: NDArray,
    dark: NDArray | None = None,
    fraction: float = DEFAULT_ANALYSIS_FRACTION,
    blur_divisor: int = 16,
) -> float:
    """Peak-to-peak illumination variation as a fraction of the mean *signal*.

    **The dark frame is not optional.** Peak-to-peak divided by a mean that
    still contains the black-level pedestal is not a property of the
    illumination: the pedestal is a constant carrying no lamp structure, so it
    inflates the denominator and leaves the numerator alone. The same physical
    field then reads as more uniform the fainter the frame is.

    That is not hypothetical. On a real bench a field measured raw at the
    shortest exposure reported 2.07%, and the same field measured raw near
    saturation reported 6.66% -- a threefold "drift" over six minutes that was
    entirely the pedestal washing out. Dark-subtracted, the field was flat to
    0.4 percentage points across the whole sweep.

    Because every rung of a photon-transfer sweep already carries a matched
    dark, subtracting is free. Callers with no dark available should pass a
    zero array explicitly rather than relying on a default, so the omission is
    visible at the call site.

    Blur suppresses PRNU: a 2% pixel-to-pixel spread averaged over an N-pixel
    window falls as 1/sqrt(N), so a window a sixteenth of the region wide
    leaves it far below any real lamp structure.

    **The range is taken between percentiles, not as a raw min-to-max.** A raw
    peak-to-peak is an extreme-value statistic: it grows with the number of
    samples even when the underlying field is unchanged, so the same bench
    measures differently on a larger sensor, at a different crop, or under a
    different blur. It is also dominated by whatever residual noise survives
    the blur -- a flat field carrying 5% PRNU measured 6% "non-uniformity"
    that way, which is entirely the tails of the smoothed PRNU.

    The 1st-to-99th percentile range is insensitive to both. On a smooth lamp
    profile it is within a few percent of the true peak-to-peak, because a
    smooth gradient puts almost none of its range in the outer percentiles.
    """
    signal = stack_mean(as_float(central_region(lit, fraction)))
    if dark is not None:
        signal = signal - stack_mean(as_float(central_region(dark, fraction)))

    # The window needs an absolute floor as well as a relative size. PRNU is a
    # pixel-scale phenomenon and lamp structure is a field-scale one, so what
    # separates them is how many pixels the window spans -- not what fraction
    # of the frame it covers. A sixteenth of a 1200-row sensor is 37 px and
    # suppresses PRNU 37-fold, but a sixteenth of a small sensor is 6 px and
    # leaves enough through to read as lamp structure.
    window = max(signal.shape[0] // blur_divisor, min(15, signal.shape[0]))
    blurred = box_blur(signal, size=window)
    mean = float(np.mean(blurred))
    if mean <= 0:
        return float("nan")
    low, high = np.percentile(blurred, [1.0, 99.0])
    return float((high - low) / mean)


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
