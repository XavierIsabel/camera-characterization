"""Regime model, dark metrics, integrity gates, defects, spectrogram, Allan."""

from __future__ import annotations

import math

import numpy as np
import pytest

from camchar.core.synthetic import SensorTruth, SyntheticSensor
from camchar.core.uncertainty import Estimate
from camchar.metrics import dark as dark_metrics
from camchar.metrics import defects, digital, spectrogram
from camchar.metrics.allan import allan_deviation
from camchar.model.camera_model import (
    CameraModel,
    averaging_floor,
    counterfactuals,
)


@pytest.fixture(scope="module")
def model() -> CameraModel:
    return CameraModel(
        read_noise_e=6.8,
        full_well_e=14_000.0,
        dark_current_e_per_s=12.0,
        prnu_fraction=0.010,
        dsnu_e=3.0,
        system_gain_dn_per_e=0.269,
    )


class TestRegimeCrossovers:
    def test_read_shot_crossover_is_read_noise_squared(self, model: CameraModel):
        crossings = model.crossovers(exposure_s=0.01)
        assert crossings["read_shot_crossover_e"].value == pytest.approx(6.8**2)

    def test_fpn_crossover_is_inverse_prnu_squared(self, model: CameraModel):
        crossings = model.crossovers(exposure_s=0.01)
        assert crossings["shot_fpn_crossover_e"].value == pytest.approx(10_000.0)

    def test_dominant_regime_changes_with_signal(self, model: CameraModel):
        assert model.dominant_regime(1.0, 0.01) == "read"
        assert model.dominant_regime(1_000.0, 0.01) == "shot"
        assert model.dominant_regime(13_000.0, 0.01) == "photo_fpn"
        assert model.dominant_regime(20_000.0, 0.01) == "saturated"

    def test_dark_dominates_at_long_exposure(self, model: CameraModel):
        """Dark current is a limit on time, not on brightness."""
        assert model.dominant_regime(30.0, exposure_s=100.0) == "dark"

    def test_headline_sentence_quotes_the_shot_limited_band(self, model: CameraModel):
        sentence = model.headline_sentence(exposure_s=0.01)
        assert "Shot-noise-limited from" in sentence
        assert "dB" in sentence


class TestFixedPatternCeiling:
    def test_snr_saturates_at_one_over_prnu(self, model: CameraModel):
        """The claim that matters most: brightness stops buying SNR."""
        bright = model.snr(model.full_well_e * 0.99, exposure_s=0.001)[0]
        assert bright < 1.0 / model.prnu_fraction
        assert bright > 0.7 / model.prnu_fraction

    def test_flat_fielding_recovers_most_of_the_shot_noise_limit(self, model: CameraModel):
        """Correction lifts SNR toward the physics floor, and no further.

        Removing PRNU cannot make SNR exceed the shot-noise limit sqrt(mu_e).
        At 90% of full well that limit is ~112, so the most flat-fielding can
        possibly buy here is about 1.5x -- a useful reminder that the ceiling
        being broken is the *fixed-pattern* one, not the physical one.
        """
        signal = model.full_well_e * 0.9
        raw = model.snr(signal, 0.001)[0]
        corrected = model.snr_after_flat_field(signal, 0.001, residual_prnu=0.001)[0]
        shot_limit = math.sqrt(signal)

        assert corrected > 1.4 * raw
        assert corrected > 0.95 * shot_limit, (
            "with PRNU suppressed, SNR should sit just below the shot-noise "
            "limit; anything much lower means another term is still dominating"
        )
        assert corrected <= shot_limit, "nothing may exceed the shot-noise limit"

    def test_averaging_does_not_touch_fixed_pattern(self, model: CameraModel):
        """Averaging 1000 frames must fall far short of a sqrt(1000) gain."""
        result = averaging_floor(model, signal_e=12_000.0, n_frames=1000)
        assert result["ideal_improvement"] == pytest.approx(math.sqrt(1000))
        assert result["achieved_improvement"] < 0.2 * result["ideal_improvement"]
        assert result["averaged_noise_e"] > result["frozen_floor_e"] * 0.99

    def test_dsnu_limits_averaging_even_at_faint_signals(self, model: CameraModel):
        """The frozen floor is not only a bright-end problem.

        At 20 e- the PRNU term is negligible, but DSNU (3 e-) is comparable to
        the read noise (6.8 e-). Average 100 frames and the temporal noise
        falls to 0.8 e- while DSNU stays exactly where it was, so it -- not
        read noise -- sets the floor. This is the quantitative argument for
        dark-frame subtraction on any averaged faint measurement.
        """
        result = averaging_floor(model, signal_e=20.0, n_frames=100)
        assert result["achieved_improvement"] < 0.4 * result["ideal_improvement"]
        assert result["averaged_noise_e"] == pytest.approx(
            result["frozen_floor_e"], rel=0.10
        ), "after 100 frames the residual noise should be essentially all DSNU"

    def test_removing_dark_fixed_pattern_restores_averaging(self, model: CameraModel):
        """With DSNU subtracted, faint averaging behaves ideally again."""
        subtracted = CameraModel(
            read_noise_e=model.read_noise_e,
            full_well_e=model.full_well_e,
            dark_current_e_per_s=model.dark_current_e_per_s,
            prnu_fraction=model.prnu_fraction,
            dsnu_e=0.0,
            system_gain_dn_per_e=model.system_gain_dn_per_e,
        )
        result = averaging_floor(subtracted, signal_e=20.0, n_frames=100)
        assert result["achieved_improvement"] > 0.95 * result["ideal_improvement"]


class TestCounterfactuals:
    def test_read_noise_improvement_only_helps_the_faint_end(self, model: CameraModel):
        variant = next(c for c in counterfactuals(model) if c.name == "read noise halved")
        faint_gain = variant.model.snr(10.0, 0.01)[0] / model.snr(10.0, 0.01)[0]
        bright_gain = variant.model.snr(8000.0, 0.01)[0] / model.snr(8000.0, 0.01)[0]
        assert faint_gain > 1.3
        assert bright_gain == pytest.approx(1.0, abs=0.02)

    def test_prnu_improvement_only_helps_the_bright_end(self, model: CameraModel):
        variant = next(c for c in counterfactuals(model) if c.name == "PRNU halved")
        faint_gain = variant.model.snr(10.0, 0.01)[0] / model.snr(10.0, 0.01)[0]
        bright_gain = variant.model.snr(12_000.0, 0.01)[0] / model.snr(12_000.0, 0.01)[0]
        assert faint_gain == pytest.approx(1.0, abs=0.02)
        assert bright_gain > 1.25

    def test_every_counterfactual_carries_a_plain_language_description(
        self, model: CameraModel
    ):
        for variant in counterfactuals(model):
            assert len(variant.description) > 40
            assert variant.name


class TestRegimeMap:
    def test_map_covers_the_plane_and_labels_every_cell(self, model: CameraModel):
        exposures = np.logspace(-4, 0, 12)
        rates = np.logspace(2, 7, 10)
        result = model.regime_map(exposures, rates)
        assert result["regime_index"].shape == (rates.size, exposures.size)
        assert result["regime_index"].min() >= 0
        assert result["regime_index"].max() < result["regime_names"].size

    def test_faint_short_corner_is_read_limited(self, model: CameraModel):
        result = model.regime_map(np.array([1e-4]), np.array([1e2]))
        names = result["regime_names"]
        assert names[result["regime_index"][0, 0]] == "read"


class TestIntegrityGates:
    def test_clipped_dark_is_rejected(self):
        """A pedestal at zero truncates the noise and must be caught."""
        rng = np.random.default_rng(0)
        clipped = np.clip(rng.normal(1.0, 2.0, size=(20, 64, 64)), 0, None).astype(np.uint16)
        result = digital.black_level_clipping(clipped)
        assert not result.passed
        assert result.fatal
        assert "truncat" in result.detail

    def test_healthy_dark_passes(self, sensor: SyntheticSensor):
        result = digital.black_level_clipping(sensor.dark_frames(20, 0.0001))
        assert result.passed
        assert not result.fatal

    def test_left_justified_data_is_caught(self, sensor: SyntheticSensor):
        """The 16x trap: 12-bit data placed in the high bits of a 16-bit word."""
        frames = sensor.dark_frames(4, 0.0001).astype(np.uint16) << 4
        result = digital.bit_alignment(frames, declared_bit_depth=12)
        assert not result.passed
        assert result.fatal
        assert "left-justified" in result.detail
        assert result.metrics["shift"].value == 4

    def test_right_justified_data_passes(self, sensor: SyntheticSensor):
        rng = np.random.default_rng(3)
        frames = rng.integers(0, 4096, size=(4, 64, 64), dtype=np.uint16)
        result = digital.bit_alignment(frames, declared_bit_depth=12)
        assert result.passed

    def test_test_pattern_mismatch_is_fatal(self):
        expected = np.arange(64, dtype=np.uint16).reshape(8, 8)
        observed = expected.copy()
        observed[3, 3] += 1
        result = digital.test_pattern_fidelity(observed, expected)
        assert not result.passed
        assert result.fatal

    def test_test_pattern_exact_match_passes(self):
        expected = np.arange(64, dtype=np.uint16).reshape(8, 8)
        assert digital.test_pattern_fidelity(expected.copy(), expected).passed

    def test_missing_codes_detected(self):
        """An ADC that never emits odd codes."""
        rng = np.random.default_rng(5)
        values = rng.integers(1000, 3000, size=200_000, dtype=np.int64)
        result = digital.missing_codes((values & ~1).astype(np.uint16), bit_depth=12)
        assert not result.passed
        assert result.metrics["missing_codes"].value > 500

    def test_healthy_ramp_has_no_missing_codes(self):
        rng = np.random.default_rng(6)
        values = rng.integers(1000, 3000, size=200_000, dtype=np.uint16)
        assert digital.missing_codes(values, bit_depth=12).passed

    def test_fatal_gate_stops_the_run(self):
        gates = [
            digital.GateResult("ok", True, "fine"),
            digital.GateResult("bad", False, "broken", fatal=True),
        ]
        proceed, message = digital.run_gates(gates)
        assert not proceed
        assert "bad" in message


class TestDefects:
    def test_hot_pixels_are_found(self, sensor: SyntheticSensor):
        darks = sensor.dark_frames(32, exposure_s=0.5)
        found = defects.find_hot_pixels(dark_metrics.dark_signal_map(darks))
        injected = sensor.hot_pixel_indices[0].size
        assert found.count >= 0.5 * injected, (
            f"found {found.count} hot pixels, {injected} were injected"
        )

    def test_cluster_geometry_distinguishes_repairable_from_not(self):
        """The point of the module: 40 clustered defects are worse than 400 isolated."""
        mask = np.zeros((64, 64), dtype=bool)
        mask[10, 10] = True  # isolated
        mask[20:25, 20:25] = True  # a 25-pixel block
        result = defects._build_map("hot", mask, 6.0)
        assert result.isolated_count == 1
        assert result.largest_cluster == 25
        assert result.clustered_count == 25

    def test_dead_column_is_reported(self):
        mask = np.zeros((64, 64), dtype=bool)
        mask[:, 17] = True
        result = defects._build_map("dead", mask, 0.5)
        assert result.affected_columns == (17,)
        assert result.affected_rows == ()

    def test_noisy_pixels_are_found_without_a_mean_anomaly(self):
        """RTS pixels have ordinary means, so only the temporal search finds them."""
        rng = np.random.default_rng(9)
        frames = rng.normal(100.0, 2.0, size=(64, 48, 48))
        frames[:, 5, 5] += rng.normal(0.0, 20.0, size=64)
        found = defects.find_noisy_pixels(frames)
        assert found.mask[5, 5]

        quiet = defects.find_hot_pixels(frames.mean(axis=0))
        assert not quiet.mask[5, 5], "a mean dark frame should not reveal an RTS pixel"


class TestSpectrogram:
    def test_column_fpn_is_separated_from_pixel_fpn(self):
        """Injected column banding must land in the column term, not the pixel one."""
        truth = SensorTruth(width=128, height=128, seed=21, dsnu_e=1.0, column_fpn_e=6.0)
        sensor = SyntheticSensor(truth)
        mean_dark = dark_metrics.dark_signal_map(sensor.dark_frames(64, 0.0001))

        parts = spectrogram.decompose_fpn(mean_dark)
        assert parts["fpn_column_dn"].value > 3 * parts["fpn_row_dn"].value
        assert parts["fpn_column_dn"].value > parts["fpn_pixel_dn"].value

    def test_pure_pixel_fpn_shows_no_banding(self):
        truth = SensorTruth(width=128, height=128, seed=22, dsnu_e=5.0)
        sensor = SyntheticSensor(truth)
        mean_dark = dark_metrics.dark_signal_map(sensor.dark_frames(64, 0.0001))

        parts = spectrogram.decompose_fpn(mean_dark)
        assert parts["fpn_pixel_dn"].value > 5 * parts["fpn_column_dn"].value

    def test_periodic_interference_appears_as_a_peak(self):
        """A sinusoidal pickup must be located in frequency, not just counted."""
        rows, cols = 64, 128
        period = 8.0
        x = np.arange(cols)
        pattern = 5.0 * np.sin(2 * np.pi * x / period)
        image = np.tile(pattern, (rows, 1)) + np.random.default_rng(2).normal(0, 0.5, (rows, cols))

        result = spectrogram.spectrogram(image, axis="horizontal")
        assert result.peaks
        assert result.peaks[0].period_pixels == pytest.approx(period, rel=0.1)
        assert result.structured_fraction > 0.5

    def test_white_noise_has_no_peaks(self):
        image = np.random.default_rng(4).normal(0, 3.0, (64, 128))
        result = spectrogram.spectrogram(image, axis="horizontal")
        assert result.structured_fraction < 0.3


class TestDarkMetrics:
    def test_dark_current_recovers_injected_rate(self, sensor: SyntheticSensor):
        exposures = np.array([0.05, 0.1, 0.2, 0.4, 0.8, 1.2])
        means = np.array(
            [float(np.mean(sensor.dark_frames(4, float(t)))) for t in exposures]
        )
        gain = Estimate.exact(sensor.truth.gain_dn_per_e, "DN/e-")
        result = dark_metrics.dark_current(exposures, means, gain, temperature_c=38.0)
        assert result.value == pytest.approx(sensor.truth.dark_current_e_per_s, rel=0.15)

    def test_dark_current_without_temperature_is_degraded(self, sensor: SyntheticSensor):
        exposures = np.array([0.05, 0.2, 0.5, 1.0])
        means = np.array(
            [float(np.mean(sensor.dark_frames(2, float(t)))) for t in exposures]
        )
        gain = Estimate.exact(sensor.truth.gain_dn_per_e, "DN/e-")
        result = dark_metrics.dark_current(exposures, means, gain, temperature_c=None)
        assert result.status.value == "DEGRADED"
        assert "doubles" in result.reason

    def test_doubling_temperature_recovers_an_exponential_trend(self):
        temps = np.array([30.0, 33.0, 36.0, 39.0, 42.0, 45.0])
        currents = 10.0 * 2.0 ** ((temps - 30.0) / 7.0)
        result = dark_metrics.dark_current_doubling_temperature(temps, currents)
        assert result.value == pytest.approx(7.0, rel=0.05)

    def test_rts_tail_is_flagged(self):
        """A heavy-tailed noise population must not be summarized by one sigma."""
        rng = np.random.default_rng(11)
        frames = rng.normal(100.0, 2.0, size=(64, 64, 64))
        rts = rng.choice(64 * 64, size=200, replace=False)
        flat_view = frames.reshape(64, -1)
        flat_view[:, rts] += rng.normal(0.0, 15.0, size=(64, 200))

        result = dark_metrics.read_noise_distribution(frames)
        assert result["read_noise_excess_kurtosis"].value > 1.0
        assert result["read_noise_typical_dn"].status.value == "DEGRADED"
        assert result["read_noise_p999_dn"].value > 2 * result["read_noise_typical_dn"].value

    def test_clean_gaussian_noise_is_not_flagged(self, sensor: SyntheticSensor):
        result = dark_metrics.read_noise_distribution(sensor.dark_frames(64, 0.0001))
        assert abs(result["read_noise_excess_kurtosis"].value) < 1.0
        assert result["read_noise_typical_dn"].status.value == "OK"


class TestAllan:
    def test_white_noise_falls_with_minus_half_slope(self):
        rng = np.random.default_rng(13)
        series = rng.normal(1000.0, 5.0, size=4096)
        result = allan_deviation(series, sample_period_s=0.1)
        slope = result.slope_between(result.tau_s[0], result.tau_s[-1])
        assert slope == pytest.approx(-0.5, abs=0.1)

    def test_drift_creates_a_minimum(self):
        """The whole point: past the minimum, averaging makes things worse."""
        rng = np.random.default_rng(14)
        n = 4096
        noise = rng.normal(0.0, 5.0, size=n)
        drift = np.linspace(0.0, 40.0, n)
        result = allan_deviation(1000.0 + noise + drift, sample_period_s=0.1)

        assert 0 < result.optimal_index < result.tau_s.size - 1, (
            "a drifting series must show an interior Allan minimum"
        )
        assert result.deviation[-1] > result.floor * 1.5

    def test_summary_flags_a_run_that_was_too_short(self):
        rng = np.random.default_rng(15)
        result = allan_deviation(rng.normal(0.0, 1.0, size=512), sample_period_s=1.0)
        summary = result.summary()
        assert summary["optimal_averaging_time_s"].status.value == "DEGRADED"
        assert "longer" in summary["optimal_averaging_time_s"].reason


class TestMissingCodesNeedsARealRamp:
    """Regression from the first run on real hardware.

    With the lens capped, block B's "ramp" is dark frames plus a few thousand
    hot pixels. Those outliers stretch the occupied span across thousands of
    codes while almost none of them are visited, and the Poisson uniformity
    model then reported 3196 missing codes on a healthy converter.
    """

    def test_dark_frame_with_hot_pixels_is_not_called_a_converter_fault(self):
        rng = np.random.default_rng(77)
        frames = rng.normal(126.0, 0.8, size=(12, 400, 400))
        # A sparse population of bright pixels, each pinned to *its own* value
        # frame after frame -- which is what makes them fixed-pattern. Redrawing
        # their values every frame would densely fill the code space and miss
        # the very situation this guard exists for.
        # 0.09% of pixels, which is the rate actually measured on the Basler
        # acA1920 (1987 of 2.3 M). An exaggerated rate would put the outliers
        # inside the 99th percentile and defeat the guard being tested.
        n_hot = round(0.0009 * 400 * 400)
        hot = rng.choice(400 * 400, size=n_hot, replace=False)
        hot_levels = rng.uniform(200, 3800, size=n_hot)
        flat = frames.reshape(12, -1)
        flat[:, hot] = hot_levels + rng.normal(0, 0.8, size=(12, n_hot))
        data = np.clip(frames, 0, 4095).astype(np.uint16)

        result = digital.missing_codes(data, bit_depth=12)
        assert result.passed
        assert "NOT ASSESSED" in result.detail

    def test_a_genuine_ramp_is_still_assessed(self):
        rng = np.random.default_rng(78)
        values = rng.integers(500, 3500, size=400_000, dtype=np.uint16)
        assert digital.missing_codes(values, bit_depth=12).passed

    def test_a_genuine_ramp_with_dropped_codes_still_fails(self):
        rng = np.random.default_rng(79)
        values = rng.integers(500, 3500, size=400_000, dtype=np.int64)
        # An ADC that never emits codes divisible by 4.
        broken = values[values % 4 != 0].astype(np.uint16)
        result = digital.missing_codes(broken, bit_depth=12)
        assert not result.passed
        assert result.metrics["missing_codes"].value > 500
