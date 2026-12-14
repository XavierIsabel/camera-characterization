"""A stack of frames taken at one camera setting, summarised pixel by pixel.

Converting a whole stack to float64 to average it costs 8 bytes per pixel per
frame: about 4 GB for 100 frames of a 5-megapixel sensor, before numpy's
temporaries. ``FrameStack`` reads the frames a few at a time instead, so memory
stays at a few frames whatever the stack length, and the raw data keeps its
native integer type.

Two passes, not running sums of squares: subtracting two large, nearly equal
sums loses the small noise variance to rounding. The first pass finds the
mean, the second sums squared distances from it.
"""

from __future__ import annotations

from functools import cached_property

import numpy as np
from numpy.typing import NDArray

#: Frames converted to float64 at once. Small enough to keep memory flat,
#: large enough that the Python loop costs nothing next to the arithmetic.
FRAMES_PER_CHUNK = 8


class FrameStack:
    """Per-pixel mean and random noise of a stack shaped (frames, rows, cols)."""

    def __init__(self, frames: NDArray):
        if frames.ndim != 3:
            raise ValueError(f"expected (frames, rows, cols), got shape {frames.shape}")
        self.frames = frames

    @property
    def count(self) -> int:
        return self.frames.shape[0]

    @cached_property
    def mean(self) -> NDArray[np.float64]:
        """The average frame: what every pixel reads once random noise averages out."""
        total = np.zeros(self.frames.shape[1:], dtype=np.float64)
        for chunk in self._chunks():
            total += chunk.sum(axis=0)
        return total / self.count

    @cached_property
    def noise_variance(self) -> NDArray[np.float64]:
        """How much each pixel jumps from frame to frame (its random noise), as a variance.

        Divided by ``count - 1``, not ``count``: the mean was estimated from the
        same frames, which uses up one degree of freedom.
        """
        if self.count < 2:
            raise ValueError("random noise needs at least 2 frames")
        squared_distance = np.zeros(self.frames.shape[1:], dtype=np.float64)
        for chunk in self._chunks():
            squared_distance += ((chunk - self.mean) ** 2).sum(axis=0)
        return squared_distance / (self.count - 1)

    @property
    def leftover_noise(self) -> NDArray[np.float64]:
        """Random noise still left in each pixel of the average frame, as a variance.

        Averaging N frames divides the noise variance by N but never removes it.
        Whatever is left looks exactly like a fixed difference between pixels,
        so anything measuring fixed differences must subtract it.
        """
        return self.noise_variance / self.count

    def _chunks(self):
        for start in range(0, self.count, FRAMES_PER_CHUNK):
            yield self.frames[start : start + FRAMES_PER_CHUNK].astype(np.float64)
