"""Block F: how the camera responds to its own controls.

This is where the knob panel gets its numbers. Two results here are worth the
block on their own.

**The unity-gain point.** Analog gain multiplies signal and noise together, so
it cannot improve SNR. What it *can* do is lift the read noise above the
quantization step, so the ADC stops being the limiting factor. Once read noise
exceeds about 1 DN that job is done, and every further dB of gain buys nothing
while shrinking the electron-referred full well. Most cameras get run well past
this point, because nothing on the interface says where it is.

**Whether binning sums or averages.** A 2x2 bin that *sums* charge gives 4x the
signal and 2x the SNR -- a genuine sensitivity win, at the cost of resolution
and possibly of well capacity. A bin that *averages* gives 1x the signal and
only sqrt(2) noise improvement. The datasheet often does not say which, and the
difference decides whether binning is worth doing at all. So it is measured.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from camchar.acquire.blocks import Applicability, Block
from camchar.acquire.lamp import Lamp, NullLamp
from camchar.core.run import CharacterizationRun
from camchar.core.uncertainty import Estimate
from camchar.metrics.gain import (
    PTCDataset,
    PTCPoint,
    analyze,
    read_noise_from_darks,
    unity_gain_point,
)


class ControlResponseBlock(Block):
    name = "f_response"
    title = "Control response: gain, black level, binning"
    tier = 1

    def __init__(self, lamp: Lamp | None = None) -> None:
        self.lamp = lamp or NullLamp()

    def applicable(self, capabilities) -> Applicability:
        if not self.lamp.can_switch:
            return Applicability.no(
                "needs a switchable lamp: every gain setting requires its own "
                "miniature photon-transfer sweep, and each rung needs a dark"
            )
        low, high = capabilities.gain_limits
        if high <= low:
            return Applicability.no("camera reports no adjustable gain")
        return Applicability.yes()

    def acquire(self, camera: Any, run: CharacterizationRun) -> None:
        if run.config.gain_points < 2:
            return
        original_gain = camera.get_gain()
        low, high = camera.get_gain_limits()
        gains = np.linspace(low, high, run.config.gain_points)

        # A short sweep per gain: enough rungs to fit a slope, not so many that
        # the block costs as much as block D times five.
        base_exposures = run.figures.get("ptc_exposures_us") or []
        if len(base_exposures) < 6:
            run.log("skipping gain sweep", reason="no photon-transfer sweep to sample from")
            camera.set_gain(original_gain)
            return
        picks = np.linspace(0, len(base_exposures) - 1, 8).astype(int)
        exposures = [int(base_exposures[i]) for i in np.unique(picks)]

        try:
            for gain_index, gain in enumerate(gains):
                camera.set_gain(float(gain))
                actual_gain = float(camera.get_gain())
                self.lamp.on()
                for rung, exposure in enumerate(exposures):
                    accepted = self.set_exposure(camera, exposure)
                    run.save_frames(
                        self.name,
                        f"g{gain_index:02d}_lit_{rung:02d}",
                        self.grab(camera, 2, settle_frames=2),
                        exposure_us=accepted,
                        gain=actual_gain,
                    )
                self.lamp.off()
                for rung, exposure in enumerate(exposures):
                    self.set_exposure(camera, exposure)
                    run.save_frames(
                        self.name,
                        f"g{gain_index:02d}_dark_{rung:02d}",
                        self.grab(camera, 2, settle_frames=2),
                        exposure_us=exposure,
                        gain=actual_gain,
                    )
                run.add_figure(f"gain_setting_{gain_index}", actual_gain)
        finally:
            camera.set_gain(original_gain)
            self.lamp.on()

        run.add_figure("gain_sweep_exposures_us", exposures)
        run.add_figure("gain_sweep_count", len(gains))
        self._acquire_binning(camera, run)

    def _acquire_binning(self, camera: Any, run: CharacterizationRun) -> None:
        if not run.capabilities.has_binning:
            return
        original = camera.get_binning()
        try:
            for label, (bx, by) in (("bin1", (1, 1)), ("bin2", (2, 2))):
                camera.set_binning(bx, by)
                self.lamp.on()
                run.save_frames(
                    self.name,
                    f"{label}_lit",
                    self.grab(camera, 8, settle_frames=3),
                    binning=[bx, by],
                )
                self.lamp.off()
                run.save_frames(
                    self.name,
                    f"{label}_dark",
                    self.grab(camera, 8, settle_frames=3),
                    binning=[bx, by],
                )
                self.lamp.on()
        except Exception as exc:
            run.log("binning probe failed", error=str(exc))
        finally:
            camera.set_binning(*original)

    def analyze(self, run: CharacterizationRun) -> None:
        self._analyze_gain(run)
        self._analyze_binning(run)

    def _analyze_gain(self, run: CharacterizationRun) -> None:
        count = run.figures.get("gain_sweep_count")
        exposures = run.figures.get("gain_sweep_exposures_us")
        if not count or not exposures:
            return

        gains_db, conversions, full_wells, ranges = [], [], [], []
        for gain_index in range(int(count)):
            points = []
            for rung, exposure in enumerate(exposures):
                try:
                    lit = run.load_frames(self.name, f"g{gain_index:02d}_lit_{rung:02d}")
                    dark = run.load_frames(self.name, f"g{gain_index:02d}_dark_{rung:02d}")
                except FileNotFoundError:
                    continue
                points.append(PTCPoint(exposure_us=float(exposure), lit=lit, dark=dark))
            if len(points) < 5:
                continue

            dataset = PTCDataset(tuple(points), bit_depth=run.capabilities.bit_depth)
            read_noise_dn, _ = read_noise_from_darks(points[0].dark)
            try:
                result = analyze(dataset, read_noise_dn, n_resamples=40, seed=run.config.seed)
            except Exception as exc:
                run.log("gain point failed", index=gain_index, error=str(exc))
                continue

            gains_db.append(float(run.figures.get(f"gain_setting_{gain_index}", 0.0)))
            conversions.append(result["system_gain_dn_per_e"].value)
            full_wells.append(result["full_well_e"].value)
            ranges.append(result["dynamic_range_db"].value)

        if len(gains_db) < 2:
            run.add_metrics(
                {
                    "unity_gain_db": Estimate.not_measured(
                        "dB", "fewer than 2 usable gain points in the sweep"
                    )
                }
            )
            return

        order = np.argsort(gains_db)
        gains_db = list(np.array(gains_db)[order])
        conversions = list(np.array(conversions)[order])
        full_wells = list(np.array(full_wells)[order])
        ranges = list(np.array(ranges)[order])

        crossing = unity_gain_point(np.array(gains_db), np.array(conversions))
        dr_cost = (ranges[0] - ranges[-1]) / max(gains_db[-1] - gains_db[0], 1e-9)

        run.add_metrics(
            {
                "unity_gain_db": Estimate.exact(
                    crossing,
                    "dB",
                    note=(
                        "analog gain at which one electron moves the ADC by one "
                        "code. Beyond this, further gain amplifies signal and "
                        "noise identically while shrinking the electron-referred "
                        "full well"
                    ),
                ),
                "dynamic_range_cost_per_db": Estimate.exact(
                    dr_cost,
                    "dB/dB",
                    note="dynamic range surrendered per dB of analog gain applied",
                ),
            }
        )
        run.add_figure(
            "gain_response",
            {
                "gain_db": gains_db,
                "system_gain_dn_per_e": conversions,
                "full_well_e": full_wells,
                "dynamic_range_db": ranges,
                "unity_gain_db": crossing,
            },
        )

    def _analyze_binning(self, run: CharacterizationRun) -> None:
        try:
            lit1 = run.load_frames(self.name, "bin1_lit")
            dark1 = run.load_frames(self.name, "bin1_dark")
            lit2 = run.load_frames(self.name, "bin2_lit")
            dark2 = run.load_frames(self.name, "bin2_dark")
        except FileNotFoundError:
            if run.capabilities.has_binning:
                run.add_metrics(
                    {
                        "binning_signal_ratio": Estimate.not_measured(
                            "x", "binning frames were not captured"
                        )
                    }
                )
            else:
                run.add_metrics(
                    {
                        "binning_signal_ratio": Estimate.not_measured(
                            "x", run.capabilities.missing("binning")
                        )
                    }
                )
            return

        signal1 = float(np.mean(lit1)) - float(np.mean(dark1))
        signal2 = float(np.mean(lit2)) - float(np.mean(dark2))
        ratio = signal2 / signal1 if signal1 > 0 else float("nan")

        if ratio > 3.0:
            interpretation = (
                "charge summing: 2x2 binning gives about 4x the signal, so SNR "
                "roughly doubles. A real sensitivity gain, paid for in resolution "
                "-- and check that the summed charge still fits in the well"
            )
        elif ratio < 1.5:
            interpretation = (
                "averaging: 2x2 binning does not increase signal, so SNR improves "
                "only by about sqrt(2) from noise averaging. Resolution is spent "
                "for a modest return"
            )
        else:
            interpretation = (
                f"signal ratio {ratio:.2f} sits between summing (4x) and averaging "
                "(1x); the driver may be doing something intermediate"
            )

        run.add_metrics(
            {
                "binning_signal_ratio": Estimate.exact(ratio, "x", note=interpretation),
            }
        )
