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
from camchar.metrics.common import as_float, excess_kurtosis, fit_line, robust_sigma
from camchar.metrics.frame_stack import FrameStack

#: Frames needed before a per-pixel sigma is steady enough to show a distribution.
MIN_FRAMES_FOR_DISTRIBUTION = 8
#: Robust sigmas above typical at which a pixel counts as noisy.
NOISY_PIXEL_SIGMAS = 5.0
#: Excess kurtosis above which the noise is not one Gaussian population.
HEAVY_TAIL_KURTOSIS = 1.0
#: Temperature span from self-heating below which the doubling fit is weak.
MIN_TEMPERATURE_SPAN_C = 5.0


def dark_offset(dark_frames: NDArray) -> Estimate:
    """The pedestal the camera reports with no light, in DN.

    Cameras deliberately sit above zero so that the noise distribution is not
    truncated. How much headroom that pedestal actually provides is checked by
    :func:`camchar.metrics.digital.black_level_clipping`.
    """
    darks = FrameStack(dark_frames)
    n_pixels = darks.mean.size
    temporal_sigma = math.sqrt(max(float(np.mean(darks.noise_variance)), 0.0))
    return Estimate.from_terms(
        value=float(np.mean(darks.mean)),
        terms=[
            ErrorTerm(
                "mean of N samples",
                temporal_sigma / math.sqrt(darks.count * n_pixels),
                "A",
                f"{darks.count} frames x {n_pixels} px",
            )
        ],
        unit="DN",
        n_frames=darks.count,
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
        return Estimate.not_measured("e-/s", "dark ramp needs at least 3 exposure points")
    slope_dn_per_s, _intercept, slope_u, _ = fit_line(exposures, means)
    return dark_current_from_slope(slope_dn_per_s, slope_u, system_gain, temperature_c)


def dark_current_from_slope(
    slope_dn_per_s: float,
    slope_u: float,
    system_gain: Estimate,
    temperature_c: float | None = None,
) -> Estimate:
    """Dark current in e-/s from the dark ramp's slope in DN/s: ``I_d = slope / K``."""
    if not system_gain.is_measured:
        return Estimate.not_measured(
            "e-/s", "system gain not available; run the photon-transfer block"
        )
    value = slope_dn_per_s / system_gain.value
    estimate = Estimate.from_terms(
        value=value,
        terms=[
            ErrorTerm("ramp fit", abs(slope_u / system_gain.value), "A", "slope standard error"),
            ErrorTerm(
                "system gain K",
                abs(value) * system_gain.relative_u,
                "A",
                "K propagated through I_d = slope / K",
            ),
        ],
        unit="e-/s",
        temperature_c=temperature_c,
    )
    if temperature_c is None:
        return estimate.degraded(
            "no sensor temperature was recorded with the dark ramp. Dark "
            "current roughly doubles every 6-8 C, so an untagged figure "
            "is ambiguous by a large factor"
        )
    return estimate


def dark_current_doubling_temperature(temperatures_c: NDArray, dark_currents: NDArray) -> Estimate:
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
    if span < MIN_TEMPERATURE_SPAN_C:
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
    darks = FrameStack(dark_frames)
    if darks.count < MIN_FRAMES_FOR_DISTRIBUTION:
        return {
            "read_noise_typical_dn": Estimate.not_measured(
                "DN",
                f"need at least {MIN_FRAMES_FOR_DISTRIBUTION} frames to characterize "
                "the noise distribution",
            )
        }

    pixel_sigmas = np.sqrt(darks.noise_variance).ravel()
    n_pixels = pixel_sigmas.size

    typical = float(np.median(pixel_sigmas))
    rms = float(np.sqrt(np.mean(pixel_sigmas**2)))
    spread = robust_sigma(pixel_sigmas)
    p999 = float(np.percentile(pixel_sigmas, 99.9))
    kurtosis = excess_kurtosis(pixel_sigmas)

    # Per-pixel sigma from n frames is itself uncertain by sigma/sqrt(2(n-1)),
    # which sets how far out a pixel must sit before it counts as anomalous.
    per_pixel_u = typical / math.sqrt(2.0 * (darks.count - 1))
    noisy_threshold = typical + NOISY_PIXEL_SIGMAS * max(spread, per_pixel_u)
    noisy_fraction = float(np.count_nonzero(pixel_sigmas > noisy_threshold)) / n_pixels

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

    if kurtosis > HEAVY_TAIL_KURTOSIS:
        result["read_noise_typical_dn"] = result["read_noise_typical_dn"].degraded(
            f"the per-pixel noise distribution has excess kurtosis {kurtosis:.1f}, "
            "so it is not a single Gaussian population. A subpopulation of "
            "pixels (random telegraph signal is the usual cause) is noisier "
            "than this figure suggests; read it together with the 99.9th "
            "percentile"
        )
    return result
