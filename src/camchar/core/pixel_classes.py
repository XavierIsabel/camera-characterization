"""Pixel classes: the abstraction that makes this tool camera-agnostic.

**All spatial statistics must be computed within a pixel class, never across
one.** This is the single most important rule in the package.

Why it matters, concretely. On a Thorlabs CS505MUP1 (Sony IMX250MZR) every 2x2
super-pixel carries micro-polarizers at 0/45/90/135 degrees. Those four
analyzers have genuinely different transmissions, so even under perfectly
unpolarized flood illumination the four pixels of a quartet read differently by
several percent. Compute PRNU naively over the whole array and you measure the
*micro-polarizer mosaic* -- a 5-10% structure -- instead of the sensor's
pixel-to-pixel non-uniformity, which is around 1%. The result is off by an
order of magnitude and looks entirely plausible.

The same trap exists on any Bayer sensor: four classes, and Gr/Gb differ from
each other despite sitting under nominally identical green filters, because
their neighbourhoods and readout paths differ.

On a mono sensor there is one class and every routine here is a no-op, which is
why the Basler acA1920-40um exercises the same code path as the polarization
camera with no special-casing anywhere downstream.

A secondary payoff: for a DoFP sensor the *cross-class* spread is not an error
term, it is the analyzer transmission mismatch plus any polarization in the
illumination -- only the first is a calibration constant
worth reporting. So the report shows both within-class and across-class figures.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

# Bayer patterns name the 2x2 tile reading left-to-right, top-to-bottom.
_BAYER_PATTERNS: dict[str, tuple[str, str, str, str]] = {
    "RGGB": ("R", "Gr", "Gb", "B"),
    "BGGR": ("B", "Gb", "Gr", "R"),
    "GRBG": ("Gr", "R", "B", "Gb"),
    "GBRG": ("Gb", "B", "R", "Gr"),
}

# DoFP micro-polarizer primitive, anchored at the sensor origin (polar phase 0).
# Mirrors qsensors.core.polar_geometry; imported from there when available so
# the layout has a single owner, with this table as an offline fallback.
_DOFP_PRIMITIVE: dict[tuple[int, int], int] = {
    (0, 0): 0,
    (0, 1): 135,
    (1, 0): 45,
    (1, 1): 90,
}


@dataclass(frozen=True)
class PixelClass:
    """One family of pixels that share a physical response.

    Members are the sublattice ``frame[row_offset::period_rows,
    col_offset::period_cols]``.
    """

    name: str
    row_offset: int
    col_offset: int
    period_rows: int
    period_cols: int
    #: Physical label, e.g. the analyzer angle in degrees or the filter colour.
    label: str = ""

    def extract(self, frame: NDArray) -> NDArray:
        """The sublattice of ``frame`` belonging to this class.

        Returns a strided view, not a copy -- cheap even on full-frame stacks.
        Leading axes (e.g. a frame index) are preserved; the last two axes are
        taken to be (row, column).
        """
        if frame.ndim < 2:
            raise ValueError(f"expected at least 2 dimensions, got shape {frame.shape}")
        index = (
            Ellipsis,
            slice(self.row_offset, None, self.period_rows),
            slice(self.col_offset, None, self.period_cols),
        )
        return frame[index]


@dataclass(frozen=True)
class PixelClassMap:
    """The set of pixel classes on a sensor.

    Construct with :meth:`mono`, :meth:`bayer` or :meth:`dofp` rather than
    directly.
    """

    kind: str
    classes: tuple[PixelClass, ...]
    period_rows: int
    period_cols: int

    def __post_init__(self) -> None:
        if not self.classes:
            raise ValueError("a PixelClassMap needs at least one class")
        seen = {(c.row_offset, c.col_offset) for c in self.classes}
        if len(seen) != len(self.classes):
            raise ValueError("pixel classes must occupy distinct lattice positions")

    # ---- constructors -------------------------------------------------

    @classmethod
    def mono(cls) -> PixelClassMap:
        """A single class covering every pixel. All routines become no-ops."""
        return cls(
            kind="mono",
            classes=(PixelClass("mono", 0, 0, 1, 1, label="mono"),),
            period_rows=1,
            period_cols=1,
        )

    @classmethod
    def bayer(cls, pattern: str = "RGGB") -> PixelClassMap:
        """Four classes from a 2x2 colour filter tile.

        ``pattern`` names the tile in reading order, e.g. ``"RGGB"``. Gr and Gb
        are kept separate deliberately: they are not interchangeable.
        """
        key = pattern.upper()
        if key not in _BAYER_PATTERNS:
            raise ValueError(
                f"unknown Bayer pattern {pattern!r}; expected one of {sorted(_BAYER_PATTERNS)}"
            )
        names = _BAYER_PATTERNS[key]
        positions = ((0, 0), (0, 1), (1, 0), (1, 1))
        classes = tuple(
            PixelClass(name, r, c, 2, 2, label=name)
            for name, (r, c) in zip(names, positions, strict=True)
        )
        return cls(kind="bayer", classes=classes, period_rows=2, period_cols=2)

    @classmethod
    def dofp(cls, polar_phase: int = 0) -> PixelClassMap:
        """Four classes from a division-of-focal-plane micro-polarizer quartet.

        ``polar_phase`` is the analyzer orientation of the delivered frame's
        origin pixel, either in degrees (0/45/90/135) or as a Thorlabs
        ``POLAR_PHASE`` enum index (0..3). It changes with ROI origin, so it
        must come from the driver rather than be assumed.
        """
        offsets = _quadrant_offsets(polar_phase)
        classes = tuple(
            PixelClass(
                name=f"pol{angle}",
                row_offset=dr,
                col_offset=dc,
                period_rows=2,
                period_cols=2,
                label=f"{angle} deg",
            )
            for angle, (dr, dc) in sorted(offsets.items())
        )
        return cls(kind="dofp", classes=classes, period_rows=2, period_cols=2)

    @classmethod
    def for_camera(
        cls,
        *,
        is_polarization: bool = False,
        polar_phase: int | None = None,
        bayer_pattern: str | None = None,
    ) -> PixelClassMap:
        """Pick the right map from probed camera capabilities.

        Polarization wins over Bayer: a DoFP sensor is monochrome underneath.
        """
        if is_polarization:
            return cls.dofp(polar_phase if polar_phase is not None else 0)
        if bayer_pattern:
            return cls.bayer(bayer_pattern)
        return cls.mono()

    # ---- use ----------------------------------------------------------

    @property
    def n_classes(self) -> int:
        return len(self.classes)

    @property
    def is_trivial(self) -> bool:
        """True for mono sensors, where per-class analysis reduces to the whole frame."""
        return self.n_classes == 1

    def __iter__(self) -> Iterator[PixelClass]:
        return iter(self.classes)

    def __getitem__(self, name: str) -> PixelClass:
        for pixel_class in self.classes:
            if pixel_class.name == name:
                return pixel_class
        raise KeyError(f"no pixel class named {name!r} in {self.kind} map")

    def split(self, frame: NDArray) -> dict[str, NDArray]:
        """Sublattice views keyed by class name."""
        return {c.name: c.extract(frame) for c in self.classes}

    def per_class(self, frame: NDArray, fn) -> dict[str, float]:
        """Apply a scalar statistic to each class independently."""
        return {name: float(fn(sub)) for name, sub in self.split(frame).items()}

    def class_means(self, frame: NDArray) -> dict[str, float]:
        """Mean of each class. For a DoFP sensor under flood illumination the
        spread of these *is* the analyzer transmission mismatch."""
        return self.per_class(frame, np.mean)

    def cross_class_spread(self, frame: NDArray) -> float:
        """Standard deviation of the per-class means, as a fraction of the
        overall mean.

        Zero by construction for mono. For DoFP/Bayer this is the mosaic
        amplitude -- the structure that must *not* be counted as PRNU.
        """
        if self.is_trivial:
            return 0.0
        means = np.array(list(self.class_means(frame).values()), dtype=np.float64)
        overall = float(np.mean(means))
        if overall == 0:
            return float("nan")
        return float(np.std(means, ddof=1) / overall)

    def crop_to_period(self, frame: NDArray) -> NDArray:
        """Trim trailing rows/columns so every class has identical dimensions.

        An odd-sized ROI would otherwise give one class an extra row, which
        biases any comparison between classes.
        """
        rows, cols = frame.shape[-2], frame.shape[-1]
        usable_rows = rows - (rows % self.period_rows)
        usable_cols = cols - (cols % self.period_cols)
        if usable_rows == rows and usable_cols == cols:
            return frame
        return frame[..., :usable_rows, :usable_cols]

    def describe(self) -> dict[str, object]:
        """Serializable summary for the report's provenance block."""
        return {
            "kind": self.kind,
            "n_classes": self.n_classes,
            "period": [self.period_rows, self.period_cols],
            "classes": [
                {
                    "name": c.name,
                    "label": c.label,
                    "offset": [c.row_offset, c.col_offset],
                }
                for c in self.classes
            ],
        }


def _quadrant_offsets(polar_phase: int) -> dict[int, tuple[int, int]]:
    """Analyzer angle -> (row, col) offset within the 2x2 quartet.

    Delegates to ``qsensors.core.polar_geometry`` so the sensor layout has one
    owner. Falls back to a local copy of the same primitive when qsensors is
    not installed, so the metrics stay testable standalone.
    """
    try:
        from qsensors.core.polar_geometry import quadrant_offsets

        return quadrant_offsets(polar_phase)
    except ImportError:
        return _quadrant_offsets_fallback(polar_phase)


def _quadrant_offsets_fallback(polar_phase: int) -> dict[int, tuple[int, int]]:
    angle_to_pos = {v: k for k, v in _DOFP_PRIMITIVE.items()}
    value = int(polar_phase)
    if value in angle_to_pos:
        origin = value
    elif value in (0, 1, 2, 3):
        origin = (0, 45, 90, 135)[value]
    else:
        raise ValueError(
            f"invalid polar phase {polar_phase!r}; expected degrees "
            "(0/45/90/135) or a POLAR_PHASE enum value (0..3)"
        )
    r0, c0 = angle_to_pos[origin]
    offsets: dict[int, tuple[int, int]] = {}
    for dr in (0, 1):
        for dc in (0, 1):
            offsets[_DOFP_PRIMITIVE[((r0 + dr) % 2, (c0 + dc) % 2)]] = (dr, dc)
    return offsets
