"""The load-bearing test: estimators must recover parameters we injected.

A characterization tool that reports a number with a +/-1.6% uncertainty is
making a falsifiable claim. These tests falsify it on data whose true answer is
known by construction. If an estimator is biased, or if its stated uncertainty
is optimistic, the assertions here fail rather than the report quietly lying.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from camchar.core.synthetic import SensorTruth, SyntheticSensor
from camchar.metrics import gain as gain_metrics
from camchar.metrics.gain import PTCDataset, analyze, read_noise_from_darks

from .conftest import make_ptc_dataset


def within_stated_uncertainty(estimate, true_value, k: float = 3.0) -> bool:
    """Is the truth inside k standard uncertainties of the estimate?

    k=3 rather than k=1 because a single realization landing 1 sigma out is
    ordinary; landing 3 sigma out on a seeded, reproducible dataset is a bug.
    """
    if not estimate.is_measured:
        return False
    if estimate.u == 0:
        return math.isclose(estimate.value, true_value, rel_tol=1e-9)
    return abs(estimate.value - true_value) <= k * estimate.u


class TestSystemGain:
    def test_recovers_injected_gain(self, ptc: PTCDataset, dark_stack, truth: SensorTruth):
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        result = analyze(ptc, read_noise_dn, n_resamples=60)

        gain = result["system_gain_dn_per_e"]
        assert gain.is_measured
        assert gain.value == pytest.approx(truth.gain_dn_per_e, rel=0.03), (
            f"system gain {gain.format()} does not match injected "
            f"{truth.gain_dn_per_e} DN/e-"
        )

    def test_stated_uncertainty_is_honest(self, ptc: PTCDataset, dark_stack, truth: SensorTruth):
        """The claimed uncertainty must actually bracket the truth."""
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        gain = analyze(ptc, read_noise_dn, n_resamples=100)["system_gain_dn_per_e"]
        assert within_stated_uncertainty(gain, truth.gain_dn_per_e), (
            f"{gain.format()} excludes the true {truth.gain_dn_per_e} DN/e- "
            f"at k=3 (relative u = {gain.relative_u:.2%})"
        )

    def test_uncertainty_is_not_absurdly_loose(self, ptc: PTCDataset, dark_stack):
        """An uncertainty so wide it always passes would make the test vacuous."""
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        gain = analyze(ptc, read_noise_dn, n_resamples=100)["system_gain_dn_per_e"]
        assert gain.relative_u < 0.05, (
            f"system gain uncertainty {gain.relative_u:.1%} is too loose to be "
            "a useful claim"
        )

    def test_error_budget_sums_to_total(self, ptc: PTCDataset, dark_stack):
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        gain = analyze(ptc, read_noise_dn, n_resamples=60)["system_gain_dn_per_e"]
        quadrature = math.sqrt(sum(t.contribution**2 for t in gain.terms))
        assert quadrature == pytest.approx(gain.u, rel=1e-9)
        fractions = [f for _, f, _, _ in gain.budget()]
        assert sum(fractions) == pytest.approx(1.0, abs=1e-9)


class TestReadNoise:
    def test_recovers_injected_read_noise_in_dn(self, dark_stack, truth: SensorTruth):
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        assert read_noise_dn.value == pytest.approx(truth.read_noise_dn, rel=0.05)

    def test_recovers_injected_read_noise_in_electrons(
        self, ptc: PTCDataset, dark_stack, truth: SensorTruth
    ):
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        gain = analyze(ptc, read_noise_dn, n_resamples=60)["system_gain_dn_per_e"]
        _, read_noise_e = read_noise_from_darks(dark_stack, gain)
        assert read_noise_e.value == pytest.approx(truth.read_noise_e, rel=0.06)

    def test_electron_budget_is_dominated_by_gain(self, ptc: PTCDataset, dark_stack):
        """The documented motivating example: more dark frames will not help."""
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        gain = analyze(ptc, read_noise_dn, n_resamples=60)["system_gain_dn_per_e"]
        _, read_noise_e = read_noise_from_darks(dark_stack, gain)
        top_term, top_fraction, _, _ = read_noise_e.budget()[0]
        assert top_term == "system gain K"
        assert top_fraction > 0.5


class TestFullWellAndDynamicRange:
    def test_recovers_full_well(self, ptc: PTCDataset, dark_stack, sensor: SyntheticSensor):
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        result = analyze(ptc, read_noise_dn, n_resamples=60)
        full_well = result["full_well_e"]
        assert full_well.value == pytest.approx(sensor.truth.full_well_effective_e, rel=0.10)

    def test_recovers_dynamic_range(self, ptc: PTCDataset, dark_stack, sensor: SyntheticSensor):
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        result = analyze(ptc, read_noise_dn, n_resamples=60)
        assert result["dynamic_range_db"].value == pytest.approx(
            sensor.truth.dynamic_range_db, abs=1.2
        )

class TestGainCancellation:
    """The justification for bootstrapping the chain rather than propagating
    each formula independently.

    ``full_well = saturation_DN / K`` and ``read_noise_e = read_noise_DN / K``
    both carry a factor ``1/K``, so their ratio -- dynamic range -- does not.
    A bootstrap that preserves the correlation reproduces that cancellation for
    free; naive quadrature counts K twice and overstates the result.
    """

    def test_electron_quantities_track_the_shared_gain(self, ptc: PTCDataset, dark_stack):
        """The mechanism itself, measured where it is strongest.

        ``read_noise_e = read_noise_DN / K`` is almost entirely K's doing, so a
        resample that lands on a higher K must land on a lower read noise in
        electrons. A near-zero correlation here would mean the bootstrap is
        deriving the two independently and the whole policy is broken.
        """
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        raw = gain_metrics.analyze_bootstrap(ptc, read_noise_dn, n_resamples=300)

        gain_samples = raw["system_gain_dn_per_e"].samples
        read_noise_e = raw["read_noise_e"].samples
        finite = np.isfinite(gain_samples) & np.isfinite(read_noise_e)
        assert np.count_nonzero(finite) > 200

        correlation = float(np.corrcoef(gain_samples[finite], read_noise_e[finite])[0, 1])
        assert correlation < -0.5, (
            f"read noise in electrons should move opposite to K through their "
            f"shared 1/K factor, got r = {correlation:.2f}"
        )

    def test_saturation_is_not_quantized_to_sweep_rungs(self, ptc: PTCDataset, dark_stack):
        """Full well must be a property of the sensor, not of the sweep spacing.

        A bare argmax over sweep points would make the saturation estimate take
        only a handful of distinct values, and its apparent uncertainty would
        then just be the exposure step size.
        """
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        raw = gain_metrics.analyze_bootstrap(ptc, read_noise_dn, n_resamples=300)
        saturation = raw["saturation_dn"].samples
        distinct = np.unique(saturation[np.isfinite(saturation)])
        assert distinct.size > 20, (
            f"saturation took only {distinct.size} distinct values across 300 "
            "resamples, which means it is snapping to sweep rungs"
        )

    def test_gain_cancels_exactly_in_the_ratio(self, ptc: PTCDataset, dark_stack):
        """The identity that must hold however the correlations happen to fall.

        ``DR = (saturation_DN / K) / (read_noise_DN / K)``, so the computed
        dynamic range must equal ``saturation_DN / read_noise_DN`` to numerical
        precision with K nowhere in it. This is what the bootstrap reproduces
        without being told.
        """
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        raw = gain_metrics.analyze_bootstrap(ptc, read_noise_dn, n_resamples=60)
        expected = raw["saturation_dn"].point / read_noise_dn.value
        assert raw["dynamic_range"].point == pytest.approx(expected, rel=1e-9)

    def test_saturation_is_precise_once_taken_from_the_plateau(
        self, ptc: PTCDataset, dark_stack
    ):
        """Locating saturation by the response plateau removes a sweep artifact.

        Under the variance-peak definition, saturation snapped to whichever
        rungs straddled the turnover, so its uncertainty was really the sweep
        spacing -- about 2% -- and it dominated full well and dynamic range.
        Reading it off the plateau instead makes it a property of the sensor,
        and it becomes the *smallest* term rather than the largest.
        """
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        raw = gain_metrics.analyze_bootstrap(ptc, read_noise_dn, n_resamples=300)

        saturation_relative_u = raw["saturation_dn"].u / raw["saturation_dn"].point
        gain_relative_u = raw["system_gain_dn_per_e"].u / raw["system_gain_dn_per_e"].point

        assert saturation_relative_u < 0.01, (
            f"saturation is uncertain by {saturation_relative_u:.2%}; from a "
            "response plateau it should be well under 1%"
        )
        assert saturation_relative_u < gain_relative_u, (
            "with saturation read off the plateau, K should now be the larger "
            "contributor to full well"
        )

    def test_full_well_uncertainty_is_now_dominated_by_gain(
        self, ptc: PTCDataset, dark_stack
    ):
        """The practical consequence, which the report lets a reader reach.

        Because ``full_well = saturation_DN / K`` and saturation is now the
        precise term, improving full well means measuring K better -- more
        rungs below 70% of saturation -- not sampling more finely near the
        turnover.
        """
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        raw = gain_metrics.analyze_bootstrap(ptc, read_noise_dn, n_resamples=300)

        full_well_relative_u = raw["full_well_e"].u / raw["full_well_e"].point
        gain_relative_u = raw["system_gain_dn_per_e"].u / raw["system_gain_dn_per_e"].point
        assert full_well_relative_u == pytest.approx(gain_relative_u, rel=0.4)


class TestLinearity:
    def test_linear_sensor_reports_small_linearity_error(self, ptc: PTCDataset, dark_stack):
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        result = analyze(ptc, read_noise_dn, n_resamples=60)
        assert abs(result["linearity_error_min_pct"].value) < 2.0
        assert abs(result["linearity_error_max_pct"].value) < 2.0


class TestSourceDrift:
    def test_drift_is_measured_not_assumed(self, ptc: PTCDataset):
        drift = ptc.source_drift_fraction()
        assert drift is not None
        assert abs(drift) < 0.05

    def test_missing_revisit_degrades_linearity(self, sensor: SyntheticSensor, dark_stack):
        """Without a revisit point, lamp drift is unquantified and must be said."""
        no_revisit = make_ptc_dataset(sensor, n_levels=25, with_revisit=False)
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        result = analyze(no_revisit, read_noise_dn, n_resamples=40)
        assert result["linearity_error_min_pct"].status.value == "DEGRADED"
        assert "drift" in result["linearity_error_min_pct"].reason
        assert result["source_drift_pct"].status.value == "NOT_MEASURED"


class TestSNRCurve:
    def test_measured_snr_tracks_shot_limit_in_the_middle(self, ptc: PTCDataset, dark_stack):
        read_noise_dn, _ = read_noise_from_darks(dark_stack)
        gain = analyze(ptc, read_noise_dn, n_resamples=40)["system_gain_dn_per_e"]
        curves = gain_metrics.snr_curve(ptc, gain.value, read_noise_dn.value)

        signal = curves["signal_e"]
        band = (signal > 500) & (signal < 5000)
        assert np.count_nonzero(band) > 3
        ratio = curves["snr_measured"][band] / curves["snr_read_plus_shot"][band]
        assert np.allclose(ratio, 1.0, rtol=0.15), (
            "measured SNR should follow the read+shot model where neither "
            "saturation nor fixed pattern dominates"
        )


class TestUnityGain:
    def test_interpolates_the_one_dn_per_electron_crossing(self):
        gains_db = np.array([0.0, 6.0, 12.0, 18.0, 24.0])
        # 0.0384 DN/e- at 0 dB, doubling every 6 dB.
        conversions = 0.0384 * 10 ** (gains_db / 20.0)
        crossing = gain_metrics.unity_gain_point(gains_db, conversions)
        expected = 20.0 * math.log10(1.0 / 0.0384)
        assert crossing == pytest.approx(expected, abs=1.5)
