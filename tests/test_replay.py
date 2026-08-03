"""Re-deriving a stored run from its raw frames.

The point of keeping every raw frame is being able to answer a question the
run did not ask. When an estimator is corrected -- as three were on
2026-08-03 -- the frames are still good and only the derivation was wrong, so
the run should be re-derivable without going back to the bench.

This is only possible because every block splits ``acquire`` (touches the
camera) from ``analyze`` (touches only stored frames), and because every
``add_metrics``/``add_gate`` call lives in ``analyze``. Replay re-runs the
second half. If a metric ever migrates into ``acquire``, replay silently stops
reproducing it -- ``test_replay_reproduces_every_metric`` is what catches that.
"""

from __future__ import annotations

import json

import pytest

from camchar.acquire.lamp import SyntheticLamp
from camchar.core.run import BenchConfig, RunConfig
from camchar.core.synthetic import SensorTruth, SyntheticCamera
from camchar.pipeline import characterize, replay


@pytest.fixture(scope="module")
def stored_run(tmp_path_factory):
    truth = SensorTruth(width=96, height=96, seed=17)
    camera = SyntheticCamera(truth)
    lamp = SyntheticLamp(camera, rate_e_per_s=camera.sensor.photon_rate_for_fraction(1.0, 0.01))
    lamp.on()

    config = RunConfig.quick()
    config.ptc_levels = 20
    config.dark_frames = 12
    config.flat_frames = 6
    config.dark_ramp_points = 4
    config.max_dark_exposure_s = 0.5
    config.bootstrap_resamples = 20

    bench = BenchConfig(source="synthetic LED", wavelength_nm=630.0,
                        source_fwhm_nm=20.0, diffuser="none",
                        ambient_temperature_c=22.0, operator="test")
    root = tmp_path_factory.mktemp("replay_runs")
    run = characterize(camera, bench=bench, config=config, lamp=lamp, root=root)
    return run.directory


def test_replay_reproduces_every_metric(stored_run):
    """Re-derivation from frames must reproduce the original numbers.

    Bootstrap uncertainties use a seeded generator, so this is exact rather
    than approximate. A mismatch means either a metric is being set during
    acquisition -- where replay cannot reach it -- or the derivation is not
    deterministic, and both are worth knowing about.
    """
    before = json.loads((stored_run / "metrics.json").read_text())
    replay(stored_run)
    after = json.loads((stored_run / "metrics.json").read_text())

    assert set(before) == set(after), (
        f"replay changed which metrics exist: "
        f"lost {sorted(set(before) - set(after))}, "
        f"gained {sorted(set(after) - set(before))}"
    )
    for name, original in before.items():
        assert after[name]["value"] == pytest.approx(original["value"], rel=1e-9), (
            f"{name} did not reproduce: {original['value']} -> {after[name]['value']}"
        )


def test_replay_does_not_need_a_camera(stored_run):
    """The signature must not accept one -- a replay that could touch the
    bench is a replay that can change what it is re-deriving."""
    import inspect

    params = set(inspect.signature(replay).parameters)
    assert "camera" not in params, f"replay takes a camera: {params}"


def test_replay_keeps_the_run_identity(stored_run):
    manifest_before = json.loads((stored_run / "manifest.json").read_text())
    replay(stored_run)
    manifest_after = json.loads((stored_run / "manifest.json").read_text())

    assert (manifest_after["provenance"]["run_id"]
            == manifest_before["provenance"]["run_id"])
    assert (manifest_after["provenance"]["started_utc"]
            == manifest_before["provenance"]["started_utc"]), (
        "the acquisition time belongs to the acquisition, not to the re-derivation"
    )
    assert manifest_after["blocks_run"] == manifest_before["blocks_run"]


def test_replay_records_that_it_happened(stored_run):
    """A silently re-derived run is a provenance hole: the numbers would no
    longer be the ones the acquisition produced, with nothing saying so."""
    replay(stored_run)
    manifest = json.loads((stored_run / "manifest.json").read_text())

    replays = manifest.get("replays")
    assert replays, "manifest records no replay"
    last = replays[-1]
    assert last.get("at"), "replay entry has no timestamp"
    assert last.get("camchar_version"), "replay entry does not record the code version"


def test_replay_accumulates_history(stored_run):
    replay(stored_run)
    first = len(json.loads((stored_run / "manifest.json").read_text())["replays"])
    replay(stored_run)
    second = len(json.loads((stored_run / "manifest.json").read_text())["replays"])
    assert second == first + 1, "each replay must leave its own record"


def test_replay_is_idempotent(stored_run):
    replay(stored_run)
    once = json.loads((stored_run / "metrics.json").read_text())
    replay(stored_run)
    twice = json.loads((stored_run / "metrics.json").read_text())
    assert {k: v["value"] for k, v in once.items()} == pytest.approx(
        {k: v["value"] for k, v in twice.items()}, rel=1e-9
    )


def test_replay_drops_metrics_a_corrected_estimator_no_longer_emits(stored_run):
    """Stale metrics must not survive. If an estimator stops emitting a name,
    replay leaving the old value behind would be worse than not replaying."""
    metrics = json.loads((stored_run / "metrics.json").read_text())
    metrics["invented_metric_that_no_estimator_emits"] = {
        "value": 1.0, "unit": "", "status": "OK",
    }
    (stored_run / "metrics.json").write_text(json.dumps(metrics))

    replay(stored_run)
    after = json.loads((stored_run / "metrics.json").read_text())
    assert "invented_metric_that_no_estimator_emits" not in after


def test_replay_refuses_a_directory_with_no_raw_frames(tmp_path):
    empty = tmp_path / "not_a_run"
    empty.mkdir()
    with pytest.raises((FileNotFoundError, ValueError)):
        replay(empty)


def test_replay_rewrites_the_report(stored_run):
    report = stored_run / "report.html"
    if report.exists():
        report.unlink()
    replay(stored_run)
    assert report.exists(), "replay should leave a report beside the metrics"


# --- lamp interventions are a physical cost, so they are budgeted ------------


class _CountingLamp:
    """Counts *state changes*, which is what someone at the bench actually does.

    Repeat requests for a state the lamp is already in cost nothing, exactly as
    `FileLamp` treats them, so this counts transitions rather than calls.
    """

    def __init__(self, camera, rate_e_per_s: float) -> None:
        self._inner = SyntheticLamp(camera, rate_e_per_s=rate_e_per_s)
        self.transitions: list[str] = []

    @property
    def can_switch(self) -> bool:
        return True

    def on(self) -> None:
        if self.transitions[-1:] != ["on"]:
            self.transitions.append("on")
        self._inner.on()

    def off(self) -> None:
        if self.transitions[-1:] != ["off"]:
            self.transitions.append("off")
        self._inner.off()


def test_a_quick_run_costs_no_more_than_four_lamp_interventions(tmp_path):
    """Every intervention is someone walking to the bench and moving a cover,
    and handling is what knocks a carefully aimed field out of alignment.

    Four is the floor for a photon-transfer sweep with matched darks: dark for
    the integrity and dark blocks, lit for the sweep, dark again for the
    matched darks, lit once more for the drift revisit. Measuring the black
    level used to relight the source before block B immediately covered it
    again, which cost two more for nothing.
    """
    truth = SensorTruth(width=64, height=64, seed=5)
    camera = SyntheticCamera(truth)
    lamp = _CountingLamp(camera, camera.sensor.photon_rate_for_fraction(1.0, 0.01))
    lamp.on()
    lamp.transitions.clear()

    config = RunConfig.quick()
    config.ptc_levels = 8
    config.dark_frames = 4
    config.flat_frames = 4
    config.dark_ramp_points = 3
    config.max_dark_exposure_s = 0.2
    config.bootstrap_resamples = 8

    characterize(camera, bench=BenchConfig(), config=config, lamp=lamp,
                 root=tmp_path)

    assert len(lamp.transitions) <= 4, (
        f"a quick run took {len(lamp.transitions)} lamp interventions: "
        f"{lamp.transitions}"
    )
