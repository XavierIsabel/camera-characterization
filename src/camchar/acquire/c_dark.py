"""Block C: dark measurements. Lens capped throughout.

Read noise, dark current, DSNU, fixed-pattern decomposition and defect maps --
everything the camera contributes to an image before light arrives.

Metrics needing electrons rather than DN are left as ``NOT MEASURED`` here and
filled in by :mod:`camchar.acquire.d_ptc`, which is where the system gain comes
from. That ordering is deliberate: block C can run with no lamp at all, and on
a bench with no light it still produces a useful (if DN-denominated) report.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from camchar.acquire.blocks import Block
from camchar.acquire.lamp import Lamp, NullLamp
from camchar.core.run import CharacterizationRun
from camchar.core.uncertainty import Estimate
from camchar.metrics import dark as dark_metrics
from camchar.metrics import defects, spectrogram
from camchar.metrics.gain import read_noise_from_darks


class DarkBlock(Block):
    name = "c_dark"
    title = "Dark: read noise, dark current, fixed pattern, defects"
    tier = 0

    def __init__(self, lamp: Lamp | None = None) -> None:
        self.lamp = lamp or NullLamp()

    def acquire(self, camera: Any, run: CharacterizationRun) -> None:
        config = run.config
        low, high = camera.get_exposure_limits()

        # Darkness is *ensured*, not assumed. Every metric in this block is
        # meaningless under illumination -- read noise picks up shot noise, the
        # dark ramp measures the lamp rather than thermal generation -- and a
        # lit "dark" frame produces numbers that look entirely plausible.
        self.lamp.off()
        if not self.lamp.can_switch:
            run.log(
                "dark block cannot verify darkness",
                note=(
                    "no switchable source is configured, so this block assumes "
                    "the lens is capped. If it is not, read noise, dark current, "
                    "DSNU and the defect maps are all wrong"
                ),
            )
        # Deliberately leaves the lamp off. Restoring it here would force an
        # uncover the very next block undoes, and each cycle is a physical
        # intervention on a rig whose alignment is hard-won. Whoever needs light
        # next asks for it.
        self._acquire_dark(camera, run, config, low, high)

    def _acquire_dark(
        self, camera: Any, run: CharacterizationRun, config: Any, low: int, high: int
    ) -> None:

        # Deep stack at minimum exposure: read noise and DSNU with as little
        # dark-current contamination as the camera allows.
        base_exposure = self.set_exposure(camera, low)
        frames = self.grab(camera, config.dark_frames, settle_frames=2)
        run.save_frames(
            self.name,
            "dark_min",
            frames,
            exposure_us=base_exposure,
            temperature_c=self.temperature(camera),
        )

        # Ramp for dark current. Logarithmic spacing so the fit is not
        # dominated by the longest point alone.
        max_us = int(min(config.max_dark_exposure_s * 1e6, high))
        targets = np.unique(
            np.geomspace(max(base_exposure, low), max_us, config.dark_ramp_points).astype(int)
        )
        ramp: dict[str, Any] = {}
        for target in targets:
            actual = self.set_exposure(camera, int(target))
            stack = self.grab(camera, 4, settle_frames=2)
            key = f"ramp_{actual}"
            run.save_frames(
                self.name,
                key,
                stack,
                exposure_us=actual,
                temperature_c=self.temperature(camera),
            )
            ramp[key] = {
                "exposure_s": actual / 1e6,
                "mean_dn": float(np.mean(stack)),
                "temperature_c": self.temperature(camera),
            }
        run.add_figure("dark_ramp", ramp)
        self.set_exposure(camera, base_exposure)

    def analyze(self, run: CharacterizationRun) -> None:
        frames = run.load_frames(self.name, "dark_min")

        offset = dark_metrics.dark_offset(frames)
        read_noise_dn, _ = read_noise_from_darks(frames)
        distribution = dark_metrics.read_noise_distribution(frames)

        run.add_metrics(
            {
                "dark_offset_dn": offset,
                "read_noise_dn": read_noise_dn,
                **distribution,
                # Filled in by the photon-transfer block, which supplies K.
                "read_noise_e": Estimate.not_measured(
                    "e-", "awaiting system gain from the photon-transfer block"
                ),
                "dsnu_e": Estimate.not_measured(
                    "e-", "awaiting system gain from the photon-transfer block"
                ),
            }
        )

        mean_dark = dark_metrics.dark_signal_map(frames)
        run.add_metrics(spectrogram.decompose_fpn(mean_dark))

        horizontal = spectrogram.spectrogram(mean_dark, axis="horizontal")
        vertical = spectrogram.spectrogram(mean_dark, axis="vertical")
        run.add_figure("spectrogram_horizontal", horizontal.to_dict())
        run.add_figure("spectrogram_vertical", vertical.to_dict())

        hot = defects.find_hot_pixels(mean_dark)
        noisy = defects.find_noisy_pixels(frames)
        run.add_metrics({**hot.summary(), **noisy.summary()})
        run.add_figure("defects_hot", hot.to_dict())
        run.add_figure("defects_noisy", noisy.to_dict())
        run.add_figure(
            "dark_histogram",
            {k: v.tolist() for k, v in defects.accumulated_histogram(mean_dark).items()},
        )

        self._analyze_dark_ramp(run)

    def _analyze_dark_ramp(self, run: CharacterizationRun) -> None:
        ramp = run.figures.get("dark_ramp") or {}
        if len(ramp) < 3:
            run.add_metrics(
                {
                    "dark_current_e_per_s": Estimate.not_measured(
                        "e-/s", "fewer than 3 usable points in the dark ramp"
                    )
                }
            )
            return

        exposures = np.array([entry["exposure_s"] for entry in ramp.values()])
        means = np.array([entry["mean_dn"] for entry in ramp.values()])
        temperatures = [
            entry["temperature_c"] for entry in ramp.values() if entry["temperature_c"] is not None
        ]
        temperature = float(np.mean(temperatures)) if temperatures else None

        # In DN for now; block D converts to electrons once K is known.
        from camchar.metrics.common import fit_line

        slope, _intercept, slope_u, _ = fit_line(exposures, means)
        run.add_metrics(
            {
                "dark_signal_slope_dn_per_s": Estimate.from_terms(
                    value=slope,
                    terms=[],
                    unit="DN/s",
                    temperature_c=temperature,
                    slope_u=slope_u,
                ),
                "dark_current_e_per_s": Estimate.not_measured(
                    "e-/s", "awaiting system gain from the photon-transfer block"
                ),
                "sensor_temperature_c": (
                    Estimate.exact(temperature, "C")
                    if temperature is not None
                    else Estimate.not_measured(
                        "C", "camera reports no temperature readback"
                    )
                ),
            }
        )
        run.add_figure(
            "dark_ramp_fit",
            {
                "exposures_s": exposures.tolist(),
                "mean_dn": means.tolist(),
                "slope_dn_per_s": slope,
                "slope_u": slope_u,
            },
        )
