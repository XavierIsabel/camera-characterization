"""The fitted noise model, and the regime analysis built on it.

Every term below is measured elsewhere in the tool; this module only composes
them. Total noise at a pixel holding ``mu_e`` photoelectrons after an exposure
of ``t`` seconds::

    sigma_total^2 = sigma_read^2 + mu_e + I_d * t + (PRNU * mu_e)^2 + DSNU^2
                    ----------    ----   -------   ---------------   ------
                    read          shot   dark      photo FPN         dark FPN

Read the terms by how they scale, because that is what decides which knob helps:

* ``sigma_read^2`` is **constant**. Nothing you do to the light changes it. It
  dominates in the dark, and it is the only term a better camera can remove
  outright.
* ``mu_e`` grows **linearly** with signal, so SNR grows as its square root.
  This is the shot noise of the light itself -- not a camera defect, and not
  removable by any camera. Where this dominates you are at the physics limit.
* ``I_d * t`` grows with **time, not brightness**. It sets a limit on exposure
  length rather than on scene brightness, and it is the term cooling attacks.
* ``(PRNU * mu_e)^2`` grows as the **square** of the signal, so its
  contribution to SNR is constant: ``SNR -> 1 / PRNU`` and stays there. More
  light does not help. More averaging does not help either, because the pattern
  is frozen. Only flat-fielding helps.

The crossovers between these regimes are simple algebra and they are the most
useful numbers the tool produces, because they say which part of your operating
range is limited by physics and which by the hardware.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from camchar.core.uncertainty import Estimate

Regime = Literal["read", "shot", "dark", "photo_fpn", "dark_fpn", "saturated"]

#: Order used to name the dominant term. Purely for display.
REGIME_LABELS: dict[str, str] = {
    "read": "read-noise limited",
    "shot": "shot-noise limited (physics floor)",
    "dark": "dark-current limited",
    "photo_fpn": "fixed-pattern limited",
    "dark_fpn": "dark fixed-pattern limited",
    "saturated": "saturated",
}


@dataclass(frozen=True)
class CameraModel:
    """Measured parameters, in electrons, sufficient to predict any exposure."""

    read_noise_e: float
    full_well_e: float
    dark_current_e_per_s: float
    prnu_fraction: float
    dsnu_e: float
    system_gain_dn_per_e: float
    bit_depth: int = 12
    #: Quantum efficiency, if a calibrated source was ever available. Only the
    #: photon-referred metrics need it; everything else is electron-referred.
    quantum_efficiency: float | None = None
    temperature_c: float | None = None
    source: dict[str, object] = field(default_factory=dict)

    # ---- construction -------------------------------------------------

    @classmethod
    def from_estimates(cls, metrics: dict[str, Estimate], **extra: object) -> CameraModel:
        """Build from the measured metric dictionary, using point values."""

        def value(key: str, default: float = 0.0) -> float:
            estimate = metrics.get(key)
            if estimate is None or not estimate.is_measured:
                return default
            return float(estimate.value)

        return cls(
            read_noise_e=value("read_noise_e", 1.0),
            full_well_e=value("full_well_e", 1.0),
            dark_current_e_per_s=value("dark_current_e_per_s", 0.0),
            prnu_fraction=value("prnu_pct") / 100.0,
            dsnu_e=value("dsnu_e", 0.0),
            system_gain_dn_per_e=value("system_gain_dn_per_e", 1.0),
            **extra,  # type: ignore[arg-type]
        )

    # ---- noise ---------------------------------------------------------

    def noise_components_e(
        self, signal_e: NDArray | float, exposure_s: float
    ) -> dict[str, NDArray]:
        """Each noise term separately, in electrons RMS.

        Returned separately rather than summed because the decomposition *is*
        the deliverable: a stacked plot of these five bands against signal
        level shows which one to attack, without anyone having to be told.
        """
        signal = np.atleast_1d(np.asarray(signal_e, dtype=np.float64))
        clipped = np.minimum(signal, self.full_well_e)
        return {
            "read": np.full_like(clipped, self.read_noise_e),
            "shot": np.sqrt(np.maximum(clipped, 0.0)),
            "dark": np.full_like(
                clipped, math.sqrt(max(self.dark_current_e_per_s * exposure_s, 0.0))
            ),
            "photo_fpn": self.prnu_fraction * clipped,
            "dark_fpn": np.full_like(clipped, self.dsnu_e),
        }

    def total_noise_e(self, signal_e: NDArray | float, exposure_s: float) -> NDArray:
        components = self.noise_components_e(signal_e, exposure_s)
        return np.sqrt(sum(component**2 for component in components.values()))

    def snr(self, signal_e: NDArray | float, exposure_s: float) -> NDArray:
        """Signal-to-noise ratio, with saturation handled honestly.

        Above full well the signal stops growing, so SNR does not keep
        improving -- it flattens and then means nothing at all.
        """
        signal = np.atleast_1d(np.asarray(signal_e, dtype=np.float64))
        clipped = np.minimum(signal, self.full_well_e)
        noise = self.total_noise_e(signal, exposure_s)
        return np.where(noise > 0, clipped / noise, np.nan)

    def snr_after_flat_field(
        self, signal_e: NDArray | float, exposure_s: float, residual_prnu: float = 0.0
    ) -> NDArray:
        """SNR with the fixed-pattern terms suppressed by correction.

        Flat-fielding removes the frozen pattern but not the temporal noise, so
        this is the same model with PRNU and DSNU replaced by whatever residual
        the correction leaves behind. The gap between this and :meth:`snr` is
        the measured value of flat-fielding for this camera.
        """
        corrected = CameraModel(
            read_noise_e=self.read_noise_e,
            full_well_e=self.full_well_e,
            dark_current_e_per_s=self.dark_current_e_per_s,
            prnu_fraction=residual_prnu,
            dsnu_e=0.0,
            system_gain_dn_per_e=self.system_gain_dn_per_e,
            bit_depth=self.bit_depth,
        )
        return corrected.snr(signal_e, exposure_s)

    # ---- regimes -------------------------------------------------------

    def dominant_regime(self, signal_e: float, exposure_s: float) -> Regime:
        if signal_e >= self.full_well_e:
            return "saturated"
        components = self.noise_components_e(signal_e, exposure_s)
        strongest = max(components.items(), key=lambda item: float(item[1][0]))
        return strongest[0]  # type: ignore[return-value]

    def crossovers(self, exposure_s: float) -> dict[str, Estimate]:
        """Signal levels where the limiting noise term changes hands.

        These follow from setting pairs of terms equal:

        * read = shot  at  ``mu_e = sigma_read^2``
        * shot = photo FPN  at  ``mu_e = 1 / PRNU^2``
        * dark = shot  at  ``mu_e = I_d * t``
        """
        read_to_shot = self.read_noise_e**2
        shot_to_fpn = 1.0 / self.prnu_fraction**2 if self.prnu_fraction > 0 else math.inf
        dark_equals_shot = self.dark_current_e_per_s * exposure_s

        shot_limited_low = max(read_to_shot, dark_equals_shot)
        shot_limited_high = min(shot_to_fpn, self.full_well_e)
        if shot_limited_high > shot_limited_low > 0:
            decades = math.log10(shot_limited_high / shot_limited_low)
            span_db = 20.0 * decades
        else:
            span_db = 0.0

        total_db = (
            20.0 * math.log10(self.full_well_e / self.read_noise_e)
            if self.read_noise_e > 0
            else math.nan
        )

        result = {
            "read_shot_crossover_e": Estimate.exact(
                read_to_shot,
                "e-",
                note=(
                    "below this the read noise dominates; more light helps "
                    "enormously and nothing else does"
                ),
            ),
            "shot_fpn_crossover_e": Estimate.exact(
                shot_to_fpn,
                "e-",
                note=(
                    "above this the frozen pattern dominates; neither more light "
                    "nor more averaging improves SNR, only flat-fielding does"
                ),
            ),
            "dark_shot_crossover_e": Estimate.exact(
                dark_equals_shot,
                "e-",
                note=f"dark charge collected in {exposure_s:.4g} s",
            ),
            "shot_limited_span_db": Estimate.exact(
                span_db,
                "dB",
                note="the part of the range where the camera is at the physics limit",
            ),
            "total_range_db": Estimate.exact(total_db, "dB"),
        }
        if math.isfinite(total_db) and total_db > 0:
            result["shot_limited_fraction"] = Estimate.exact(
                100.0 * span_db / total_db,
                "%",
                note=(
                    "share of the camera's dynamic range that is limited by "
                    "photon statistics rather than by the hardware"
                ),
            )
        return result

    def headline_sentence(self, exposure_s: float) -> str:
        """One sentence stating where this camera is at the physics limit."""
        crossings = self.crossovers(exposure_s)
        low = max(self.read_noise_e**2, self.dark_current_e_per_s * exposure_s)
        high = min(
            1.0 / self.prnu_fraction**2 if self.prnu_fraction > 0 else math.inf,
            self.full_well_e,
        )
        span = crossings["shot_limited_span_db"].value
        total = crossings["total_range_db"].value
        if high <= low:
            return (
                "This camera has no shot-noise-limited range at this exposure: "
                "read noise and fixed pattern overlap, so every signal level is "
                "limited by the hardware rather than by photon statistics."
            )
        return (
            f"Shot-noise-limited from {low:.0f} to {high:.0f} e-, which is "
            f"{span:.0f} dB of a {total:.0f} dB total range "
            f"({100 * span / total:.0f}%). Outside that band you are paying for "
            "noise that more light will not fix."
        )

    def regime_map(
        self,
        exposures_s: NDArray,
        photon_rates_e_per_s: NDArray,
    ) -> dict[str, NDArray]:
        """Dominant noise term across the exposure/illumination plane.

        The single figure that answers "what are the limits of this component":
        how much of the operating plane is as good as physics allows, versus
        limited by something a different camera would change.
        """
        exposures = np.asarray(exposures_s, dtype=np.float64)
        rates = np.asarray(photon_rates_e_per_s, dtype=np.float64)
        regimes = list(REGIME_LABELS)
        index_of = {name: i for i, name in enumerate(regimes)}

        grid = np.empty((rates.size, exposures.size), dtype=np.int16)
        snr_grid = np.empty_like(grid, dtype=np.float64)
        for j, exposure in enumerate(exposures):
            signal = rates * exposure
            for i, value in enumerate(signal):
                grid[i, j] = index_of[self.dominant_regime(float(value), float(exposure))]
                snr_grid[i, j] = float(self.snr(float(value), float(exposure))[0])

        return {
            "exposures_s": exposures,
            "photon_rates_e_per_s": rates,
            "regime_index": grid,
            "regime_names": np.array(regimes, dtype=object),
            "snr": snr_grid,
        }


@dataclass(frozen=True)
class Counterfactual:
    """One hypothetical improvement, and its effect on SNR.

    Deliberately not ranked and not recommended. The report draws each as a
    dashed curve beside the measured one; whether a curve that moves at 10 e-
    matters depends on where you work, and only you know that.
    """

    name: str
    description: str
    model: CameraModel


def counterfactuals(model: CameraModel) -> list[Counterfactual]:
    """Standard what-if variants of a measured camera."""
    variants = [
        Counterfactual(
            "read noise halved",
            f"{model.read_noise_e:.2f} -> {model.read_noise_e / 2:.2f} e-. Moves "
            "the faint end only; has no effect above the read/shot crossover.",
            _replace(model, read_noise_e=model.read_noise_e / 2),
        ),
        Counterfactual(
            "PRNU halved",
            f"{model.prnu_fraction * 100:.2f}% -> {model.prnu_fraction * 50:.2f}%. "
            "Raises the ceiling at the bright end; does nothing in the dark. "
            "Flat-fielding achieves the same thing without new hardware.",
            _replace(model, prnu_fraction=model.prnu_fraction / 2),
        ),
        Counterfactual(
            "full well doubled",
            f"{model.full_well_e:.0f} -> {model.full_well_e * 2:.0f} e-. Extends "
            "the top of the range, but only helps if the fixed-pattern ceiling "
            "is not already lower than the new limit.",
            _replace(model, full_well_e=model.full_well_e * 2),
        ),
        Counterfactual(
            "dark current halved",
            f"{model.dark_current_e_per_s:.1f} -> {model.dark_current_e_per_s / 2:.1f} "
            "e-/s, i.e. cooling. Only matters at exposures long enough for dark "
            "charge to compete with the signal.",
            _replace(model, dark_current_e_per_s=model.dark_current_e_per_s / 2),
        ),
    ]
    return variants


def _replace(model: CameraModel, **changes: float) -> CameraModel:
    fields = {
        "read_noise_e": model.read_noise_e,
        "full_well_e": model.full_well_e,
        "dark_current_e_per_s": model.dark_current_e_per_s,
        "prnu_fraction": model.prnu_fraction,
        "dsnu_e": model.dsnu_e,
        "system_gain_dn_per_e": model.system_gain_dn_per_e,
        "bit_depth": model.bit_depth,
        "quantum_efficiency": model.quantum_efficiency,
        "temperature_c": model.temperature_c,
    }
    fields.update(changes)
    return CameraModel(**fields)  # type: ignore[arg-type]


def averaging_floor(model: CameraModel, signal_e: float, n_frames: int) -> dict[str, float]:
    """What averaging ``n_frames`` can and cannot remove.

    The blunt demonstration that fixed-pattern noise is untouched by averaging.
    Temporal terms fall by sqrt(N); PRNU and DSNU do not move at all.
    """
    temporal_sq = (
        model.read_noise_e**2 + min(signal_e, model.full_well_e)
    )
    frozen_sq = (model.prnu_fraction * min(signal_e, model.full_well_e)) ** 2 + model.dsnu_e**2

    single = math.sqrt(temporal_sq + frozen_sq)
    averaged = math.sqrt(temporal_sq / n_frames + frozen_sq)
    ideal = math.sqrt((temporal_sq + frozen_sq) / n_frames)
    return {
        "single_frame_noise_e": single,
        "averaged_noise_e": averaged,
        "if_all_noise_averaged_e": ideal,
        "achieved_improvement": single / averaged if averaged > 0 else math.nan,
        "ideal_improvement": math.sqrt(n_frames),
        "frozen_floor_e": math.sqrt(frozen_sq),
    }
