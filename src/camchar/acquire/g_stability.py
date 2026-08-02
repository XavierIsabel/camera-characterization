"""Block G: stability and drift. The photometric block.

Two questions, both unanswerable from a datasheet:

**How long must I wait before the camera can be trusted?** An uncooled sensor
warms by several degrees in its first half hour, and its dark offset and dark
current move with it. A measurement taken during that transient carries a drift
that no amount of averaging removes.

**How many frames should I average?** The Allan deviation answers this
directly. Precision improves as 1/sqrt(N) until drift takes over, and the
minimum of the curve is the optimal integration time -- beyond it, averaging
makes the measurement worse. See :mod:`camchar.metrics.allan`.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np

from camchar.acquire.blocks import Applicability, Block
from camchar.acquire.lamp import Lamp, NullLamp
from camchar.core.run import CharacterizationRun
from camchar.core.uncertainty import Estimate
from camchar.metrics.allan import allan_deviation


class StabilityBlock(Block):
    name = "g_stability"
    title = "Stability: warm-up drift and optimal averaging time"
    tier = 1

    def __init__(self, lamp: Lamp | None = None) -> None:
        self.lamp = lamp or NullLamp()

    def applicable(self, capabilities) -> Applicability:
        return Applicability.yes()

    def acquire(self, camera: Any, run: CharacterizationRun) -> None:
        minutes = run.config.stability_minutes
        if minutes <= 0:
            return

        self.lamp.on()
        period = max(run.config.stability_period_s, 0.01)
        n_samples = max(int(minutes * 60 / period), 64)

        # Only per-frame summaries are kept, not the frames: a 30-minute run at
        # 1 Hz is 1800 full frames, which is gigabytes for a result that only
        # needs the mean, the spread, and the temperature.
        series, timestamps, temperatures, spreads = [], [], [], []
        start = time.monotonic()
        for _ in range(n_samples):
            frame = np.asarray(camera.get_frame(), dtype=np.float64)
            series.append(float(np.mean(frame)))
            spreads.append(float(np.std(frame)))
            timestamps.append(time.monotonic() - start)
            temperatures.append(self.temperature(camera))
            elapsed = time.monotonic() - start
            target = len(series) * period
            if target > elapsed:
                time.sleep(target - elapsed)

        run.add_figure(
            "stability_series",
            {
                "mean_dn": series,
                "std_dn": spreads,
                "t_s": timestamps,
                "temperature_c": [t for t in temperatures],
                "period_s": period,
            },
        )

    def analyze(self, run: CharacterizationRun) -> None:
        data = run.figures.get("stability_series")
        if not data or len(data["mean_dn"]) < 16:
            run.add_metrics(
                {
                    "optimal_averaging_time_s": Estimate.not_measured(
                        "s",
                        "stability series too short; set stability_minutes above "
                        "zero and allow at least 16 samples",
                    )
                }
            )
            return

        series = np.array(data["mean_dn"], dtype=np.float64)
        period = float(data["period_s"])

        result = allan_deviation(series, sample_period_s=period, unit="DN")
        run.add_metrics(result.summary())
        run.add_figure("allan", result.to_dict())

        self._analyze_warmup(run, data, series)

    def _analyze_warmup(self, run: CharacterizationRun, data: dict, series: np.ndarray) -> None:
        times = np.array(data["t_s"], dtype=np.float64)
        temperatures = [t for t in data["temperature_c"] if t is not None]

        # Drift over the run, as a fraction of the mean signal per hour.
        if times[-1] > 0:
            slope = np.polyfit(times, series, 1)[0]
            drift_pct_per_hour = 100.0 * slope * 3600.0 / max(float(np.mean(series)), 1e-9)
        else:
            drift_pct_per_hour = float("nan")

        metrics = {
            "signal_drift_pct_per_hour": Estimate.exact(
                drift_pct_per_hour,
                "%/h",
                note=(
                    "systematic change in mean signal over the run. Averaging "
                    "cannot remove this; only re-referencing can"
                ),
            )
        }

        if len(temperatures) >= 8:
            temps = np.array(temperatures, dtype=np.float64)
            span = float(np.ptp(temps))
            metrics["temperature_rise_c"] = Estimate.exact(
                span,
                "C",
                note=f"sensor self-heating over {times[-1] / 60:.0f} minutes",
            )
            if span > 0.5 and np.std(series) > 0:
                correlation = float(np.corrcoef(temps, series)[0, 1])
                metrics["drift_temperature_correlation"] = Estimate.exact(
                    correlation,
                    "",
                    note=(
                        "correlation between sensor temperature and mean signal. "
                        "Near +/-1 means the drift is thermal and would be fixed "
                        "by letting the camera reach equilibrium, or by cooling"
                    ),
                )
        else:
            metrics["temperature_rise_c"] = Estimate.not_measured(
                "C", run.capabilities.missing("temperature readback")
            )

        run.add_metrics(metrics)
