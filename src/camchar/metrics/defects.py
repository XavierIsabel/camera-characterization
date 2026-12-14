"""Defective pixels, and -- more importantly -- how they are arranged.

The count of bad pixels is the number datasheets quote and it is close to
useless on its own. What matters operationally is **geometry**. An isolated hot
pixel is trivially repaired: its neighbours are good, so interpolation recovers
it with no loss of information. A cluster of five, or a dead column, cannot be
interpolated -- there is no local information left to interpolate from, and any
structure in the sample that lands there is gone.

So this module reports counts *and* cluster sizes, the largest cluster, and
whether any full rows or columns are affected. A sensor with 400 isolated hot
pixels is in better shape than one with 40 arranged in eight clusters.

Defect classes:

* **Hot** -- anomalously high dark signal. Thermally generated charge from a
  crystal defect. Gets worse with exposure and with temperature.
* **Dead / dark** -- anomalously low response under illumination. Broken
  photodiode or blocked microlens. Independent of exposure.
* **Noisy** -- ordinary mean signal but anomalous temporal scatter. Usually
  random telegraph signal, and the class most often missed because a mean dark
  frame does not reveal it.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage

from camchar.core.uncertainty import Estimate
from camchar.metrics.common import as_float, robust_sigma
from camchar.metrics.frame_stack import FrameStack

#: Deviation from the robust median, in robust sigmas, to call a pixel bad.
DEFAULT_THRESHOLD = 6.0
#: Response, as a fraction of the median, below which a pixel is dead (see
#: :func:`find_dead_pixels` for why it is this low).
DEAD_RESPONSE_FRACTION = 0.2
#: Share of a row or column that must be defective for the whole line to count:
#: the readout-level failure that no interpolation survives.
FULL_LINE_FRACTION = 0.5
#: Cluster sizes and line indices kept in the report, enough to see the pattern.
MAX_LISTED = 64
#: Neighbourhood for clustering: the 8 surrounding pixels, diagonals included.
EIGHT_CONNECTED = np.ones((3, 3), dtype=bool)


@dataclass(frozen=True)
class DefectMap:
    """Located defects of one class, with their spatial arrangement."""

    kind: str
    mask: NDArray  # bool, sensor-shaped
    threshold_sigma: float
    #: Sizes of connected components, descending.
    cluster_sizes: tuple[int, ...]
    affected_rows: tuple[int, ...]
    affected_columns: tuple[int, ...]

    @property
    def count(self) -> int:
        return int(np.count_nonzero(self.mask))

    @property
    def fraction(self) -> float:
        return self.count / self.mask.size

    @property
    def largest_cluster(self) -> int:
        return self.cluster_sizes[0] if self.cluster_sizes else 0

    @property
    def isolated_count(self) -> int:
        """Defects with no defective neighbour -- the repairable ones."""
        return sum(1 for size in self.cluster_sizes if size == 1)

    @property
    def clustered_count(self) -> int:
        """Defects sitting in a group of 2 or more -- the unrepairable ones."""
        return sum(size for size in self.cluster_sizes if size > 1)

    def summary(self) -> dict[str, Estimate]:
        return {
            f"{self.kind}_pixel_count": Estimate.exact(float(self.count), "px"),
            f"{self.kind}_pixel_fraction": Estimate.exact(
                100.0 * self.fraction, "%", note=f"at {self.threshold_sigma} robust sigma"
            ),
            f"{self.kind}_isolated": Estimate.exact(
                float(self.isolated_count),
                "px",
                note="no defective neighbour, so interpolation recovers them",
            ),
            f"{self.kind}_clustered": Estimate.exact(
                float(self.clustered_count),
                "px",
                note="in groups of 2+; local interpolation cannot recover these",
            ),
            f"{self.kind}_largest_cluster": Estimate.exact(float(self.largest_cluster), "px"),
            f"{self.kind}_full_rows": Estimate.exact(float(len(self.affected_rows)), "rows"),
            f"{self.kind}_full_columns": Estimate.exact(float(len(self.affected_columns)), "cols"),
        }

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "count": self.count,
            "fraction": self.fraction,
            "threshold_sigma": self.threshold_sigma,
            "cluster_sizes": list(self.cluster_sizes[:MAX_LISTED]),
            "largest_cluster": self.largest_cluster,
            "isolated": self.isolated_count,
            "clustered": self.clustered_count,
            "affected_rows": list(self.affected_rows[:MAX_LISTED]),
            "affected_columns": list(self.affected_columns[:MAX_LISTED]),
        }


def find_hot_pixels(dark_mean: NDArray, threshold_sigma: float = DEFAULT_THRESHOLD) -> DefectMap:
    """Pixels whose mean dark signal sits far above the local population.

    The threshold uses a *robust* sigma from the median absolute deviation, not
    the standard deviation. Using the standard deviation would let the very
    outliers being hunted inflate the threshold that is supposed to catch them.
    """
    image = as_float(dark_mean)
    median = float(np.median(image))
    sigma = robust_sigma(image)
    if sigma <= 0:
        sigma = 1.0
    mask = image > median + threshold_sigma * sigma
    return _build_map("hot", mask, threshold_sigma)


def find_dead_pixels(
    flat_mean: NDArray, dark_mean: NDArray, threshold_fraction: float = DEAD_RESPONSE_FRACTION
) -> DefectMap:
    """Pixels responding at less than ``threshold_fraction`` of the median.

    Uses a fractional threshold rather than a sigma one: a dead pixel is not a
    statistical outlier of the response distribution, it is a pixel whose
    response is qualitatively absent.

    **The threshold has to mean "absent", and 0.5 did not.** A pixel returning
    half the light of its neighbours is working; it is in a shadow. Dust on a
    diffuser, a fingerprint on the cover glass, or structure in the
    illumination all produce patches at 40-50% of median, and this test called
    every one of them a broken photodiode.

    That is not hypothetical. Three runs on the same camera reported 1468, then
    1054, then 0 dead pixels as the optical path was rearranged between them --
    and the pixels flagged on the first run measured 100.1% of median on the
    third. They were never dead. Across all three runs *nothing responded below
    29.7% of median*, and the flagged population piled up against the 0.5 cut
    (median 0.43, 95th percentile 0.49), which is the signature of an arbitrary
    threshold slicing the tail of a continuous distribution rather than finding
    a separate population of broken silicon.

    At 0.2 all three runs report zero, which is the truth about that sensor. A
    real dead pixel -- broken photodiode, blocked microlens -- returns close to
    nothing, so a fifth of the median is still generous.

    A local reference instead of a global median was tried first, on the
    reasoning that a dead pixel deviates from its neighbours while a shadow
    *is* its neighbours. It only removed a third of the false positives,
    because shadows smaller than the smoothing window still stand out. The
    threshold was the wrong number, not the reference.
    """
    response = as_float(flat_mean) - as_float(dark_mean)
    median = float(np.median(response))
    if median <= 0:
        return _build_map("dead", np.zeros(response.shape, dtype=bool), threshold_fraction)
    mask = response < threshold_fraction * median
    return _build_map("dead", mask, threshold_fraction)


def find_noisy_pixels(
    dark_frames: NDArray, threshold_sigma: float = DEFAULT_THRESHOLD
) -> DefectMap:
    """Pixels with anomalous *temporal* scatter but ordinary mean.

    These are invisible in a mean dark frame, which is why they are looked for
    separately. Random telegraph signal is the usual cause.
    """
    pixel_sigmas = np.sqrt(FrameStack(dark_frames).noise_variance)
    median = float(np.median(pixel_sigmas))
    spread = robust_sigma(pixel_sigmas)
    if spread <= 0:  # every pixel equally noisy: fall back to a tenth of the typical sigma
        spread = max(median, 1.0) * 0.1
    mask = pixel_sigmas > median + threshold_sigma * spread
    return _build_map("noisy", mask, threshold_sigma)


def _build_map(kind: str, mask: NDArray, threshold: float) -> DefectMap:
    labels, _ = ndimage.label(mask, structure=EIGHT_CONNECTED)
    cluster_sizes = np.bincount(labels.ravel())[1:]  # label 0 is the background

    rows, cols = mask.shape
    row_hits = np.count_nonzero(mask, axis=1)
    col_hits = np.count_nonzero(mask, axis=0)
    affected_rows = np.nonzero(row_hits > FULL_LINE_FRACTION * cols)[0]
    affected_columns = np.nonzero(col_hits > FULL_LINE_FRACTION * rows)[0]

    return DefectMap(
        kind=kind,
        mask=mask,
        threshold_sigma=threshold,
        cluster_sizes=tuple(sorted((int(size) for size in cluster_sizes), reverse=True)),
        affected_rows=tuple(int(i) for i in affected_rows),
        affected_columns=tuple(int(i) for i in affected_columns),
    )


def accumulated_histogram(image: NDArray, bins: int = 256) -> dict[str, NDArray]:
    """Log histogram and its accumulation, as EMVA 1288 presents defects.

    The accumulated form answers the question actually asked in practice: "what
    fraction of pixels deviate by more than X?" -- which is what decides whether
    a defect correction is worth applying at all.
    """
    values = as_float(image).ravel()
    median = float(np.median(values))
    deviation = values - median

    counts, edges = np.histogram(deviation, bins=bins)
    centers = 0.5 * (edges[:-1] + edges[1:])
    # Fraction of pixels at least this far from the median, either direction.
    order = np.argsort(np.abs(centers))
    accumulated = np.zeros_like(counts, dtype=np.float64)
    running = float(values.size)
    for index in order:
        accumulated[index] = running / values.size
        running -= counts[index]

    return {
        "deviation": centers,
        "counts": counts.astype(np.float64),
        "accumulated_fraction": accumulated,
        "median": np.array([median]),
    }
