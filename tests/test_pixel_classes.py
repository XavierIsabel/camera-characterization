"""Pixel classes: proving the trap is real and that the tool avoids it.

The claim in the design is that computing spatial statistics across pixel
classes on a mosaic sensor measures the mosaic instead of the sensor. These
tests inject a known 1% PRNU underneath a known analyzer mismatch of several
percent and check both halves of the claim: that the naive computation is badly
wrong, and that the per-class computation recovers the truth.

Without the first half the second is unfalsifiable -- a tool could "avoid a
trap" that was never there.
"""

from __future__ import annotations

import numpy as np
import pytest

from camchar.core.pixel_classes import PixelClassMap
from camchar.core.synthetic import SyntheticSensor
from camchar.core.uncertainty import Estimate
from camchar.metrics.dsnu_prnu import prnu, prnu_naive_across_classes


@pytest.fixture(scope="module")
def dofp_flat(dofp_sensor: SyntheticSensor):
    """Flat field at roughly half saturation, plus matching darks."""
    exposure_s = 0.01
    rate = dofp_sensor.photon_rate_for_fraction(0.5, exposure_s)
    lit = dofp_sensor.frames(16, exposure_s, rate)
    dark = dofp_sensor.dark_frames(16, exposure_s)
    return lit, dark


class TestPolarizationMosaicTrap:
    def test_naive_computation_finds_the_mosaic_not_the_sensor(self, dofp_flat):
        """The trap: ignoring pixel classes inflates PRNU several-fold."""
        lit, dark = dofp_flat
        naive = prnu_naive_across_classes(lit, dark)
        assert naive > 0.04, (
            f"expected the analyzer mosaic to dominate a class-blind PRNU, got "
            f"{naive:.2%} -- if this is small the test is not exercising the trap"
        )

    def test_per_class_computation_recovers_the_injected_prnu(
        self, dofp_flat, dofp_sensor: SyntheticSensor
    ):
        lit, dark = dofp_flat
        classes = PixelClassMap.dofp(polar_phase=0)
        result, _surface = prnu(lit, dark, pixel_classes=classes)

        true_prnu_pct = dofp_sensor.truth.prnu_fraction * 100.0
        for name, estimate in result.per_class.items():
            assert estimate.is_measured, f"class {name}: {estimate.reason}"
            assert estimate.value == pytest.approx(true_prnu_pct, rel=0.25), (
                f"class {name} gave PRNU {estimate.format()}, expected about "
                f"{true_prnu_pct:.2f}%"
            )

    def test_per_class_is_far_better_than_naive(self, dofp_flat, dofp_sensor):
        """Both halves of the claim, side by side."""
        lit, dark = dofp_flat
        naive = prnu_naive_across_classes(lit, dark) * 100.0
        result, _ = prnu(lit, dark, pixel_classes=PixelClassMap.dofp(0))
        true_pct = dofp_sensor.truth.prnu_fraction * 100.0

        naive_error = abs(naive - true_pct)
        class_error = abs(result.combined.value - true_pct)
        assert class_error < naive_error / 4, (
            f"per-class PRNU is off by {class_error:.2f} pp and the naive one by "
            f"{naive_error:.2f} pp; the per-class route should be far closer"
        )

    def test_cross_class_spread_recovers_the_analyzer_mismatch(
        self, dofp_flat, dofp_sensor: SyntheticSensor
    ):
        """The mosaic is not discarded -- it is reported as what it is.

        For a polarization camera the spread of the four analyzer transmissions
        is a calibration constant the processing package needs, not an error.
        """
        lit, dark = dofp_flat
        result, _ = prnu(lit, dark, pixel_classes=PixelClassMap.dofp(0))

        gains = np.array(list(dofp_sensor.truth.class_gains.values()), dtype=float)
        expected_pct = 100.0 * float(np.std(gains, ddof=1) / np.mean(gains))
        assert result.cross_class_spread.value == pytest.approx(expected_pct, rel=0.15)


class TestMonoIsUnaffected:
    def test_mono_map_is_a_no_op(self, sensor: SyntheticSensor):
        """The same code path must leave a mono sensor alone."""
        exposure_s = 0.01
        rate = sensor.photon_rate_for_fraction(0.5, exposure_s)
        lit = sensor.frames(16, exposure_s, rate)
        dark = sensor.dark_frames(16, exposure_s)

        result, _ = prnu(lit, dark, pixel_classes=PixelClassMap.mono())
        true_pct = sensor.truth.prnu_fraction * 100.0
        assert result.combined.value == pytest.approx(true_pct, rel=0.25)
        assert result.cross_class_spread.value == 0.0


class TestIlluminationSeparation:
    def test_lamp_falloff_is_removed(self, sensor: SyntheticSensor):
        """A 12% lamp falloff must not be reported as 12% PRNU."""
        exposure_s = 0.01
        rate = sensor.photon_rate_for_fraction(0.5, exposure_s)
        lit = sensor.frames(16, exposure_s, rate)
        dark = sensor.dark_frames(16, exposure_s)

        uncorrected, _ = prnu(lit, dark, correct_illumination=False)
        corrected, surface = prnu(lit, dark, correct_illumination=True)

        assert uncorrected.combined.value > 2.0, (
            "the injected lamp falloff should dominate an uncorrected PRNU"
        )
        assert corrected.combined.value < uncorrected.combined.value / 2
        assert corrected.combined.value == pytest.approx(
            sensor.truth.prnu_fraction * 100.0, rel=0.25
        )
        assert surface.shape == lit.shape[1:]


class TestPixelClassGeometry:
    def test_dofp_classes_are_distinct_and_complete(self):
        classes = PixelClassMap.dofp(polar_phase=0)
        assert classes.n_classes == 4
        frame = np.arange(64).reshape(8, 8)
        covered = sum(c.extract(frame).size for c in classes)
        assert covered == frame.size

    def test_polar_phase_shifts_the_lattice(self):
        """ROI origin changes which analyzer sits at pixel (0, 0)."""
        at_zero = PixelClassMap.dofp(polar_phase=0)["pol0"]
        at_ninety = PixelClassMap.dofp(polar_phase=90)["pol0"]
        assert (at_zero.row_offset, at_zero.col_offset) != (
            at_ninety.row_offset,
            at_ninety.col_offset,
        )

    def test_bayer_keeps_the_two_greens_separate(self):
        classes = PixelClassMap.bayer("RGGB")
        assert {c.name for c in classes} == {"R", "Gr", "Gb", "B"}

    def test_odd_sized_frames_are_cropped_to_the_period(self):
        classes = PixelClassMap.dofp(0)
        frame = np.zeros((9, 7))
        cropped = classes.crop_to_period(frame)
        assert cropped.shape == (8, 6)
        sizes = {c.extract(cropped).size for c in classes}
        assert len(sizes) == 1, "every class must get the same pixel count"


class TestDSNUPerClass:
    def test_dsnu_recovers_injected_value(self, sensor: SyntheticSensor):
        from camchar.metrics.dsnu_prnu import dsnu

        darks = sensor.dark_frames(64, exposure_s=0.0001)
        gain = Estimate.exact(sensor.truth.gain_dn_per_e, "DN/e-")
        result = dsnu(darks, gain)
        assert result.combined.value == pytest.approx(sensor.truth.dsnu_e, rel=0.30)
