"""Photon transfer: system gain, full well, dynamic range, SNR, linearity.

One acquisition sweep yields this whole family, and the family is derived
*together* inside a single bootstrap so their correlations survive (see
:func:`analyze`).

The physics in one paragraph. Photon arrival is Poisson, so in electrons the
variance of the signal equals its mean. The camera reports DN, not electrons,
related by the system gain ``K`` in DN per electron. A mean of ``mu_e``
electrons appears as ``K * mu_e`` DN, and its variance ``mu_e`` electrons^2
appears as ``K^2 * mu_e`` DN^2. Dividing the second by the first::

    variance_DN / mean_DN = K^2 * mu_e / (K * mu_e) = K

So plotting temporal variance against mean signal gives a straight line whose
slope is ``K``, with no calibrated light source anywhere in sight. The shot
noise of the light itself is the ruler. This is why an uncalibrated lamp is
enough for everything except quantum efficiency.

Both axes are *differences* -- lit minus dark -- which removes the offset
pedestal, the dark current, and the read noise, leaving only the photo signal.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from camchar.core.uncertainty import (
    DEFAULT_RESAMPLES,
    QUANTIZATION_U_DN,
    BootstrapResult,
    ErrorTerm,
    Estimate,
    Status,
    bootstrap_many,
    estimate_from_bootstrap,
    is_identity,
)
from camchar.metrics.common import (
    as_float,
    fit_line,
    pair_mean,
    pair_temporal_variance,
    stack_temporal_variance,
)

#: EMVA-style fit ceiling: below 70% of saturation the response is still
#: linear enough that the slope means what we claim it means.
FIT_CEILING = 0.70
#: Linearity is assessed over the central part of the range, away from the
#: read-noise floor at the bottom and the onset of saturation at the top.
LINEARITY_RANGE = (0.05, 0.95)


#: Fraction of each image dimension used for photon-transfer statistics.
#: See :func:`central_region` for why this is not 1.0.
DEFAULT_ANALYSIS_FRACTION = 0.5
#: Illumination non-uniformity above which full well is reported as biased low.
UNIFORMITY_LIMIT = 0.03


def central_region(frames: NDArray, fraction: float = DEFAULT_ANALYSIS_FRACTION) -> NDArray:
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


@dataclass(frozen=True)
class PTCPoint:
    """One rung of the exposure sweep: lit and dark frames at the same setting."""

    exposure_us: float
    lit: NDArray  # (L, H, W), L >= 2
    dark: NDArray  # (L, H, W), L >= 2

    def __post_init__(self) -> None:
        if self.lit.ndim != 3 or self.dark.ndim != 3:
            raise ValueError("PTC frames must be stacks of shape (L, H, W)")
        if self.lit.shape[0] < 2 or self.dark.shape[0] < 2:
            raise ValueError("each PTC point needs at least 2 lit and 2 dark frames")

    def stats(self, fraction: float = DEFAULT_ANALYSIS_FRACTION) -> tuple[float, float, float, float]:
        """``(mean_lit, mean_dark, var_lit, var_dark)`` over the analysis region."""
        lit = central_region(self.lit, fraction)
        dark = central_region(self.dark, fraction)
        return (
            pair_mean(lit[0], lit[1]),
            pair_mean(dark[0], dark[1]),
            pair_temporal_variance(lit[0], lit[1]),
            pair_temporal_variance(dark[0], dark[1]),
        )

    @property
    def mean_lit(self) -> float:
        return pair_mean(self.lit[0], self.lit[1])

    @property
    def mean_dark(self) -> float:
        return pair_mean(self.dark[0], self.dark[1])

    @property
    def var_lit(self) -> float:
        return pair_temporal_variance(self.lit[0], self.lit[1])

    @property
    def var_dark(self) -> float:
        return pair_temporal_variance(self.dark[0], self.dark[1])


@dataclass(frozen=True)
class PTCDataset:
    """A complete photon-transfer sweep.

    ``revisit`` is the first exposure setting re-acquired at the end of the
    sweep. The difference between it and the original point is a *measurement*
    of how much the lamp drifted while the sweep ran, which becomes a Type B
    uncertainty on linearity and PRNU instead of an unstated assumption.
    """

    points: tuple[PTCPoint, ...]
    bit_depth: int = 12
    revisit: PTCPoint | None = None
    wavelength_nm: float | None = None
    source_fwhm_nm: float | None = None
    #: Central fraction of each dimension used for the statistics. See
    #: :func:`central_region`.
    analysis_fraction: float = DEFAULT_ANALYSIS_FRACTION

    def __post_init__(self) -> None:
        if len(self.points) < 5:
            raise ValueError(f"a PTC sweep needs at least 5 points, got {len(self.points)}")

    def illumination_uniformity(self) -> float:
        """Peak-to-peak illumination variation over the analysis region.

        Measured on the brightest unsaturated rung, after a heavy box blur so
        that pixel-to-pixel PRNU does not masquerade as lamp structure. Returned
        as a fraction of the mean; EMVA 1288 wants this below 0.03.
        """
        best, best_signal = None, -1.0
        for point in self.points:
            mean_lit, mean_dark, var_lit, _ = point.stats(self.analysis_fraction)
            signal = mean_lit - mean_dark
            # Skip saturated rungs, where the variance has collapsed.
            if signal > best_signal and var_lit > 1.0:
                best, best_signal = point, signal
        if best is None or best_signal <= 0:
            return float("nan")

        region = central_region(best.lit, self.analysis_fraction)
        image = np.mean(region.astype(np.float64), axis=0)
        blurred = _box_blur(image, size=max(image.shape[0] // 16, 3))
        return float((np.max(blurred) - np.min(blurred)) / max(np.mean(blurred), 1e-9))

    @property
    def dn_max(self) -> int:
        return (1 << self.bit_depth) - 1

    def source_drift_fraction(self) -> float | None:
        """Fractional change in signal between the first point and its revisit.

        ``None`` when the sweep carried no revisit point, which the report
        surfaces as an unquantified assumption rather than hiding.
        """
        if self.revisit is None:
            return None
        first = self.points[0]
        original = first.mean_lit - first.mean_dark
        repeated = self.revisit.mean_lit - self.revisit.mean_dark
        if original <= 0:
            return None
        return float((repeated - original) / original)


@dataclass(frozen=True)
class PTCCurve:
    """Per-point photon-transfer quantities, in DN."""

    exposure_us: NDArray
    signal_dn: NDArray  # mean lit - mean dark
    photo_variance_dn2: NDArray  # temporal var lit - temporal var dark
    total_variance_dn2: NDArray  # temporal var lit, uncorrected
    dark_variance_dn2: NDArray
    saturation_index: int

    @property
    def reached_saturation(self) -> bool:
        """Whether the sweep actually pushed the sensor into its plateau.

        Requires at least two rungs agreeing within 1% at the top. Without that,
        the brightest rung is merely the brightest measured, not full well.
        """
        return self._plateau_indices().size >= 2

    def _plateau_indices(self) -> NDArray:
        if self.signal_dn.size == 0:
            return np.array([], dtype=int)
        peak = float(np.max(self.signal_dn))
        if peak <= 0:
            return np.array([], dtype=int)
        return np.nonzero(self.signal_dn >= 0.99 * peak)[0]

    @property
    def variance_peak_signal_dn(self) -> float:
        """EMVA's definition: the signal at which temporal variance peaks.

        A bare ``argmax`` quantizes the answer to whichever sweep rungs straddle
        the peak, so a local parabola recovers the vertex between rungs -- but
        only when the peak is genuinely smooth. A sensor that clips hard drops
        from full variance to nearly zero between adjacent rungs, and fitting a
        parabola across that cliff pulls the vertex badly low (15% on the
        reference sensor). The neighbourhood is therefore checked for a smooth
        shape first, and the plain argmax is used otherwise.
        """
        index = self.saturation_index
        low = max(index - 2, 0)
        high = min(index + 3, self.signal_dn.size)
        x = self.signal_dn[low:high]
        y = self.total_variance_dn2[low:high]

        peak_variance = float(self.total_variance_dn2[index])
        smooth = (
            x.size >= 3
            and np.all(np.diff(x) > 0)
            and peak_variance > 0
            # Every neighbour must still be within a factor of ~3 of the peak.
            # A collapse to a few percent is a cliff, not a parabola.
            and float(np.min(y)) > 0.3 * peak_variance
        )
        if smooth:
            quadratic, linear, _ = np.polyfit(x, y, 2)
            if quadratic < 0:
                vertex = -linear / (2.0 * quadratic)
                if x[0] <= vertex <= x[-1]:
                    return float(vertex)
        return float(self.signal_dn[index])

    @property
    def saturation_signal_dn(self) -> float:
        """Photo signal at which the sensor stops responding.

        Taken from the **plateau of the mean response** -- the level the signal
        settles at once added photons no longer raise it -- rather than from the
        variance peak.

        EMVA 1288 defines saturation by the variance peak, which is the better
        choice for a sensor with a soft knee, where blooming keeps the mean
        creeping upward after the well is really full. But it is fragile for a
        sensor that clips hard: the variance can fall from its maximum to near
        zero between two adjacent rungs, and the peak then lands on the last
        rung *before* saturation, underestimating full well by whatever the
        sweep spacing happens to be.

        The plateau is robust to that. Where the two definitions disagree the
        difference is physically meaningful -- it is the width of the knee --
        so both are reported and the gap is flagged rather than averaged away.
        """
        plateau = self._plateau_indices()
        if plateau.size >= 2:
            return float(np.mean(self.signal_dn[plateau]))
        return self.variance_peak_signal_dn

    def fit_mask(self, ceiling: float = FIT_CEILING) -> NDArray[np.bool_]:
        """Points below ``ceiling`` of saturation and above zero signal."""
        limit = ceiling * self.saturation_signal_dn
        return (self.signal_dn > 0) & (self.signal_dn <= limit)


def build_curve(dataset: PTCDataset, indices: NDArray | None = None) -> PTCCurve:
    """Reduce a sweep to per-point DN statistics.

    ``indices`` selects (possibly with repetition) which sweep points to use --
    that is how the bootstrap resamples the curve.
    """
    points = dataset.points
    order = np.arange(len(points)) if indices is None else np.asarray(indices)

    exposure, signal, photo_var, total_var, dark_var = [], [], [], [], []
    for i in order:
        point = points[int(i)]
        mean_lit, mean_dark, var_lit, var_dark = point.stats(dataset.analysis_fraction)
        exposure.append(point.exposure_us)
        signal.append(mean_lit - mean_dark)
        photo_var.append(var_lit - var_dark)
        total_var.append(var_lit)
        dark_var.append(var_dark)

    exposure_a = np.array(exposure, dtype=np.float64)
    signal_a = np.array(signal, dtype=np.float64)
    photo_var_a = np.array(photo_var, dtype=np.float64)
    total_var_a = np.array(total_var, dtype=np.float64)
    dark_var_a = np.array(dark_var, dtype=np.float64)

    # Sort by exposure so the curve is monotonic in the independent variable,
    # regardless of how the resample scrambled it.
    sort = np.argsort(exposure_a, kind="stable")
    exposure_a, signal_a = exposure_a[sort], signal_a[sort]
    photo_var_a, total_var_a, dark_var_a = (
        photo_var_a[sort],
        total_var_a[sort],
        dark_var_a[sort],
    )

    saturation_index = int(np.argmax(total_var_a))
    return PTCCurve(
        exposure_us=exposure_a,
        signal_dn=signal_a,
        photo_variance_dn2=photo_var_a,
        total_variance_dn2=total_var_a,
        dark_variance_dn2=dark_var_a,
        saturation_index=saturation_index,
    )


def _box_blur(image: NDArray, size: int) -> NDArray:
    """Separable moving average, so PRNU does not read as lamp structure."""
    size = max(int(size) | 1, 3)
    padded = np.pad(image, size // 2, mode="edge")
    kernel = np.ones(size) / size
    smoothed = np.apply_along_axis(
        lambda row: np.convolve(row, kernel, mode="valid"), 1, padded
    )
    return np.apply_along_axis(
        lambda col: np.convolve(col, kernel, mode="valid"), 0, smoothed
    )


def _derive_all(curve: PTCCurve, read_noise_dn: float) -> dict[str, float]:
    """Every PTC-derived quantity, from one curve. Pure, no uncertainty.

    Kept as one function so the bootstrap can evaluate the whole chain per
    resample and preserve the correlations between its outputs.
    """
    mask = curve.fit_mask()
    if np.count_nonzero(mask) < 3:
        raise ValueError("fewer than 3 usable points below the fit ceiling")
    if read_noise_dn <= 0:
        # A resample that jittered read noise to zero or below is physically
        # impossible. Discard the draw rather than clamping, which would put a
        # near-infinite dynamic range into the distribution.
        raise ValueError("non-positive read noise in this resample")

    # --- system gain: slope of variance against mean ---
    gain, gain_intercept, _, _ = fit_line(
        curve.signal_dn[mask], curve.photo_variance_dn2[mask]
    )
    if gain <= 0:
        raise ValueError("non-positive system gain; the sweep is not photon-limited")

    if not curve.reached_saturation:
        raise ValueError(
            "the sweep never reached a response plateau, so full well is not "
            "bracketed by the data"
        )

    saturation_dn = curve.saturation_signal_dn
    full_well_e = saturation_dn / gain
    read_noise_e = read_noise_dn / gain
    knee_width = saturation_dn - curve.variance_peak_signal_dn

    # Dynamic range: note K cancels analytically. Computing it from the
    # electron values anyway keeps one code path, and the bootstrap reproduces
    # the cancellation on its own.
    dynamic_range = full_well_e / read_noise_e if read_noise_e > 0 else math.nan
    dynamic_range_db = 20.0 * math.log10(dynamic_range) if dynamic_range > 0 else math.nan

    # Absolute sensitivity threshold: the signal at which SNR reaches 1.
    # Solving SNR = mu / sqrt(sigma_read^2 + mu) = 1 for mu.
    threshold_e = read_noise_e + math.sqrt(read_noise_e**2 + 0.25) + 0.5

    snr_max = math.sqrt(full_well_e) if full_well_e > 0 else math.nan

    # --- linearity: signal against exposure over the central range ---
    low, high = LINEARITY_RANGE
    lin_mask = (curve.signal_dn >= low * saturation_dn) & (
        curve.signal_dn <= high * saturation_dn
    )
    if np.count_nonzero(lin_mask) >= 3:
        slope, intercept, _, _ = fit_line(
            curve.exposure_us[lin_mask], curve.signal_dn[lin_mask]
        )
        fitted = slope * curve.exposure_us[lin_mask] + intercept
        with np.errstate(divide="ignore", invalid="ignore"):
            deviation = 100.0 * (curve.signal_dn[lin_mask] - fitted) / fitted
        deviation = deviation[np.isfinite(deviation)]
        linearity_min = float(np.min(deviation)) if deviation.size else math.nan
        linearity_max = float(np.max(deviation)) if deviation.size else math.nan
    else:
        linearity_min = linearity_max = math.nan

    return {
        "system_gain_dn_per_e": gain,
        "ptc_intercept_dn2": gain_intercept,
        "saturation_dn": saturation_dn,
        "saturation_knee_dn": knee_width,
        "full_well_e": full_well_e,
        "read_noise_e": read_noise_e,
        "dynamic_range": dynamic_range,
        "dynamic_range_db": dynamic_range_db,
        "sensitivity_threshold_e": threshold_e,
        "snr_max": snr_max,
        "linearity_error_min_pct": linearity_min,
        "linearity_error_max_pct": linearity_max,
    }


def analyze_bootstrap(
    dataset: PTCDataset,
    read_noise_dn: Estimate,
    n_resamples: int = DEFAULT_RESAMPLES,
    seed: int = 0,
) -> dict[str, BootstrapResult]:
    """Raw resample distributions of every photon-transfer quantity.

    Every resample redraws the sweep points *and* jitters the read noise within
    its own uncertainty, then re-runs the whole derivation. Quantities sharing
    an input therefore share its fluctuations -- which is what makes the ``1/K``
    in ``full_well`` and ``read_noise`` cancel when their ratio is taken.

    Exposed separately from :func:`analyze` so that the correlation itself can
    be inspected and tested, rather than only its consequences.
    """
    n_points = len(dataset.points)
    read_noise_value = read_noise_dn.value
    read_noise_u = read_noise_dn.u if math.isfinite(read_noise_dn.u) else 0.0

    def compute(rng) -> dict[str, float]:
        if is_identity(rng):
            curve = build_curve(dataset)
            noise = read_noise_value
        else:
            curve = build_curve(dataset, rng.integers(0, n_points, size=n_points))
            noise = read_noise_value + rng.normal(0.0, read_noise_u)
        return _derive_all(curve, noise)

    return bootstrap_many(compute, n_resamples=n_resamples, seed=seed)


def analyze(
    dataset: PTCDataset,
    read_noise_dn: Estimate,
    n_resamples: int = DEFAULT_RESAMPLES,
    seed: int = 0,
) -> dict[str, Estimate]:
    """Derive the full photon-transfer family with correlated uncertainties."""
    results = analyze_bootstrap(dataset, read_noise_dn, n_resamples, seed)

    drift = dataset.source_drift_fraction()
    curve = build_curve(dataset)
    saturation_dn = curve.saturation_signal_dn

    # Type B: quantization on both PTC axes, expressed on each metric's scale.
    quantization_on_gain = ErrorTerm(
        name="quantization",
        contribution=(QUANTIZATION_U_DN**2)
        / max(saturation_dn * FIT_CEILING, 1e-9),
        kind="B",
        note="uniform 1 DN rounding on the variance axis, 1/sqrt(12)",
    )

    # Type B: measured lamp drift, applied where it actually bites.
    drift_terms: dict[str, list[ErrorTerm]] = {}
    if drift is not None and abs(drift) > 0:
        for key, scale in (
            ("linearity_error_min_pct", 100.0),
            ("linearity_error_max_pct", 100.0),
        ):
            drift_terms[key] = [
                ErrorTerm(
                    name="source drift (measured)",
                    contribution=abs(drift) * scale,
                    kind="B",
                    note=(
                        f"lamp changed by {drift * 100:+.2f}% between the first "
                        "sweep point and its revisit at the end"
                    ),
                )
            ]

    units = {
        "system_gain_dn_per_e": "DN/e-",
        "ptc_intercept_dn2": "DN^2",
        "saturation_dn": "DN",
        "saturation_knee_dn": "DN",
        "full_well_e": "e-",
        "read_noise_e": "e-",
        "dynamic_range": "x",
        "dynamic_range_db": "dB",
        "sensitivity_threshold_e": "e-",
        "snr_max": "x",
        "linearity_error_min_pct": "%",
        "linearity_error_max_pct": "%",
    }

    estimates: dict[str, Estimate] = {}
    for key, result in results.items():
        type_b = list(drift_terms.get(key, []))
        if key == "system_gain_dn_per_e":
            type_b.append(quantization_on_gain)
        estimates[key] = estimate_from_bootstrap(
            result,
            unit=units.get(key, ""),
            type_b=type_b,
            n_resamples=n_resamples,
            fit_points=int(np.count_nonzero(curve.fit_mask())),
            saturation_index=curve.saturation_index,
        )

    if drift is None:
        for key in ("linearity_error_min_pct", "linearity_error_max_pct"):
            estimates[key] = estimates[key].degraded(
                "no revisit point in the sweep, so lamp drift is unquantified "
                "and not included in this uncertainty"
            )

    estimates["source_drift_pct"] = (
        Estimate.exact(drift * 100.0, "%", measured=True)
        if drift is not None
        else Estimate.not_measured(
            "%", "sweep carried no revisit point; re-run with revisit enabled"
        )
    )

    _apply_uniformity_caveat(dataset, estimates)
    return estimates


def _apply_uniformity_caveat(dataset: PTCDataset, estimates: dict[str, Estimate]) -> None:
    """Measure lamp uniformity and flag what it biases.

    Saturation is located by the turnover of the temporal variance. When the
    illumination is not flat, the bright part of the field clips while the rest
    is still responding, the turnover happens early, and full well -- along with
    everything derived from it -- reads low. The bias is one-sided, so it is
    reported as a direction rather than folded into a symmetric uncertainty.
    """
    uniformity = dataset.illumination_uniformity()
    estimates["illumination_uniformity_pct"] = Estimate.exact(
        uniformity * 100.0 if math.isfinite(uniformity) else math.nan,
        "%",
        note=(
            "peak-to-peak illumination variation across the analysis region. "
            f"EMVA 1288 asks for under {UNIFORMITY_LIMIT * 100:.0f}%; above that, "
            "full well and dynamic range are biased low"
        ),
    )

    if not math.isfinite(uniformity) or uniformity <= UNIFORMITY_LIMIT:
        return

    reason = (
        f"illumination varies by {uniformity * 100:.1f}% across the analysis "
        f"region, above the {UNIFORMITY_LIMIT * 100:.0f}% this measurement "
        "assumes. The brightest pixels saturate first, so the variance turns "
        "over early and this figure is biased LOW. Improve the diffuser or "
        "reduce the analysis region"
    )
    for key in ("saturation_dn", "full_well_e", "dynamic_range", "dynamic_range_db", "snr_max"):
        if key in estimates and estimates[key].is_measured:
            estimates[key] = estimates[key].degraded(reason)


def snr_curve(dataset: PTCDataset, system_gain: float, read_noise_dn: float) -> dict[str, NDArray]:
    """Measured SNR against signal, with the shot-noise-limited ideal alongside.

    The gap between the two curves is the whole story: where they coincide the
    camera is as good as physics permits and no upgrade helps; where they
    diverge, something in the camera is responsible and can in principle be
    fixed.
    """
    curve = build_curve(dataset)
    signal_e = curve.signal_dn / system_gain
    total_noise_dn = np.sqrt(np.maximum(curve.total_variance_dn2, 1e-12))
    measured = np.where(total_noise_dn > 0, curve.signal_dn / total_noise_dn, np.nan)
    ideal = np.sqrt(np.maximum(signal_e, 0.0))
    read_limited = signal_e / np.sqrt(
        np.maximum(signal_e + (read_noise_dn / system_gain) ** 2, 1e-12)
    )
    return {
        "signal_e": signal_e,
        "snr_measured": measured,
        "snr_shot_limited": ideal,
        "snr_read_plus_shot": read_limited,
    }


def unity_gain_point(gain_db: NDArray, system_gain_dn_per_e: NDArray) -> float:
    """Analog gain at which the conversion factor reaches 1 DN per electron.

    Past this point one electron already moves the ADC by a full code, so the
    quantization step is no longer what limits you -- further analog gain
    amplifies signal and noise identically while shrinking the electron-referred
    full well. It is the clearest "this knob has stopped helping" number in the
    report, and most cameras are run well past it.
    """
    gains = as_float(gain_db).ravel()
    conversions = as_float(system_gain_dn_per_e).ravel()
    if gains.size < 2:
        return math.nan
    crossings = np.where(conversions >= 1.0)[0]
    if crossings.size == 0:
        # Extrapolate along the log-linear trend of gain in dB.
        slope, intercept, _, _ = fit_line(gains, np.log10(np.maximum(conversions, 1e-12)))
        if slope <= 0:
            return math.nan
        return float(-intercept / slope)
    index = int(crossings[0])
    if index == 0:
        return float(gains[0])
    x0, x1 = gains[index - 1], gains[index]
    y0, y1 = conversions[index - 1], conversions[index]
    if y1 == y0:
        return float(x1)
    return float(x0 + (1.0 - y0) * (x1 - x0) / (y1 - y0))


def read_noise_from_darks(
    dark_stack: NDArray, system_gain: Estimate | None = None
) -> tuple[Estimate, Estimate]:
    """Temporal read noise in DN, and in electrons when a gain is supplied.

    Returns ``(read_noise_dn, read_noise_e)``. The electron figure inherits K's
    uncertainty, which usually dominates it -- exactly the kind of thing the
    ranked error budget is there to make visible.
    """
    measured_variance = stack_temporal_variance(dark_stack)
    n_frames = dark_stack.shape[0]
    n_pixels = int(np.prod(dark_stack.shape[1:]))

    # Rounding to integer DN adds a known 1/12 DN^2 of variance on top of the
    # sensor's own noise. That is a bias, not an uncertainty, so it is
    # subtracted rather than carried. What remains uncertain is only how well
    # the uniform-quantization model holds, and it holds well precisely when
    # the noise is large enough to dither the ADC itself.
    corrected_variance = measured_variance - QUANTIZATION_U_DN**2
    sigma_dn = math.sqrt(max(corrected_variance, 0.0))

    # Standard error of a standard deviation from N samples per pixel, averaged
    # over independent pixels.
    dof = max((n_frames - 1) * n_pixels, 1)
    stat_u = sigma_dn / math.sqrt(2.0 * dof)

    # 10% of the correction itself: negligible when the noise is well sampled,
    # and growing exactly when the model starts to fail.
    quantization_u = 0.1 * QUANTIZATION_U_DN**2 / max(2.0 * sigma_dn, 1e-9)

    dn_estimate = Estimate.from_terms(
        value=sigma_dn,
        terms=[
            ErrorTerm("temporal statistic", stat_u, "A", f"{n_frames} frames x {n_pixels} px"),
            ErrorTerm(
                "quantization model",
                quantization_u,
                "B",
                "residual uncertainty after subtracting the 1/12 DN^2 rounding variance",
            ),
        ],
        unit="DN",
        n_frames=n_frames,
        measured_variance_dn2=measured_variance,
    )

    if sigma_dn < 0.5:
        dn_estimate = dn_estimate.degraded(
            f"read noise is {sigma_dn:.2f} DN, below half a quantization step. "
            "The ADC cannot resolve the noise it is measuring, so this figure "
            "is a lower bound. Raise gain until read noise exceeds ~1 DN."
        )

    if system_gain is None or not system_gain.is_measured:
        return dn_estimate, Estimate.not_measured(
            "e-", "system gain not available; run the photon-transfer block"
        )

    gain = system_gain.value
    value_e = sigma_dn / gain
    u_from_dn = dn_estimate.u / gain
    u_from_gain = value_e * system_gain.relative_u
    electron_estimate = Estimate.from_terms(
        value=value_e,
        terms=[
            ErrorTerm("read noise in DN", u_from_dn, "A", "temporal statistic"),
            ErrorTerm(
                "system gain K",
                u_from_gain,
                "A",
                "K's own uncertainty, propagated through sigma_e = sigma_DN / K",
            ),
        ],
        unit="e-",
    )
    status, reason = (
        (Status.DEGRADED, system_gain.reason)
        if system_gain.status is Status.DEGRADED
        else (Status.OK, "")
    )
    return dn_estimate, (
        electron_estimate if status is Status.OK else electron_estimate.degraded(reason)
    )
