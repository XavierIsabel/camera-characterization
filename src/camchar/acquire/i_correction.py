"""Block I: what survives correction. The "so what" block.

Every other block measures raw behaviour. This one measures what is left after
you apply the corrections you would actually apply in use -- which is what your
system experiences, and the only figure that should influence a decision.

Three things get quantified:

**Does flat-fielding break the PRNU ceiling?** In principle a per-pixel gain
map removes fixed-pattern noise entirely. In practice it removes as much of it
as the map is accurate, and the residual is what limits you. Measured by
building the correction from one set of frames and applying it to an
*independent* set -- correcting frames with a map derived from themselves would
divide out the temporal noise too and report a flattering residual that no real
measurement could reproduce.

**How long does a correction stay valid?** A flat built now and applied now is
the best case. The same flat applied to frames taken later degrades as the
sensor warms and the lamp ages. Comparing the two gives the calibration
cadence, which is a load-bearing operational number and appears on no datasheet.
"""

from __future__ import annotations

import math
import time
from typing import Any

import numpy as np

from camchar.acquire.blocks import Applicability, Block
from camchar.acquire.lamp import Lamp, NullLamp
from camchar.core.run import CharacterizationRun
from camchar.core.uncertainty import Estimate
from camchar.metrics.common import as_float, stack_mean
from camchar.metrics.dsnu_prnu import prnu


class CorrectionEfficacyBlock(Block):
    name = "i_correction"
    title = "Correction efficacy: what dark subtraction and flat-fielding buy"
    tier = 1

    def __init__(self, lamp: Lamp | None = None, revalidate_after_s: float = 120.0) -> None:
        self.lamp = lamp or NullLamp()
        self.revalidate_after_s = revalidate_after_s

    def applicable(self, capabilities) -> Applicability:
        if not self.lamp.can_switch:
            return Applicability.no(
                "needs a switchable lamp to build a flat field and a matching dark"
            )
        return Applicability.yes()

    def acquire(self, camera: Any, run: CharacterizationRun) -> None:
        exposures = run.figures.get("ptc_exposures_us")
        half_index = run.figures.get("ptc_half_index")
        if not exposures or half_index is None:
            return
        exposure = int(exposures[int(half_index)])
        self.set_exposure(camera, exposure)
        n = max(run.config.flat_frames, 8)

        self.lamp.on()
        run.save_frames(self.name, "flat_calib", self.grab(camera, n, settle_frames=3))
        run.save_frames(self.name, "flat_verify", self.grab(camera, n, settle_frames=1))
        self.lamp.off()
        run.save_frames(self.name, "dark_calib", self.grab(camera, n, settle_frames=3))
        run.save_frames(self.name, "dark_verify", self.grab(camera, n, settle_frames=1))
        self.lamp.on()

        # Same settings, later in time: how much the correction decays.
        if self.revalidate_after_s > 0:
            time.sleep(self.revalidate_after_s)
            run.save_frames(
                self.name,
                "flat_later",
                self.grab(camera, n, settle_frames=3),
                delay_s=self.revalidate_after_s,
            )
            self.lamp.off()
            run.save_frames(self.name, "dark_later", self.grab(camera, n, settle_frames=3))
            self.lamp.on()

    def analyze(self, run: CharacterizationRun) -> None:
        try:
            flat_calib = run.load_frames(self.name, "flat_calib")
            flat_verify = run.load_frames(self.name, "flat_verify")
            dark_calib = run.load_frames(self.name, "dark_calib")
            dark_verify = run.load_frames(self.name, "dark_verify")
        except FileNotFoundError:
            run.add_metrics(
                {
                    "prnu_residual_pct": Estimate.not_measured(
                        "%", "correction frames were not captured"
                    )
                }
            )
            return

        classes = run.capabilities.pixel_classes
        gain_map = self._build_flat(flat_calib, dark_calib)

        before, _ = prnu(flat_verify, dark_verify, classes, remove_lamp=True)
        corrected_frames = self._apply(flat_verify, dark_calib, gain_map)
        after, _ = prnu(
            corrected_frames,
            np.zeros_like(corrected_frames),
            classes,
            remove_lamp=True,
        )

        metrics = {
            "prnu_before_correction_pct": before.combined,
            "prnu_residual_pct": after.combined,
        }

        if before.combined.is_measured and after.combined.is_measured:
            suppression = (
                before.combined.value / after.combined.value
                if after.combined.value > 0
                else math.inf
            )
            metrics["flat_field_suppression"] = Estimate.exact(
                suppression,
                "x",
                note=(
                    "how far flat-fielding drives the fixed pattern down, measured "
                    "on frames independent of those the correction was built from. "
                    "The residual, not this ratio, is what limits your SNR ceiling"
                ),
            )
            metrics["fpn_ceiling_after_correction"] = Estimate.exact(
                100.0 / after.combined.value if after.combined.value > 0 else math.inf,
                "x",
                note="SNR ceiling once the correction is applied",
            )

        metrics.update(self._analyze_decay(run, gain_map, classes))
        run.add_metrics(metrics)

    @staticmethod
    def _build_flat(flat: np.ndarray, dark: np.ndarray) -> np.ndarray:
        """Per-pixel gain map, normalized to unit mean."""
        signal = stack_mean(as_float(flat)) - stack_mean(as_float(dark))
        mean = float(np.mean(signal))
        if mean <= 0:
            return np.ones_like(signal)
        gain_map = signal / mean
        # Guard against dead pixels producing division blow-ups.
        return np.where(np.abs(gain_map) > 1e-3, gain_map, 1.0)

    @staticmethod
    def _apply(frames: np.ndarray, dark: np.ndarray, gain_map: np.ndarray) -> np.ndarray:
        corrected = (as_float(frames) - stack_mean(as_float(dark))) / gain_map
        return corrected

    def _analyze_decay(
        self, run: CharacterizationRun, gain_map: np.ndarray, classes
    ) -> dict[str, Estimate]:
        try:
            flat_later = run.load_frames(self.name, "flat_later")
            dark_later = run.load_frames(self.name, "dark_later")
        except FileNotFoundError:
            return {
                "correction_decay_ratio": Estimate.not_measured(
                    "x",
                    "no delayed re-validation frames; set revalidate_after_s above "
                    "zero to measure how long a flat field stays valid",
                )
            }

        corrected_now = self._apply(
            run.load_frames(self.name, "flat_verify"),
            run.load_frames(self.name, "dark_calib"),
            gain_map,
        )
        corrected_later = self._apply(flat_later, dark_later, gain_map)

        now, _ = prnu(corrected_now, np.zeros_like(corrected_now), classes)
        later, _ = prnu(corrected_later, np.zeros_like(corrected_later), classes)

        if not (now.combined.is_measured and later.combined.is_measured):
            return {
                "correction_decay_ratio": Estimate.invalid(
                    "x", "residual PRNU could not be computed on one of the epochs"
                )
            }

        ratio = later.combined.value / max(now.combined.value, 1e-9)
        delay = self.revalidate_after_s
        return {
            "correction_decay_ratio": Estimate.exact(
                ratio,
                "x",
                note=(
                    f"residual fixed pattern grew by this factor over {delay:.0f} s "
                    "after the flat was built. A ratio near 1 means the correction "
                    "holds; well above 1 sets your recalibration interval"
                ),
            ),
            "prnu_residual_delayed_pct": later.combined,
        }
