"""End-to-end: drive the whole pipeline against a synthetic camera.

Covers what unit tests on estimators cannot: that acquisition writes what
analysis expects, that blocks hand results to each other in the right order,
that the electron-denominated metrics get back-filled once the gain is known,
and that a camera missing a capability degrades honestly rather than crashing.
"""

from __future__ import annotations

import itertools
import json

import numpy as np
import pytest

from camchar.acquire.lamp import NullLamp, SyntheticLamp
from camchar.core.pixel_classes import PixelClassMap
from camchar.core.run import BenchConfig, RunConfig
from camchar.core.synthetic import SensorTruth, SyntheticCamera
from camchar.pipeline import characterize


@pytest.fixture(scope="module")
def bench() -> BenchConfig:
    return BenchConfig(
        source="red LED, DC driven",
        wavelength_nm=630.0,
        source_fwhm_nm=20.0,
        diffuser="two sheets of drafting vellum",
        ambient_temperature_c=22.0,
        operator="test",
    )


@pytest.fixture(scope="module")
def quick_config() -> RunConfig:
    config = RunConfig.quick()
    config.ptc_levels = 20
    config.dark_frames = 24
    config.flat_frames = 8
    config.dark_ramp_points = 5
    config.max_dark_exposure_s = 0.5
    config.bootstrap_resamples = 40
    return config


@pytest.fixture(scope="module")
def completed_run(tmp_path_factory, bench, quick_config):
    """A full quick-profile run on a small synthetic sensor."""
    truth = SensorTruth(width=96, height=96, seed=31)
    camera = SyntheticCamera(truth)
    rate = camera.sensor.photon_rate_for_fraction(1.0, 0.01)
    lamp = SyntheticLamp(camera, rate_e_per_s=rate)
    lamp.on()

    root = tmp_path_factory.mktemp("runs")
    run = characterize(camera, bench=bench, config=quick_config, lamp=lamp, root=root)
    return run, truth


class TestPipelineCompletes:
    def test_core_blocks_ran(self, completed_run):
        run, _ = completed_run
        assert "b_digital" in run.blocks_run
        assert "c_dark" in run.blocks_run
        assert "d_ptc" in run.blocks_run, f"skipped: {run.blocks_skipped}"

    def test_run_directory_is_self_describing(self, completed_run):
        run, _ = completed_run
        for name in ("manifest.json", "metrics.json", "figures.json"):
            assert (run.directory / name).exists(), f"{name} missing"

        manifest = json.loads((run.directory / "manifest.json").read_text())
        assert manifest["provenance"]["camchar_version"]
        assert manifest["bench"]["wavelength_nm"] == 630.0
        assert manifest["capabilities"]["pixel_classes"]["kind"] == "mono"

    def test_raw_frames_are_kept_for_reprocessing(self, completed_run):
        run, _ = completed_run
        stored = list(run.raw_directory.rglob("*.npy"))
        assert len(stored) > 20, "raw frames must be retained so metrics can be re-derived"

    def test_every_metric_carries_a_status(self, completed_run):
        run, _ = completed_run
        metrics = json.loads((run.directory / "metrics.json").read_text())
        assert metrics
        for name, payload in metrics.items():
            assert payload["status"] in ("OK", "DEGRADED", "NOT_MEASURED", "INVALID")
            if payload["status"] != "OK":
                assert payload["reason"], f"{name} is {payload['status']} with no reason"


class TestMeasuredValuesAreRight:
    def test_recovers_system_gain(self, completed_run):
        run, truth = completed_run
        gain = run.metrics["system_gain_dn_per_e"]
        assert gain.is_measured
        assert gain.value == pytest.approx(truth.gain_dn_per_e, rel=0.05)

    def test_recovers_read_noise_in_electrons(self, completed_run):
        run, truth = completed_run
        assert run.metrics["read_noise_e"].value == pytest.approx(truth.read_noise_e, rel=0.10)

    def test_recovers_full_well(self, completed_run):
        run, truth = completed_run
        camera_truth = truth.full_well_effective_e
        assert run.metrics["full_well_e"].value == pytest.approx(camera_truth, rel=0.15)

    def test_recovers_dsnu(self, completed_run):
        run, truth = completed_run
        assert run.metrics["dsnu_e"].value == pytest.approx(truth.dsnu_e, rel=0.35)

    def test_recovers_prnu(self, completed_run):
        run, truth = completed_run
        assert run.metrics["prnu_pct"].value == pytest.approx(
            truth.prnu_fraction * 100.0, rel=0.35
        )

    def test_recovers_dark_current(self, completed_run):
        run, truth = completed_run
        dark_current = run.metrics["dark_current_e_per_s"]
        assert dark_current.is_measured
        assert dark_current.value == pytest.approx(truth.dark_current_e_per_s, rel=0.35)


class TestBackfilling:
    def test_electron_metrics_start_pending_and_get_filled(self, completed_run):
        """Block C cannot know K, so it leaves electron metrics NOT_MEASURED.

        Block D must fill them in from the same stored frames rather than
        re-acquiring, which is the whole point of separating acquisition from
        analysis.
        """
        run, _ = completed_run
        for name in ("read_noise_e", "dsnu_e", "dark_current_e_per_s"):
            assert run.metrics[name].is_measured, (
                f"{name} was never back-filled: {run.metrics[name].reason}"
            )

    def test_dark_current_carries_its_temperature(self, completed_run):
        run, _ = completed_run
        assert run.metrics["dark_current_e_per_s"].meta.get("temperature_c") is not None


class TestReasoningViews:
    def test_headline_sentence_is_produced(self, completed_run):
        run, _ = completed_run
        headline = run.figures["headline"]
        assert "Shot-noise-limited" in headline or "no shot-noise-limited" in headline

    def test_noise_budget_decomposes_into_named_terms(self, completed_run):
        run, _ = completed_run
        budget = run.figures["noise_budget"]
        assert set(budget["components"]) == {"read", "shot", "dark", "photo_fpn", "dark_fpn"}
        total = np.array(budget["total"])
        assert np.all(total > 0)

    def test_counterfactuals_are_present_and_unranked(self, completed_run):
        run, _ = completed_run
        variants = run.figures["counterfactuals"]["variants"]
        assert len(variants) == 4
        for variant in variants:
            assert variant["description"]
            assert "max_gain" in variant
        # No ordering key, no recommendation field: the report draws them, the
        # reader decides.
        assert not any("recommend" in json.dumps(v).lower() for v in variants)

    def test_regime_map_covers_the_operating_plane(self, completed_run):
        run, _ = completed_run
        regime_map = run.figures["regime_map"]
        index = np.array(regime_map["regime_index"])
        assert index.shape == (48, 48)
        # A real camera's operating plane should contain more than one regime.
        assert len(np.unique(index)) >= 3

    def test_crossovers_are_derived(self, completed_run):
        run, truth = completed_run
        crossover = run.metrics["read_shot_crossover_e"]
        assert crossover.value == pytest.approx(truth.read_noise_e**2, rel=0.25)


class TestDegradesHonestly:
    def test_without_a_lamp_the_run_still_produces_dark_metrics(
        self, tmp_path, bench, quick_config
    ):
        """A bench with no switchable source must degrade, not crash."""
        camera = SyntheticCamera(SensorTruth(width=64, height=64, seed=33))
        run = characterize(
            camera, bench=bench, config=quick_config, lamp=NullLamp(), root=tmp_path
        )

        assert "c_dark" in run.blocks_run
        assert "d_ptc" in run.blocks_skipped
        assert "switchable" in run.blocks_skipped["d_ptc"]

        # Dark-side metrics in DN survive.
        assert run.metrics["read_noise_dn"].is_measured
        assert run.metrics["dark_offset_dn"].is_measured
        # Electron-denominated ones say what is missing.
        assert not run.metrics["read_noise_e"].is_measured
        assert "gain" in run.metrics["read_noise_e"].reason
        assert not run.metrics["operating_summary"].is_measured

    def test_clipped_black_level_aborts_the_run(self, tmp_path, bench, quick_config):
        """A camera whose pedestal truncates the noise must be stopped."""
        truth = SensorTruth(width=64, height=64, seed=35, offset_dn=0.0)
        camera = SyntheticCamera(truth)
        rate = camera.sensor.photon_rate_for_fraction(1.0, 0.01)

        with pytest.raises(Exception):
            characterize(
                camera,
                bench=bench,
                config=quick_config,
                lamp=SyntheticLamp(camera, rate),
                root=tmp_path,
            )


class TestPolarizationCameraEndToEnd:
    def test_dofp_camera_runs_and_uses_per_class_statistics(
        self, tmp_path, bench, quick_config
    ):
        """The next camera in the queue, driven through the same code path."""
        truth = SensorTruth(
            width=96,
            height=96,
            seed=41,
            prnu_fraction=0.010,
            class_gains={"pol0": 1.00, "pol45": 0.95, "pol90": 1.06, "pol135": 0.92},
        )
        camera = SyntheticCamera(truth, PixelClassMap.dofp(polar_phase=0))
        rate = camera.sensor.photon_rate_for_fraction(1.0, 0.01)
        run = characterize(
            camera,
            bench=bench,
            config=quick_config,
            lamp=SyntheticLamp(camera, rate),
            root=tmp_path,
        )

        assert run.capabilities.is_polarization
        assert run.capabilities.pixel_classes.kind == "dofp"

        # The per-class figure recovers the injected PRNU...
        assert run.metrics["prnu_pct"].value == pytest.approx(1.0, rel=0.4)
        # ...while the class-blind one finds the mosaic, and is labelled as such.
        naive = run.metrics["prnu_naive_across_classes_pct"]
        assert naive.value > 3 * run.metrics["prnu_pct"].value
        assert "Not a property of the sensor" in naive.meta.get("note", "")

        # The mosaic itself is reported as the calibration constant it is.
        assert run.metrics["prnu_cross_class_pct"].value > 3.0


class TestTemperatureAccessor:
    """Regression: the probe and the blocks must agree on the method name.

    camchar originally looked for ``get_temperature()``, which the synthetic
    camera happened to have and the Basler did not. Every synthetic test passed
    while real runs silently dropped the temperature tag off dark current --
    which, since dark current roughly doubles every 6-8 C, is the one tag that
    figure cannot do without.
    """

    def test_synthetic_camera_uses_the_camerabase_contract(self):
        camera = SyntheticCamera(SensorTruth(width=32, height=32))
        assert hasattr(camera, "get_sensor_temperature_c")
        assert camera.get_sensor_temperature_c() is not None

    def test_probe_finds_it(self):
        from camchar.core import capability

        camera = SyntheticCamera(SensorTruth(width=32, height=32))
        assert capability.probe(camera).has_temperature
        assert capability.read_temperature(camera) == pytest.approx(38.0)

    def test_blocks_helper_agrees_with_the_probe(self):
        from camchar.acquire.blocks import Block
        from camchar.core import capability

        camera = SyntheticCamera(SensorTruth(width=32, height=32))
        assert Block.temperature(camera) == capability.read_temperature(camera)

    def test_camera_without_temperature_reports_none(self):
        class NoTemperature:
            def has_temperature_readback(self) -> bool:
                return True

            def get_sensor_temperature_c(self):
                return None

        from camchar.core import capability

        assert capability.read_temperature(NoTemperature()) is None
        assert not capability.probe(NoTemperature()).has_temperature


class TestNonUniformFieldIsRefused:
    """A badly uneven field must stop the sweep, not bias it.

    Found on the real bench: the illuminated patch landed on one corner, so the
    frame mean kept creeping for hundreds of milliseconds after the bright part
    had clipped. Saturation was located a thousand times too long, every sweep
    rung sat in the clipped region, and the fitted gain would have been an
    average over incompatible regimes -- a plausible number that is not K.
    """

    def test_severe_non_uniformity_aborts_the_photon_transfer_block(
        self, tmp_path, bench, quick_config
    ):
        from camchar.acquire.d_ptc import UNIFORMITY_ABORT

        truth = SensorTruth(width=96, height=96, seed=71, illumination_falloff=1.6)
        camera = SyntheticCamera(truth)
        rate = camera.sensor.photon_rate_for_fraction(1.0, 0.01)
        run = characterize(
            camera,
            bench=bench,
            config=quick_config,
            lamp=SyntheticLamp(camera, rate),
            root=tmp_path,
        )

        assert "d_ptc" in run.blocks_skipped
        reason = run.blocks_skipped["d_ptc"]
        assert "illumination varies" in reason
        assert f"{100 * UNIFORMITY_ABORT:.0f}%" in reason
        assert "overfills the sensor" in reason

    def test_a_flat_field_is_not_refused(self, tmp_path, bench, quick_config):
        truth = SensorTruth(width=96, height=96, seed=72, illumination_falloff=0.04)
        camera = SyntheticCamera(truth)
        rate = camera.sensor.photon_rate_for_fraction(1.0, 0.01)
        run = characterize(
            camera,
            bench=bench,
            config=quick_config,
            lamp=SyntheticLamp(camera, rate),
            root=tmp_path,
        )
        assert "d_ptc" in run.blocks_run, run.blocks_skipped.get("d_ptc")


class TestLampHandlingIsMinimal:
    """Every lamp change is someone walking to the bench and moving a cover.

    Five interventions is what let a carefully aimed 3.4% field drift to 9.6%
    between aiming and measuring, which then degraded full well, dynamic range
    and PRNU together. The ordering exists to keep that count down.
    """

    class _CountingLamp:
        def __init__(self):
            self.sequence: list[str] = []
            self._state = None

        @property
        def can_switch(self) -> bool:
            return True

        def on(self):
            self._switch("on")

        def off(self):
            self._switch("off")

        def _switch(self, state):
            if self._state == state:
                return
            self._state = state
            self.sequence.append(state)

    def test_a_quick_run_needs_at_most_three_lamp_changes(
        self, tmp_path, bench, quick_config
    ):
        camera = SyntheticCamera(SensorTruth(width=64, height=64, seed=81))
        lamp = self._CountingLamp()
        # The synthetic camera's illumination follows the lamp.
        rate = camera.sensor.photon_rate_for_fraction(1.0, 0.01)
        real_on, real_off = lamp.on, lamp.off

        def on():
            real_on()
            camera.illumination_e_per_s = rate

        def off():
            real_off()
            camera.illumination_e_per_s = 0.0

        lamp.on, lamp.off = on, off
        lamp.on()
        lamp.sequence.clear()
        lamp._state = "on"

        run = characterize(
            camera, bench=bench, config=quick_config, lamp=lamp, root=tmp_path
        )
        assert "d_ptc" in run.blocks_run, run.blocks_skipped.get("d_ptc")

        changes = lamp.sequence
        # The trailing "on" is the run putting the lamp back afterwards, not a
        # step the measurement waits on, so three interventions are actually
        # asked of the operator: cover, uncover, cover.
        assert changes[-1] == "on", f"the run should leave the lamp on: {changes}"
        during_measurement = changes[:-1]
        assert len(during_measurement) <= 3, (
            f"a quick run should ask for at most three lamp changes, got "
            f"{len(during_measurement)}: {during_measurement}"
        )
        assert during_measurement == ["off", "on", "off"], (
            f"expected cover -> uncover -> cover, got {during_measurement}"
        )
        # And they must alternate -- a repeat would be pure wasted handling.
        assert all(a != b for a, b in itertools.pairwise(changes))
