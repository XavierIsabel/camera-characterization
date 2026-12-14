"""Spatial spectrograms: splitting fixed-pattern noise into its causes.

DSNU tells you *how much* fixed-pattern noise there is. This module tells you
*what kind*, which is what decides whether anything can be done about it.

The method is EMVA 1288's: take the mean dark (or flat) frame, and compute
power spectra along rows and along columns. Different physical origins land in
different places:

* **White, flat spectrum** -- genuine pixel-to-pixel variation. Nothing to fix;
  it is a property of the silicon.
* **A spike at zero frequency in the column spectrum** -- column-wise offsets.
  Classic CMOS: each column has its own amplifier and ADC, and they do not
  match exactly. Removable by a column-offset calibration, cheaply.
* **Row-wise structure** -- readout or supply behaviour that changes between
  rows, often correlated with the row-address timing.
* **Discrete spikes at nonzero frequency** -- interference. A switching supply,
  a USB transfer clock, or a nearby motor drive coupling into the analog chain.
  These have a fix that no amount of image processing can match: find the
  coupling path and break it. Their frequency is the clue, which is why this
  module reports peak frequencies rather than just amplitudes.

Reading the result: the white floor is what you are stuck with; everything
above it has a cause and therefore a possible remedy.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from camchar.core.uncertainty import Estimate
from camchar.metrics.common import as_float

#: A periodogram bin this many times the white floor is structure, not chance:
#: a chi-squared bin exceeds ~5x its mean rarely enough not to fill with noise.
PEAK_OVER_FLOOR = 5.0


@dataclass(frozen=True)
class SpectrumPeak:
    """One coherent structure standing above the white floor."""

    frequency_cycles_per_pixel: float
    period_pixels: float
    amplitude_dn: float
    prominence_over_floor: float

    def to_dict(self) -> dict[str, float]:
        return {
            "frequency_cycles_per_pixel": self.frequency_cycles_per_pixel,
            "period_pixels": self.period_pixels,
            "amplitude_dn": self.amplitude_dn,
            "prominence_over_floor": self.prominence_over_floor,
        }


@dataclass(frozen=True)
class SpectrogramResult:
    """Power spectra along both axes, with the structure they contain."""

    axis: str  # "horizontal" (along rows) or "vertical" (along columns)
    frequency: NDArray
    power_dn2: NDArray
    white_floor_dn: float
    peaks: tuple[SpectrumPeak, ...]

    @property
    def structured_fraction(self) -> float:
        """Share of the total fixed-pattern power that is *not* white.

        The single most actionable number here: it is the fraction of the fixed
        pattern that has an identifiable cause, and therefore a possible fix.
        """
        total = float(np.sum(self.power_dn2))
        if total <= 0:
            return 0.0
        white = self.white_floor_dn**2 * self.power_dn2.size
        return float(max(0.0, min(1.0, (total - white) / total)))

    def to_dict(self) -> dict[str, object]:
        return {
            "axis": self.axis,
            "white_floor_dn": self.white_floor_dn,
            "structured_fraction": self.structured_fraction,
            "peaks": [p.to_dict() for p in self.peaks],
            "frequency": self.frequency.tolist(),
            "power_dn2": self.power_dn2.tolist(),
        }


def spectrogram(
    mean_frame: NDArray, axis: str = "horizontal", max_peaks: int = 5
) -> SpectrogramResult:
    """Power spectrum of a mean frame along one axis.

    ``"horizontal"`` transforms along rows and averages the resulting spectra
    over all rows, which exposes column-to-column structure. ``"vertical"``
    does the reverse and exposes row-to-row structure.
    """
    image = as_float(mean_frame)
    image = image - float(np.mean(image))

    if axis == "horizontal":
        lines = image
    elif axis == "vertical":
        lines = image.T
    else:
        raise ValueError(f"axis must be 'horizontal' or 'vertical', got {axis!r}")

    n = lines.shape[1]
    if n < 8:
        raise ValueError(f"need at least 8 samples along {axis}, got {n}")

    # Average the periodogram over lines: incoherent structure averages down,
    # coherent structure (present in every line) does not.
    spectra = np.abs(np.fft.rfft(lines, axis=1)) ** 2 / n
    power = np.mean(spectra, axis=0)
    frequency = np.fft.rfftfreq(n, d=1.0)

    # The white floor is the median of the spectrum: robust to the handful of
    # bins carrying coherent structure, which is exactly what we want to exclude
    # from the estimate of what is irreducible.
    floor_power = float(np.median(power[1:])) if power.size > 1 else 0.0
    white_floor_dn = math.sqrt(max(floor_power, 0.0))

    peaks = _find_peaks(frequency, power, floor_power, max_peaks)
    return SpectrogramResult(
        axis=axis,
        frequency=frequency,
        power_dn2=power,
        white_floor_dn=white_floor_dn,
        peaks=peaks,
    )


def _find_peaks(
    frequency: NDArray, power: NDArray, floor_power: float, max_peaks: int
) -> tuple[SpectrumPeak, ...]:
    """Bins standing well above the white floor, strongest first."""
    if floor_power <= 0:
        return ()
    candidates = np.nonzero(power > PEAK_OVER_FLOOR * floor_power)[0]
    candidates = candidates[candidates > 0]  # DC is handled by the mean subtraction
    if candidates.size == 0:
        return ()

    order = candidates[np.argsort(power[candidates])[::-1]][:max_peaks]
    peaks = []
    for index in order:
        freq = float(frequency[index])
        peaks.append(
            SpectrumPeak(
                frequency_cycles_per_pixel=freq,
                period_pixels=(1.0 / freq if freq > 0 else math.inf),
                amplitude_dn=math.sqrt(max(float(power[index]), 0.0)),
                prominence_over_floor=float(power[index] / floor_power),
            )
        )
    return tuple(peaks)


def decompose_fpn(mean_frame: NDArray) -> dict[str, Estimate]:
    """Split fixed-pattern noise into row, column and residual pixel terms.

    A direct decomposition in the image domain, complementary to the spectra:
    the row term is the spread of row means, the column term the spread of
    column means, and the pixel term whatever remains once both are removed.
    Because the three are orthogonal by construction their variances add, so
    their shares of the total are directly comparable.
    """
    image = as_float(mean_frame)
    grand_mean = float(np.mean(image))

    row_means = np.mean(image, axis=1, keepdims=True)
    column_means = np.mean(image, axis=0, keepdims=True)

    row_effect = row_means - grand_mean
    column_effect = column_means - grand_mean
    residual = image - row_means - column_means + grand_mean

    row_var = float(np.var(row_effect, ddof=1))
    column_var = float(np.var(column_effect, ddof=1))
    pixel_var = float(np.var(residual, ddof=1))
    total_var = row_var + column_var + pixel_var

    def share(component: float) -> float:
        return 100.0 * component / total_var if total_var > 0 else 0.0

    return {
        "fpn_row_dn": Estimate.exact(
            math.sqrt(max(row_var, 0.0)),
            "DN",
            note=f"{share(row_var):.1f}% of fixed-pattern variance; readout/timing",
        ),
        "fpn_column_dn": Estimate.exact(
            math.sqrt(max(column_var, 0.0)),
            "DN",
            note=(
                f"{share(column_var):.1f}% of fixed-pattern variance; per-column "
                "amplifier and ADC mismatch, removable by a column calibration"
            ),
        ),
        "fpn_pixel_dn": Estimate.exact(
            math.sqrt(max(pixel_var, 0.0)),
            "DN",
            note=(
                f"{share(pixel_var):.1f}% of fixed-pattern variance; genuine "
                "pixel-to-pixel variation, irreducible without a per-pixel map"
            ),
        ),
        "fpn_total_dn": Estimate.exact(math.sqrt(max(total_var, 0.0)), "DN"),
    }
