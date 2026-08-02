"""Block E: timing and throughput.

Cheap to acquire and it catches link problems that would quietly corrupt every
other block. Two things worth measuring rather than trusting:

**Exposure accuracy.** Cameras quantize exposure to an internal timebase and
clamp to their limits, so a requested 1000 us is not necessarily a delivered
one. The dark-current and linearity fits both use exposure as their independent
variable, so a systematic offset there propagates straight into those results.

**Frame interval jitter.** Measured from host arrival times unless the camera
can stamp frames itself. That distinction is recorded rather than glossed over:
host timestamps include scheduling and USB transfer variation, so they set an
upper bound on the camera's own jitter, not a measurement of it.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np

from camchar.acquire.blocks import Block
from camchar.core.run import CharacterizationRun
from camchar.core.uncertainty import Estimate


class TimingBlock(Block):
    name = "e_timing"
    title = "Timing: exposure accuracy, frame rate, jitter"
    tier = 0

    def __init__(self, sustained_seconds: float = 20.0) -> None:
        self.sustained_seconds = sustained_seconds

    def acquire(self, camera: Any, run: CharacterizationRun) -> None:
        low, high = camera.get_exposure_limits()
        requested, accepted = [], []
        for target in np.geomspace(max(low, 1), min(high, 100_000), 12):
            want = int(target)
            got = self.set_exposure(camera, want)
            requested.append(want)
            accepted.append(got)
        run.add_figure(
            "exposure_accuracy",
            {"requested_us": requested, "accepted_us": accepted},
        )

        # Sustained capture at a short exposure, so the link rather than the
        # integration time sets the pace.
        self.set_exposure(camera, max(low, 1000))
        arrivals, failures = [], 0
        deadline = time.monotonic() + self.sustained_seconds
        while time.monotonic() < deadline:
            try:
                camera.get_frame()
                arrivals.append(time.monotonic())
            except Exception:
                failures += 1
        run.add_figure(
            "frame_arrivals",
            {
                "t_s": arrivals,
                "failures": failures,
                "device_timestamps": bool(run.capabilities.has_chunk_timestamps),
            },
        )

    def analyze(self, run: CharacterizationRun) -> None:
        self._analyze_exposure(run)
        self._analyze_throughput(run)

    def _analyze_exposure(self, run: CharacterizationRun) -> None:
        data = run.figures.get("exposure_accuracy")
        if not data:
            return
        requested = np.array(data["requested_us"], dtype=np.float64)
        accepted = np.array(data["accepted_us"], dtype=np.float64)
        usable = requested > 0
        if np.count_nonzero(usable) < 3:
            return
        deviation = 100.0 * (accepted[usable] - requested[usable]) / requested[usable]
        worst = float(np.max(np.abs(deviation)))

        estimate = Estimate.exact(
            worst,
            "%",
            note=(
                "largest gap between a requested exposure and the one the camera "
                "reported accepting. The tool always uses the accepted value, so "
                "this is a record of the camera's quantization rather than an "
                "error in the results"
            ),
        )
        if worst > 5.0:
            estimate = estimate.degraded(
                f"the camera quantizes exposure coarsely: up to {worst:.0f}% away "
                "from the requested value. Fits using exposure as the independent "
                "variable rely on the accepted values, which are recorded"
            )
        run.add_metrics({"exposure_quantization_pct": estimate})

    def _analyze_throughput(self, run: CharacterizationRun) -> None:
        data = run.figures.get("frame_arrivals")
        if not data or len(data["t_s"]) < 8:
            run.add_metrics(
                {
                    "sustained_fps": Estimate.not_measured(
                        "fps", "too few frames captured to measure a rate"
                    )
                }
            )
            return

        times = np.array(data["t_s"], dtype=np.float64)
        intervals = np.diff(times)
        mean_interval = float(np.mean(intervals))
        fps = 1.0 / mean_interval if mean_interval > 0 else float("nan")
        jitter_ms = float(np.std(intervals, ddof=1) * 1000.0)

        source = (
            "camera-stamped"
            if data.get("device_timestamps")
            else "host arrival times, which include scheduling and transfer "
            "variation, so this is an upper bound on the camera's own jitter"
        )
        jitter = Estimate.exact(jitter_ms, "ms", note=f"measured from {source}")
        if not data.get("device_timestamps"):
            jitter = jitter.degraded(
                "no camera-side frame timestamps are available, so the jitter "
                "below includes host scheduling and USB transfer variation. Treat "
                "it as an upper bound rather than a measurement of the camera"
            )

        run.add_metrics(
            {
                "sustained_fps": Estimate.exact(
                    fps, "fps", note=f"over {times[-1] - times[0]:.0f} s of continuous capture"
                ),
                "frame_interval_jitter_ms": jitter,
                "failed_frames": Estimate.exact(
                    float(data.get("failures", 0)),
                    "frames",
                    note="acquisition errors during the sustained run",
                ),
            }
        )
