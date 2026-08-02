"""Allan deviation: how long you may usefully average.

The most useful plot in the report for photometric work, and the one almost
nobody makes for a camera.

Averaging N frames improves precision as 1/sqrt(N) -- but only while the thing
you are measuring holds still. Real cameras drift: the sensor warms, the black
level wanders, the lamp ages. Past some averaging time the drift you are
accumulating exceeds the noise you are removing, and **averaging longer makes
your measurement worse**.

The Allan deviation finds that point without you having to guess. It compares
adjacent time-averages rather than comparing everything to a global mean, so it
is insensitive to slow drift when computed over short intervals and sensitive
to it over long ones. Plotted against averaging time it falls with the
characteristic -1/2 slope of white noise, reaches a minimum, and turns upward
where drift takes over.

**The minimum is your optimal integration time.** To its left you are throwing
away precision you could have had; to its right you are adding drift.

The slope also identifies what is limiting you:

*  -1/2  white noise -- averaging is working exactly as it should
*   0     flicker noise -- averaging has stopped helping and is not yet hurting
*  +1/2  random walk -- the measurement is wandering
*  +1     linear drift -- something is systematically moving, and correcting it
          would help far more than averaging longer
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from camchar.core.uncertainty import Estimate
from camchar.metrics.common import as_float


@dataclass(frozen=True)
class AllanResult:
    """Allan deviation against averaging time."""

    tau_s: NDArray
    deviation: NDArray
    deviation_u: NDArray
    #: Unit of the underlying series, carried through unchanged.
    unit: str
    n_samples: int
    sample_period_s: float

    @property
    def optimal_index(self) -> int:
        finite = np.isfinite(self.deviation)
        if not np.any(finite):
            return 0
        masked = np.where(finite, self.deviation, np.inf)
        return int(np.argmin(masked))

    @property
    def optimal_tau_s(self) -> float:
        return float(self.tau_s[self.optimal_index])

    @property
    def floor(self) -> float:
        return float(self.deviation[self.optimal_index])

    def slope_between(self, tau_low: float, tau_high: float) -> float:
        """Log-log slope over an interval: the noise-type fingerprint."""
        mask = (self.tau_s >= tau_low) & (self.tau_s <= tau_high) & np.isfinite(self.deviation)
        if np.count_nonzero(mask) < 3:
            return math.nan
        log_tau = np.log10(self.tau_s[mask])
        log_dev = np.log10(np.maximum(self.deviation[mask], 1e-300))
        slope = np.polyfit(log_tau, log_dev, 1)[0]
        return float(slope)

    def summary(self) -> dict[str, Estimate]:
        white_slope = self.slope_between(self.tau_s[0], self.optimal_tau_s)
        improvement = (
            self.deviation[0] / self.floor if self.floor > 0 else math.nan
        )
        limited_at_start = self.optimal_index == 0
        last = self.tau_s.size - 1
        limited_at_end = self.optimal_index >= last - 1

        optimal = Estimate.exact(
            self.optimal_tau_s,
            "s",
            note=(
                "averaging time at the Allan minimum; averaging beyond this adds "
                "more drift than it removes noise"
            ),
        )
        if limited_at_end:
            optimal = optimal.degraded(
                "the Allan deviation was still falling at the longest averaging "
                "time measured, so the true optimum is beyond this run. Record a "
                "longer series to find it"
            )
        elif limited_at_start:
            optimal = optimal.degraded(
                "the Allan deviation was already rising at the shortest averaging "
                "time, so drift dominates even single frames. Averaging will not "
                "help at all until the drift is addressed"
            )

        return {
            "optimal_averaging_time_s": optimal,
            "precision_floor": Estimate.exact(
                self.floor, self.unit, note="best achievable by averaging alone"
            ),
            "single_frame_deviation": Estimate.exact(self.deviation[0], self.unit),
            "max_improvement_factor": Estimate.exact(
                improvement,
                "x",
                note="how much averaging can buy you before drift takes over",
            ),
            "white_noise_slope": Estimate.exact(
                white_slope,
                "",
                note=(
                    "-0.5 means averaging behaves as pure white noise; shallower "
                    "means correlated noise is already present"
                ),
            ),
        }

    def to_dict(self) -> dict[str, object]:
        return {
            "tau_s": self.tau_s.tolist(),
            "deviation": self.deviation.tolist(),
            "deviation_u": self.deviation_u.tolist(),
            "unit": self.unit,
            "optimal_tau_s": self.optimal_tau_s,
            "floor": self.floor,
            "n_samples": self.n_samples,
        }


def allan_deviation(
    series: NDArray,
    sample_period_s: float,
    unit: str = "DN",
    n_points: int = 30,
) -> AllanResult:
    """Overlapping Allan deviation of a uniformly sampled series.

    ``series`` is typically the mean signal of each frame in a long run.
    Overlapping (rather than non-overlapping) clusters reuse the data at every
    offset, which tightens the estimate substantially at long averaging times
    where samples are scarce.
    """
    values = as_float(series).ravel()
    n = values.size
    if n < 16:
        raise ValueError(f"Allan deviation needs at least 16 samples, got {n}")
    if sample_period_s <= 0:
        raise ValueError("sample period must be positive")

    # Averaging factors up to N/3, so the longest tau still has a few clusters.
    max_m = max(n // 3, 2)
    factors = np.unique(
        np.round(np.logspace(0, math.log10(max_m), n_points)).astype(int)
    )
    factors = factors[(factors >= 1) & (factors <= max_m)]

    # Cumulative sums make every cluster mean an O(1) lookup.
    cumulative = np.concatenate([[0.0], np.cumsum(values)])

    taus, deviations, uncertainties = [], [], []
    for m in factors:
        n_clusters = n - m + 1
        if n_clusters < m + 1:
            continue
        cluster_means = (cumulative[m:] - cumulative[:-m]) / m
        differences = cluster_means[m:] - cluster_means[:-m]
        if differences.size < 2:
            continue
        variance = float(np.mean(differences**2) / 2.0)
        deviation = math.sqrt(max(variance, 0.0))

        # Equivalent degrees of freedom, approximated by the number of
        # independent (non-overlapping) clusters available at this tau.
        edf = max(n / m - 1.0, 1.0)
        taus.append(m * sample_period_s)
        deviations.append(deviation)
        uncertainties.append(deviation / math.sqrt(2.0 * edf))

    return AllanResult(
        tau_s=np.array(taus, dtype=np.float64),
        deviation=np.array(deviations, dtype=np.float64),
        deviation_u=np.array(uncertainties, dtype=np.float64),
        unit=unit,
        n_samples=n,
        sample_period_s=sample_period_s,
    )


def frames_to_series(frames: NDArray, region: tuple[slice, slice] | None = None) -> NDArray:
    """Mean signal per frame, optionally over a sub-region.

    A central region often behaves better than the full frame because it avoids
    edge shading, but the full frame is the honest default.
    """
    data = as_float(frames)
    if region is not None:
        data = data[:, region[0], region[1]]
    return np.mean(data, axis=(1, 2))
