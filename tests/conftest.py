"""Shared fixtures: synthetic sweeps with parameters known by construction."""

from __future__ import annotations

import numpy as np
import pytest

from camchar.core.pixel_classes import PixelClassMap
from camchar.core.synthetic import SensorTruth, SyntheticSensor
from camchar.metrics.gain import PTCDataset, PTCPoint


def make_ptc_dataset(
    sensor: SyntheticSensor,
    n_levels: int = 40,
    frames_per_level: int = 2,
    max_fill: float = 1.10,
    exposure_s: float = 0.01,
    with_revisit: bool = True,
) -> PTCDataset:
    """Sweep exposure at fixed illumination, as the real Block D does.

    ``max_fill`` above 1.0 deliberately pushes the last points past saturation
    so the variance turnover -- which is how full well is located -- actually
    appears in the data.
    """
    truth = sensor.truth
    photon_rate = sensor.photon_rate_for_fraction(max_fill, exposure_s)
    fractions = np.linspace(1.0 / n_levels, 1.0, n_levels)

    points = []
    for fraction in fractions:
        this_exposure = exposure_s * float(fraction)
        lit = sensor.frames(frames_per_level, this_exposure, photon_rate)
        dark = sensor.dark_frames(frames_per_level, this_exposure)
        points.append(PTCPoint(exposure_us=this_exposure * 1e6, lit=lit, dark=dark))

    revisit = None
    if with_revisit:
        first_exposure = exposure_s * float(fractions[0])
        revisit = PTCPoint(
            exposure_us=first_exposure * 1e6,
            lit=sensor.frames(frames_per_level, first_exposure, photon_rate),
            dark=sensor.dark_frames(frames_per_level, first_exposure),
        )

    return PTCDataset(
        points=tuple(points),
        bit_depth=truth.bit_depth,
        revisit=revisit,
        wavelength_nm=630.0,
        source_fwhm_nm=20.0,
    )


@pytest.fixture(scope="session")
def truth() -> SensorTruth:
    """IMX249-class mono sensor, on a grid small enough to keep tests quick."""
    return SensorTruth(width=192, height=192, seed=7)


@pytest.fixture(scope="session")
def sensor(truth: SensorTruth) -> SyntheticSensor:
    return SyntheticSensor(truth)


@pytest.fixture(scope="session")
def ptc(sensor: SyntheticSensor) -> PTCDataset:
    return make_ptc_dataset(sensor)


@pytest.fixture(scope="session")
def dark_stack(sensor: SyntheticSensor) -> np.ndarray:
    """100 dark frames at the shortest practical exposure."""
    return sensor.dark_frames(100, exposure_s=0.0001)


@pytest.fixture(scope="session")
def dofp_sensor() -> SyntheticSensor:
    """Polarization sensor whose analyzers differ by several percent.

    The class gains below are the trap: they are 5-8% apart, while the true
    per-pixel PRNU is 1%. Any statistic computed across classes will find the
    mosaic instead of the sensor.
    """
    truth = SensorTruth(
        width=192,
        height=192,
        seed=11,
        prnu_fraction=0.010,
        class_gains={"pol0": 1.00, "pol45": 0.95, "pol90": 1.06, "pol135": 0.92},
    )
    return SyntheticSensor(truth, PixelClassMap.dofp(polar_phase=0))
