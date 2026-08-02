"""Block B: digital path integrity. Runs first, and can stop the run.

Ten seconds of acquisition that decide whether anything after it is worth
believing. See :mod:`camchar.metrics.digital` for what each check defends
against.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from camchar.acquire.blocks import Block, BlockAborted
from camchar.acquire.lamp import Lamp, NullLamp
from camchar.core.run import CharacterizationRun
from camchar.core.uncertainty import Estimate
from camchar.metrics import digital


class DigitalIntegrityBlock(Block):
    name = "b_digital"
    title = "Digital path integrity"
    tier = 0
    fatal_on_failure = True

    def __init__(self, lamp: Lamp | None = None) -> None:
        self.lamp = lamp or NullLamp()

    def acquire(self, camera: Any, run: CharacterizationRun) -> None:
        exposure = self.set_exposure(camera, max(camera.get_exposure_limits()[0], 100))
        # The clipping check needs a genuine dark frame: under illumination the
        # pedestal is buried in signal and a truncated noise floor is invisible.
        self.lamp.off()
        dark = self.grab(camera, 24, settle_frames=2)
        run.save_frames(self.name, "dark", dark, exposure_us=exposure)
        self.lamp.on()

        # A ramp is needed to look for missing ADC codes: the codes have to be
        # visited before their absence means anything. Sweeping exposure over a
        # lit scene walks the converter through its range.
        ramp_frames = []
        low, high = camera.get_exposure_limits()
        for fraction in np.linspace(0.05, 1.0, 12):
            target = int(low + fraction * min(high - low, 200_000))
            self.set_exposure(camera, target)
            ramp_frames.append(self.grab(camera, 2))
        ramp = np.concatenate(ramp_frames)
        run.save_frames(self.name, "ramp", ramp)

        if getattr(camera, "get_test_patterns", None):
            self._acquire_test_pattern(camera, run)

    def _acquire_test_pattern(self, camera: Any, run: CharacterizationRun) -> None:
        """Capture the sensor's own generated pattern, then restore the camera.

        Restoring matters: a test pattern left enabled would make every
        subsequent block measure the pattern generator instead of the sensor,
        and the numbers would look entirely reasonable.
        """
        try:
            patterns = [p for p in camera.get_test_patterns() if str(p).lower() != "off"]
            if not patterns:
                return
            original = camera.get_test_pattern()
            try:
                camera.set_test_pattern(patterns[0])
                frames = self.grab(camera, 2, settle_frames=2)
                run.save_frames(self.name, "test_pattern", frames, pattern=patterns[0])
            finally:
                camera.set_test_pattern(original if original else "Off")
        except Exception as exc:
            run.log("test pattern capture failed", error=str(exc))

    def analyze(self, run: CharacterizationRun) -> None:
        dark = run.load_frames(self.name, "dark")
        ramp = run.load_frames(self.name, "ramp")
        bit_depth = run.capabilities.bit_depth

        gates = [
            digital.bit_alignment(dark, bit_depth),
            digital.black_level_clipping(dark),
            digital.missing_codes(ramp, bit_depth),
        ]

        try:
            pattern_frames = run.load_frames(self.name, "test_pattern")
            gates.append(self._check_pattern_self_consistency(pattern_frames))
        except FileNotFoundError:
            run.log(
                "no test pattern available",
                note="camera exposes no test pattern; the digital chain is "
                "checked by bit alignment and code coverage only",
            )

        for gate in gates:
            run.add_gate(gate)
            if gate.metrics:
                run.add_metrics(
                    {f"{gate.name.replace(' ', '_')}_{k}": v for k, v in gate.metrics.items()}
                )

        proceed, message = digital.run_gates(gates)
        run.add_metrics(
            {
                "digital_integrity": Estimate.exact(
                    1.0 if proceed else 0.0, "", note=message
                )
            }
        )
        run.log("digital integrity", verdict=message)
        if not proceed:
            raise BlockAborted(message)

    @staticmethod
    def _check_pattern_self_consistency(frames: np.ndarray) -> digital.GateResult:
        """Two captures of a static generated pattern must be bit-identical.

        The tool cannot predict a vendor pattern's pixel values without
        modelling every generator, so it tests the property that holds for all
        of them: a pattern generated on-sensor does not change between frames.
        Any difference is introduced by the transport, which is exactly what
        this gate exists to catch. Weaker than comparing against an analytic
        prediction, and labelled as such.
        """
        differing = int(np.count_nonzero(frames[0] != frames[1]))
        if differing == 0:
            return digital.GateResult(
                name="test pattern fidelity",
                passed=True,
                detail=(
                    "two captures of the sensor's static test pattern are "
                    "bit-identical across all pixels, so the transport is not "
                    "altering data. (Self-consistency check: the pattern's "
                    "absolute values are not predicted, only its invariance.)"
                ),
            )
        return digital.GateResult(
            name="test pattern fidelity",
            passed=False,
            fatal=True,
            detail=(
                f"{differing} pixels differ between two captures of a *static* "
                "test pattern. The pattern is generated on the sensor and cannot "
                "change, so the digital path is corrupting data"
            ),
        )
