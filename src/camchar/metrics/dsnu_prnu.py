"""Fixed-pattern noise: DSNU (dark offsets) and PRNU (sensitivity spread).

These are the *frozen* components of a camera's noise -- the part that is
identical in every frame. That single property is what makes them the most
operationally important numbers in the report, because it means **averaging
does not touch them**. Stack a thousand frames and the temporal noise falls by
a factor of about 32 while DSNU and PRNU sit exactly where they were.

The consequence is a hard ceiling. Once the signal is large enough that PRNU
dominates, SNR stops at roughly ``1 / PRNU`` no matter how bright the scene or
how long you integrate. At 1% PRNU that ceiling is an SNR of 100, which for a
photometric measurement is a 1% floor on precision. The only way past it is
flat-field correction, and whether that works on a given camera is measured
separately in the correction-efficacy block.

Two things must be got right or the numbers are meaningless:

**Remove the temporal residue.** The mean of ``L`` frames still carries
``sigma_temporal^2 / L`` of temporal noise. Left in, it is counted as fixed
pattern. Every statistic here subtracts it.

**Work within pixel classes.** See :mod:`camchar.core.pixel_classes`. On a DoFP
polarization sensor the analyzer mosaic is a 5-10% structure and the PRNU being
measured is about 1%; computing across classes finds the mosaic and calls it
PRNU.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np
from numpy.typing import NDArray

from camchar.core.pixel_classes import PixelClassMap
from camchar.core.uncertainty import ErrorTerm, Estimate
from camchar.metrics.common import (
    as_float,
    fit_low_order_surface,
    spatial_variance_corrected,
    stack_mean,
    stack_temporal_variance,
)
from camchar.metrics.frame_stack import FrameStack

#: Order of the 2-D polynomial used to model the lamp's own falloff. Low enough
#: that it cannot absorb pixel-to-pixel structure, high enough for a real
#: diffuser profile.
ILLUMINATION_ORDER = 2


@dataclass(frozen=True)
class SpatialNoiseResult:
    """Per-class and combined fixed-pattern figures."""

    per_class: dict[str, Estimate]
    combined: Estimate
    #: Standard deviation of the per-class means over their average. Zero for
    #: mono; for DoFP it is the analyzer transmission mismatch *plus* any
    #: polarization in the illumination, which one measurement cannot
    #: separate. Rotating the camera splits them. Not a defect either way.
    cross_class_spread: Estimate

    def to_dict(self) -> dict[str, object]:
        return {
            "per_class": {k: v.to_dict() for k, v in self.per_class.items()},
            "combined": self.combined.to_dict(),
            "cross_class_spread": self.cross_class_spread.to_dict(),
        }


def dsnu(
    dark_frames: NDArray,
    system_gain: Estimate,
    pixel_classes: PixelClassMap | None = None,
) -> SpatialNoiseResult:
    """Dark signal non-uniformity, in electrons.

    The static grain visible in a dark frame: each pixel sits at a slightly
    different offset, and that offset does not move.
    """
    classes = pixel_classes or PixelClassMap.mono()
    frames = classes.crop_to_period(as_float(dark_frames))
    n_frames = frames.shape[0]
    if n_frames < 2:
        raise ValueError("DSNU needs at least 2 dark frames")

    mean_frame = stack_mean(frames)
    temporal_variance = stack_temporal_variance(frames)

    per_class: dict[str, Estimate] = {}
    variances: list[float] = []
    for pixel_class in classes:
        sub_mean = pixel_class.extract(mean_frame)
        sub_temporal = float(np.mean(np.var(pixel_class.extract(frames), axis=0, ddof=1)))
        variance = spatial_variance_corrected(sub_mean, sub_temporal, n_frames)
        variances.append(variance)
        per_class[pixel_class.name] = _spatial_estimate(
            variance,
            sub_mean.size,
            system_gain,
            unit="e-",
            temporal_residue=sub_temporal / n_frames,
            label=f"DSNU, class {pixel_class.name}",
        )

    combined_variance = float(np.mean(variances))
    combined = _spatial_estimate(
        combined_variance,
        int(mean_frame.size / classes.n_classes),
        system_gain,
        unit="e-",
        temporal_residue=temporal_variance / n_frames,
        label="DSNU",
    )

    spread = classes.cross_class_spread(mean_frame)
    cross = (
        Estimate.exact(0.0, "%", note="mono sensor: a single pixel class")
        if classes.is_trivial
        else Estimate.exact(
            spread * 100.0,
            "%",
            note="spread of per-class dark offsets; a mosaic property, not a defect",
        )
    )
    return SpatialNoiseResult(per_class=per_class, combined=combined, cross_class_spread=cross)


def prnu(
    lit_frames: NDArray,
    dark_frames: NDArray,
    pixel_classes: PixelClassMap | None = None,
    correct_illumination: bool = True,
) -> tuple[SpatialNoiseResult, NDArray]:
    """Photo response non-uniformity, as a percentage of the mean signal.

    Returns the result and the fitted illumination surface, so the report can
    show what was removed and the reader can judge whether the separation is
    believable.

    The honesty problem this function has to solve: the spatial spread of a
    flat-field image contains both the sensor's pixel-to-pixel sensitivity
    variation *and* the lamp's own non-uniformity. They are separated on the
    grounds that illumination structure is smooth and low-order while PRNU is
    pixel-to-pixel and white -- so a low-order polynomial surface is fitted and
    divided out. The separation is imperfect by construction: any genuinely
    smooth sensor shading is removed along with the lamp. That is why both the
    raw and corrected figures are reported, and the surface with them.
    """
    classes = pixel_classes or PixelClassMap.mono()
    lit = FrameStack(classes.crop_to_period(lit_frames))
    dark = FrameStack(classes.crop_to_period(dark_frames))
    if lit.count < 2 or dark.count < 2:
        raise ValueError("PRNU needs at least 2 lit and 2 dark frames")

    spreads, lamp = prnu_per_group(lit, dark, classes, correct_illumination)
    signal = lit.mean - dark.mean
    n_pixels = signal.size // classes.n_classes

    per_class: dict[str, Estimate] = {}
    for name, spread in spreads.items():
        per_class[name] = (
            Estimate.invalid("%", "mean signal is not positive; the flat field is unlit or clipped")
            if spread is None
            else _prnu_estimate(
                spread.fraction,
                spread.fixed_variance,
                spread.leftover_noise,
                n_pixels,
                label=f"PRNU, class {name}",
            )
        )
    fractions = [spread.fraction for spread in spreads.values() if spread is not None]

    combined_fraction = float(np.mean(fractions)) if fractions else math.nan
    combined = _prnu_estimate(
        combined_fraction,
        combined_fraction**2 * float(np.mean(signal)) ** 2 if fractions else math.nan,
        0.0,
        int(signal.size / classes.n_classes),
        label="PRNU",
    )

    spread = classes.cross_class_spread(signal)
    cross = (
        Estimate.exact(0.0, "%", note="mono sensor: a single pixel class")
        if classes.is_trivial
        else Estimate.exact(
            spread * 100.0,
            "%",
            note=(
                "spread of per-class mean response. On a polarization sensor "
                "this is the analyzer transmission mismatch AND any "
                "polarization in the illumination, which a single measurement "
                "cannot separate -- rotate the camera about its optical axis "
                "and re-measure to split them. Only the camera term belongs "
                "in a calibration"
            ),
        )
    )
    return (
        SpatialNoiseResult(per_class=per_class, combined=combined, cross_class_spread=cross),
        lamp,
    )


class Spread(NamedTuple):
    fraction: float  # fixed spread between pixels, over their mean signal
    fixed_variance: float
    leftover_noise: float


def prnu_per_group(
    lit: FrameStack, dark: FrameStack, classes: PixelClassMap, correct_illumination: bool = True
) -> tuple[dict[str, Spread | None], NDArray]:
    """PRNU of each pixel group, and the lamp profile that was removed."""
    signal = lit.mean - dark.mean  # light only, dark offsets removed
    lamp = (
        fit_low_order_surface(signal, ILLUMINATION_ORDER)
        if correct_illumination
        else np.ones_like(signal)
    )
    lit_area = np.where(lamp > 0, lamp, np.nan)  # no light, nothing to divide by
    leftover_noise = lit.leftover_noise + dark.leftover_noise

    spreads = {}
    for group in classes:  # 1 group on mono, 4 on colour or polarization
        response, group_lamp = group.extract(signal), group.extract(lit_area)
        sensor = response / group_lamp * np.nanmean(group_lamp)  # lamp removed, brightness kept
        noise = float(np.mean(group.extract(leftover_noise)))
        spreads[group.name] = pixel_spread(sensor, float(response.mean()), noise)
    return spreads, lamp


def pixel_spread(pixels: NDArray, mean_level: float, leftover_noise: float) -> Spread | None:
    """Spread between pixels, minus the part that is only leftover random noise."""
    if mean_level <= 0:
        return None  # unlit or clipped: there is no response to compare
    fixed_variance = float(np.var(pixels, ddof=1)) - leftover_noise
    return Spread(math.sqrt(max(fixed_variance, 0.0)) / mean_level, fixed_variance, leftover_noise)


def prnu_naive_across_classes(lit_frames: NDArray, dark_frames: NDArray) -> float:
    """PRNU computed with no regard for pixel classes -- the wrong way.

    Kept in the library, not just in the tests, because the report shows it
    alongside the correct figure for any non-mono sensor. Seeing an 8% "PRNU"
    collapse to 1% once the mosaic is accounted for is the clearest possible
    demonstration of why the pixel-class rule exists.
    """
    signal = stack_mean(as_float(lit_frames)) - stack_mean(as_float(dark_frames))
    mean_signal = float(np.mean(signal))
    if mean_signal <= 0:
        return math.nan
    return float(np.std(signal, ddof=1) / mean_signal)


def fpn_ceiling_snr(prnu_fraction: float) -> float:
    """The SNR a flat scene cannot exceed once PRNU dominates: ``1 / PRNU``.

    Independent of exposure, illumination and frame averaging. This is the
    number that decides whether flat-fielding is optional housekeeping or the
    thing standing between you and a usable measurement.
    """
    if prnu_fraction <= 0:
        return math.inf
    return 1.0 / prnu_fraction


def _spatial_estimate(
    variance: float,
    n_pixels: int,
    system_gain: Estimate,
    unit: str,
    temporal_residue: float,
    label: str,
) -> Estimate:
    """Package a corrected spatial variance as a sigma in electrons."""
    if not system_gain.is_measured:
        return Estimate.not_measured(
            unit, "system gain not available; run the photon-transfer block"
        )

    sigma_dn = math.sqrt(max(variance, 0.0))
    value = sigma_dn / system_gain.value

    # Standard error of a standard deviation over N independent pixels.
    stat_u = value / math.sqrt(2.0 * max(n_pixels - 1, 1))
    gain_u = value * system_gain.relative_u

    estimate = Estimate.from_terms(
        value=value,
        terms=[
            ErrorTerm("spatial sample", stat_u, "A", f"{n_pixels} pixels in this class"),
            ErrorTerm(
                "system gain K",
                gain_u,
                "A",
                "K's uncertainty, propagated through sigma_e = sigma_DN / K",
            ),
        ],
        unit=unit,
        label=label,
        variance_dn2=variance,
        temporal_residue_dn2=temporal_residue,
    )

    if variance <= 0:
        return estimate.degraded(
            "the temporal-noise correction removed the entire spatial variance, "
            "so the true fixed pattern is below what this many frames can "
            "resolve. Treat as an upper bound and acquire more frames"
        )
    if temporal_residue > 0.5 * variance:
        return estimate.degraded(
            f"the temporal correction accounted for "
            f"{100 * temporal_residue / (variance + temporal_residue):.0f}% of the "
            "raw spatial variance; more frames would tighten this considerably"
        )
    return estimate


def _prnu_estimate(
    fraction: float,
    variance: float,
    temporal_residue: float,
    n_pixels: int,
    label: str,
) -> Estimate:
    if not math.isfinite(fraction):
        return Estimate.invalid("%", "PRNU could not be computed from this flat field")
    value = fraction * 100.0
    stat_u = value / math.sqrt(2.0 * max(n_pixels - 1, 1))
    estimate = Estimate.from_terms(
        value=value,
        terms=[ErrorTerm("spatial sample", stat_u, "A", f"{n_pixels} pixels")],
        unit="%",
        label=label,
        n_pixels=n_pixels,
    )
    if math.isfinite(variance) and variance > 0 and temporal_residue > 0.5 * variance:
        return estimate.degraded(
            "temporal noise dominated the spatial variance; acquire more frames "
            "per level before trusting this PRNU"
        )
    return estimate
