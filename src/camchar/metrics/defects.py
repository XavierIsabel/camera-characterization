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

from camchar.core.uncertainty import Estimate
from camchar.metrics.common import as_float, per_pixel_temporal_sigma, robust_sigma

#: Deviation from the robust median, in robust sigmas, to call a pixel bad.
DEFAULT_THRESHOLD = 6.0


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
            f"{self.kind}_largest_cluster": Estimate.exact(
                float(self.largest_cluster), "px"
            ),
            f"{self.kind}_full_rows": Estimate.exact(float(len(self.affected_rows)), "rows"),
            f"{self.kind}_full_columns": Estimate.exact(
                float(len(self.affected_columns)), "cols"
            ),
        }

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "count": self.count,
            "fraction": self.fraction,
            "threshold_sigma": self.threshold_sigma,
            "cluster_sizes": list(self.cluster_sizes[:64]),
            "largest_cluster": self.largest_cluster,
            "isolated": self.isolated_count,
            "clustered": self.clustered_count,
            "affected_rows": list(self.affected_rows[:64]),
            "affected_columns": list(self.affected_columns[:64]),
        }


def find_hot_pixels(
    dark_mean: NDArray, threshold_sigma: float = DEFAULT_THRESHOLD
) -> DefectMap:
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
    flat_mean: NDArray, dark_mean: NDArray, threshold_fraction: float = 0.2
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
    sigma_map = per_pixel_temporal_sigma(dark_frames)
    median = float(np.median(sigma_map))
    spread = robust_sigma(sigma_map)
    if spread <= 0:
        spread = max(median, 1.0) * 0.1
    mask = sigma_map > median + threshold_sigma * spread
    return _build_map("noisy", mask, threshold_sigma)


def _build_map(kind: str, mask: NDArray, threshold: float) -> DefectMap:
    labels, n_clusters = _label_connected(mask)
    if n_clusters:
        sizes = np.bincount(labels.ravel())[1:]
        cluster_sizes = tuple(sorted((int(s) for s in sizes), reverse=True))
    else:
        cluster_sizes = ()

    rows, cols = mask.shape
    # A row or column is "affected" when most of it is defective -- the
    # readout-level failure that no interpolation survives.
    row_hits = np.count_nonzero(mask, axis=1)
    col_hits = np.count_nonzero(mask, axis=0)
    affected_rows = tuple(int(i) for i in np.nonzero(row_hits > 0.5 * cols)[0])
    affected_columns = tuple(int(i) for i in np.nonzero(col_hits > 0.5 * rows)[0])

    return DefectMap(
        kind=kind,
        mask=mask,
        threshold_sigma=threshold,
        cluster_sizes=cluster_sizes,
        affected_rows=affected_rows,
        affected_columns=affected_columns,
    )


def _label_connected(mask: NDArray) -> tuple[NDArray, int]:
    """Label 8-connected components, via scipy when present."""
    try:
        from scipy import ndimage

        structure = np.ones((3, 3), dtype=bool)
        labels, count = ndimage.label(mask, structure=structure)
        return labels, int(count)
    except ImportError:
        return _label_connected_fallback(mask)


def _label_connected_fallback(mask: NDArray) -> tuple[NDArray, int]:
    """Iterative flood fill, so defect geometry survives without scipy."""
    labels = np.zeros(mask.shape, dtype=np.int32)
    current = 0
    rows, cols = mask.shape
    for start_r in range(rows):
        for start_c in range(cols):
            if not mask[start_r, start_c] or labels[start_r, start_c]:
                continue
            current += 1
            stack = [(start_r, start_c)]
            labels[start_r, start_c] = current
            while stack:
                r, c = stack.pop()
                for dr in (-1, 0, 1):
                    for dc in (-1, 0, 1):
                        nr, nc = r + dr, c + dc
                        inside = 0 <= nr < rows and 0 <= nc < cols
                        if inside and mask[nr, nc] and not labels[nr, nc]:
                            labels[nr, nc] = current
                            stack.append((nr, nc))
    return labels, current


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
