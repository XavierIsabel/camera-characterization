"""Dark-side metrics: offset, dark current, and the shape of the read noise.

Everything here is measured with the lens capped, so it describes what the
camera contributes to an image before any light arrives. Two of these metrics
are the ones that decide your working limits at the faint end: read noise sets
the smallest signal you can distinguish in a single frame, and dark current
sets how long you may integrate before the sensor's own thermal signal starts
competing with the scene.

The read-noise *distribution* deserves its own metric rather than being
summarized by one sigma. CMOS pixels each have their own source-follower
transistor, and a minority of them exhibit random telegraph signal -- the
transistor traps and releases a charge carrier, so the pixel flips between two
or three discrete output levels. Those pixels are not described by a Gaussian
at all. An RMS read noise that looks respectable can still hide a population of
pixels that are individually several times worse, and in a photometric
measurement those pixels are where the outliers come from.
"""

from __future__ import annotations

import math

import numpy as np
from numpy.typing import NDArray

from camchar.core.uncertainty import ErrorTerm, Estimate
from camchar.metrics.common import (
    as_float,
    excess_kurtosis,
    fit_line,
    per_pixel_temporal_sigma,
    robust_sigma,
    stack_mean,
    stack_temporal_variance,
)


def dark_offset(dark_frames: NDArray) -> Estimate:
    """The pedestal the camera reports with no light, in DN.

    Cameras deliberately sit above zero so that the noise distribution is not
    truncated. How much headroom that pedestal actually provides is checked by
    :func:`camchar.metrics.digital.black_level_clipping`.
    """
    frames = as_float(dark_frames)
    mean = float(np.mean(frames))
    n_samples = frames.size
    temporal = math.sqrt(max(stack_temporal_variance(frames), 0.0))
    return Estimate.from_terms(
        value=mean,
        terms=[
            ErrorTerm(
                "mean of N samples",
                temporal / math.sqrt(max(n_samples, 1)),
                "A",
                f"{frames.shape[0]} frames x {int(np.prod(frames.shape[1:]))} px",
            )
        ],
        unit="DN",
        n_frames=int(frames.shape[0]),
    )


def dark_current(
    exposures_s: NDArray,
    mean_dn: NDArray,
    system_gain: Estimate,
    temperature_c: float | None = None,
) -> Estimate:
    """Thermally generated electrons per second, from the dark ramp.

    The dark signal grows linearly with exposure, so the slope of mean DN
    against exposure time, divided by the system gain, is the dark current.

    **A dark current without its temperature is not a measurement.** Silicon's
    thermal generation roughly doubles every 6-8 degrees, so quoting a figure
    without saying how warm the sensor was leaves it ambiguous by a factor of
    several. The temperature is attached here and the report refuses to show
    the number without it.
    """
    exposures = as_float(exposures_s).ravel()
    means = as_float(mean_dn).ravel()
    if exposures.size < 3:
        return Estimate.not_measured(
            "e-/s", "dark ramp needs at least 3 exposure points"
        )
    if not system_gain.is_measured:
        return Estimate.not_measured(
            "e-/s", "system gain not available; run the photon-transfer block"
        )

    slope_dn_per_s, _intercept, slope_u, _ = fit_line(exposures, means)
    value = slope_dn_per_s / system_gain.value
    terms = [
        ErrorTerm("ramp fit", abs(slope_u / system_gain.value), "A", "slope standard error"),
        ErrorTerm(
            "system gain K",
            abs(value) * system_gain.relative_u,
            "A",
            "K's uncertainty, propagated through I_d = slope / K",
        ),
    ]
    estimate = Estimate.from_terms(
        value=value,
        terms=terms,
        unit="e-/s",
        temperature_c=temperature_c,
        slope_dn_per_s=slope_dn_per_s,
    )
    if temperature_c is None:
        return estimate.degraded(
            "no sensor temperature was recorded with this ramp. Dark current "
            "roughly doubles every 6-8 C, so an untagged figure is ambiguous "
            "by a large factor"
        )
    return estimate


def dark_current_doubling_temperature(
    temperatures_c: NDArray, dark_currents: NDArray
) -> Estimate:
    """Temperature rise that doubles the dark current, in degrees C.

    Measured by exploiting the camera's own self-heating: an uncooled sensor
    warms by roughly 10 C over the first half hour after power-on, which is
    enough of a lever arm to fit a slope without any temperature control at all.

    The fit is on ``log(I_d)`` against temperature, since thermal generation is
    exponential in temperature; the doubling interval is ``log10(2) / slope``.
    """
    temps = as_float(temperatures_c).ravel()
    currents = as_float(dark_currents).ravel()
    valid = np.isfinite(temps) & np.isfinite(currents) & (currents > 0)
    if np.count_nonzero(valid) < 3:
        return Estimate.not_measured(
            "C", "need at least 3 dark-current points at distinct temperatures"
        )

    temps, currents = temps[valid], currents[valid]
    span = float(np.ptp(temps))
    slope, _intercept, slope_u, _ = fit_line(temps, np.log10(currents))
    if slope <= 0:
        return Estimate.invalid(
            "C",
            "dark current did not increase with temperature over this range; "
            "the self-heating lever arm was too small to resolve a trend",
        )

    value = math.log10(2.0) / slope
    u = value * (slope_u / slope)
    estimate = Estimate.from_terms(
        value=value,
        terms=[ErrorTerm("log-linear fit", u, "A", f"{temps.size} points over {span:.1f} C")],
        unit="C",
        temperature_span_c=span,
    )
    if span < 5.0:
        return estimate.degraded(
            f"only {span:.1f} C of temperature span was available from "
            "self-heating; the extrapolation to a doubling interval is weak"
        )
    return estimate


def read_noise_distribution(dark_frames: NDArray) -> dict[str, Estimate]:
    """Shape of the per-pixel read-noise population, not just its RMS.

    Returns the typical (robust) sigma, the RMS sigma, the 99.9th percentile,
    the excess kurtosis, and the fraction of pixels several times noisier than
    typical.

    Read together these answer a question a single number cannot: is the noise
    one well-behaved Gaussian population, or a quiet majority plus a tail of
    misbehaving pixels? The gap between the robust and RMS sigmas is the
    quickest tell, since the RMS is pulled up by the tail while the robust
    estimate is not.
    """
    frames = as_float(dark_frames)
    if frames.shape[0] < 8:
        return {
            "read_noise_typical_dn": Estimate.not_measured(
                "DN", "need at least 8 frames to characterize the noise distribution"
            )
        }

    sigma_map = per_pixel_temporal_sigma(frames)
    flat = sigma_map.ravel()
    n_pixels = flat.size
    n_frames = frames.shape[0]

    typical = robust_sigma(flat) if False else float(np.median(flat))
    rms = float(np.sqrt(np.mean(flat**2)))
    spread = robust_sigma(flat)
    p999 = float(np.percentile(flat, 99.9))
    kurtosis = excess_kurtosis(flat)

    # Per-pixel sigma from n frames is itself uncertain by sigma/sqrt(2(n-1)),
    # which sets how far out a pixel must sit before it counts as anomalous.
    per_pixel_u = typical / math.sqrt(2.0 * (n_frames - 1))
    noisy_threshold = typical + 5.0 * max(spread, per_pixel_u)
    noisy_fraction = float(np.count_nonzero(flat > noisy_threshold)) / n_pixels

    stat_u = typical / math.sqrt(2.0 * max(n_pixels - 1, 1))

    result = {
        "read_noise_typical_dn": Estimate.from_terms(
            value=typical,
            terms=[ErrorTerm("median over pixels", stat_u, "A", f"{n_pixels} pixels")],
            unit="DN",
            note="median per-pixel temporal sigma; the quiet majority",
        ),
        "read_noise_rms_dn": Estimate.from_terms(
            value=rms,
            terms=[ErrorTerm("rms over pixels", stat_u, "A", f"{n_pixels} pixels")],
            unit="DN",
            note="quadrature mean; pulled upward by the tail",
        ),
        "read_noise_p999_dn": Estimate.exact(
            p999, "DN", note="1 pixel in 1000 is at least this noisy"
        ),
        "read_noise_excess_kurtosis": Estimate.exact(
            kurtosis,
            "",
            note="0 for a Gaussian population; positive means heavy tails",
        ),
        "noisy_pixel_fraction": Estimate.exact(
            noisy_fraction * 100.0,
            "%",
            note=f"pixels above {noisy_threshold:.2f} DN, i.e. 5 robust sigma above typical",
        ),
    }

    if kurtosis > 1.0:
        result["read_noise_typical_dn"] = result["read_noise_typical_dn"].degraded(
            f"the per-pixel noise distribution has excess kurtosis {kurtosis:.1f}, "
            "so it is not a single Gaussian population. A subpopulation of "
            "pixels (random telegraph signal is the usual cause) is noisier "
            "than this figure suggests; read it together with the 99.9th "
            "percentile"
        )
    return result


def dark_ramp_means(dark_stacks: dict[float, NDArray]) -> tuple[NDArray, NDArray]:
    """Reduce ``{exposure_s: frames}`` to arrays for :func:`dark_current`."""
    exposures = np.array(sorted(dark_stacks), dtype=np.float64)
    means = np.array(
        [float(np.mean(as_float(dark_stacks[e]))) for e in exposures], dtype=np.float64
    )
    return exposures, means


def dark_signal_map(dark_frames: NDArray) -> NDArray[np.float64]:
    """Per-pixel mean dark frame -- the input to DSNU and defect analysis."""
    return stack_mean(dark_frames)
