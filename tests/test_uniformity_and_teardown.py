"""Regression tests for three defects found on real hardware, 2026-08-03.

1. Illumination uniformity was measured on RAW frames. The black-level
   pedestal inflates the denominator, so the same physical field reads as
   more uniform the darker the frame is. On the bench this made a field
   report 2.07% at the sweep-start gate and 6.66% at the brightest rung --
   a fictitious 3x "drift" that was entirely the pedestal.

2. The bench darkness check grabbed frames at whatever exposure the camera
   happened to be at. A leak contributing 47 DN/s is 0.01 DN at 200 us and
   invisible, but 95 DN over the 2 s dark ramp, where it lands in dark
   current. The check passed a bench whose dark frames were contaminated.

3. The aim view restored the pixel format inside `finally` without stopping
   the stream, so every Ctrl-C raised DeviceError and the format was never
   restored.
"""

from __future__ import annotations

import numpy as np
import pytest

from camchar.core.synthetic import SensorTruth, SyntheticSensor
from camchar.metrics.common import field_uniformity

from .conftest import make_ptc_dataset


def _dataset(offset_dn: float, falloff: float = 0.12, seed: int = 7):
    truth = SensorTruth(
        width=192,
        height=192,
        offset_dn=offset_dn,
        illumination_falloff=falloff,
        prnu_fraction=0.01,
        seed=seed,
    )
    return make_ptc_dataset(SyntheticSensor(truth), n_levels=12, with_revisit=False)


# --- defect 1: uniformity must not depend on the pedestal --------------------


def test_uniformity_is_independent_of_black_level_pedestal():
    """The physical field is identical; only the pedestal differs.

    This is the exact bench failure: raising the pedestal made the field
    look flatter, because peak-to-peak was divided by a mean that included
    a constant offset carrying no illumination structure.
    """
    low = _dataset(offset_dn=60.0).illumination_uniformity()
    high = _dataset(offset_dn=600.0).illumination_uniformity()

    assert np.isfinite(low) and np.isfinite(high)
    assert low == pytest.approx(high, rel=0.15), (
        f"pedestal changed measured uniformity: {low:.4f} vs {high:.4f}. "
        "The dark frame is not being subtracted."
    )


def test_uniformity_is_independent_of_exposure_level():
    """Same field measured at a faint rung and a bright one must agree.

    Comparing a gate measured at minimum exposure against a figure measured
    near saturation is what produced the phantom 3x drift.
    """
    dataset = _dataset(offset_dn=200.0)
    points = sorted(dataset.points, key=lambda p: p.stats(1.0).mean_lit)
    faint, bright = points[1], points[-3]

    u_faint = field_uniformity(faint.lit, faint.dark)
    u_bright = field_uniformity(bright.lit, bright.dark)

    assert u_faint == pytest.approx(u_bright, rel=0.20), (
        f"uniformity drifted with exposure: {u_faint:.4f} at "
        f"{faint.stats(1.0).mean_lit:.0f} DN vs {u_bright:.4f} at {bright.stats(1.0).mean_lit:.0f} DN"
    )


def test_uniformity_recovers_the_injected_falloff():
    """A field built with a known falloff must measure as that falloff."""
    truth = SensorTruth(
        width=192,
        height=192,
        offset_dn=100.0,
        illumination_falloff=0.20,
        prnu_fraction=0.005,
        seed=11,
    )
    sensor = SyntheticSensor(truth)
    dataset = make_ptc_dataset(sensor, n_levels=12, with_revisit=False)

    # Ground truth straight off the sensor's own lamp profile, through the
    # same region and blur the estimator uses.
    expected = field_uniformity(
        sensor.illumination_map[None, :, :],
        np.zeros((1,) + sensor.illumination_map.shape),
    )
    measured = dataset.illumination_uniformity()

    assert measured == pytest.approx(expected, rel=0.25), (
        f"measured {measured:.4f}, lamp profile says {expected:.4f}"
    )


def test_uniformity_ignores_prnu():
    """Blur must suppress pixel-to-pixel PRNU, or PRNU reads as lamp structure."""
    flat = SensorTruth(
        width=192, height=192, offset_dn=100.0, illumination_falloff=0.0, prnu_fraction=0.05, seed=5
    )
    dataset = make_ptc_dataset(SyntheticSensor(flat), n_levels=12, with_revisit=False)
    measured = dataset.illumination_uniformity()
    assert measured < 0.02, (
        f"a perfectly flat field with 5% PRNU measured {measured:.4f} "
        "uniformity; the blur is not suppressing PRNU"
    )


# --- defect 2: darkness must be checked where it matters ---------------------


class _LeakyCamera:
    """A camera in a room with the lights on: flux, not dark current.

    Contributes a fixed DN/s, so it is invisible at short exposure and
    dominant at long -- exactly the bench failure.
    """

    def __init__(self, leak_dn_per_s: float, offset_dn: float = 126.0):
        self.leak_dn_per_s = leak_dn_per_s
        self.offset_dn = offset_dn
        self.exposure_us = 200
        self._rng = np.random.default_rng(3)

    def get_bit_depth(self) -> int:
        return 12

    def get_exposure_limits(self) -> tuple[int, int]:
        return (20, 2_000_000)

    def set_exposure_us(self, us: int) -> None:
        self.exposure_us = int(us)

    def get_exposure_us(self) -> int:
        return self.exposure_us

    def get_frame(self) -> np.ndarray:
        rate = self.leak_dn_per_s * next(self._wobble)
        level = self.offset_dn + rate * (self.exposure_us / 1e6)
        frame = self._rng.normal(level, 0.8, size=(64, 64))
        return np.clip(frame, 0, 4095).astype(np.uint16)

    @property
    def _wobble(self):
        """Ambient light is not stable; dark current is. Subclasses vary it."""
        while True:
            yield 1.0


def test_darkness_check_catches_a_leak_only_visible_at_long_exposure():
    from camchar.bench import check_darkness_over_exposure

    leaky = _LeakyCamera(leak_dn_per_s=47.4)
    check = check_darkness_over_exposure(leaky)
    assert not check.ok, (
        "a 47 DN/s leak must fail the darkness check -- it contributes "
        "95 DN over the 2 s dark ramp and lands in dark current"
    )
    assert "leak" in (check.detail + check.advice).lower()


def test_darkness_check_passes_a_genuinely_dark_bench():
    from camchar.bench import check_darkness_over_exposure

    check = check_darkness_over_exposure(_LeakyCamera(leak_dn_per_s=0.0))
    assert check.ok, f"a dark bench must pass: {check.detail}"


def test_darkness_check_restores_the_exposure_it_found():
    from camchar.bench import check_darkness_over_exposure

    cam = _LeakyCamera(leak_dn_per_s=0.0)
    cam.set_exposure_us(1234)
    check_darkness_over_exposure(cam)
    assert cam.get_exposure_us() == 1234, "the check must leave the camera as found"


# --- defect 3: teardown must stop the stream before restoring ----------------


class _StrictCamera:
    """Mimics the real driver: format cannot change while streaming."""

    def __init__(self) -> None:
        self.streaming = False
        self.pixel_format = "Mono8"
        self.black_level = 0.0
        self.stop_calls = 0

    def start_streaming(self) -> None:
        self.streaming = True

    def stop_streaming(self) -> None:
        self.streaming = False
        self.stop_calls += 1

    def set_pixel_format(self, fmt: str) -> None:
        if self.streaming:
            raise RuntimeError(
                "Cannot change pixel_format while streaming — stop_streaming() first"
            )
        self.pixel_format = fmt

    def get_pixel_format(self) -> str:
        return self.pixel_format

    def set_black_level(self, level: float) -> None:
        if self.streaming:
            raise RuntimeError("Cannot change black_level while streaming")
        self.black_level = level


def test_teardown_stops_streaming_before_restoring():
    from camchar.cli import restore_camera

    cam = _StrictCamera()
    cam.set_pixel_format("Mono8")
    cam.start_streaming()

    restore_camera(cam, fmt={"previous": "Mono8"}, level={"previous": 12.0})

    assert cam.stop_calls == 1, "teardown must stop the stream first"
    assert cam.pixel_format == "Mono8", "pixel format was not restored"
    assert cam.black_level == 12.0, "black level was not restored"
    assert not cam.streaming


def test_teardown_restores_format_even_if_black_level_fails():
    """One failing restore must not abandon the others."""
    from camchar.cli import restore_camera

    cam = _StrictCamera()

    def boom(_level):
        raise RuntimeError("black level restore failed")

    cam.set_black_level = boom  # type: ignore[method-assign]
    cam.start_streaming()

    restore_camera(cam, fmt={"previous": "Mono12"}, level={"previous": 5.0})

    assert cam.pixel_format == "Mono12", (
        "a failure restoring black level must not prevent the format restore"
    )


def test_teardown_is_a_no_op_when_nothing_was_changed():
    from camchar.cli import restore_camera

    cam = _StrictCamera()
    restore_camera(cam, fmt=None, level=None)
    assert cam.pixel_format == "Mono8"


# --- the three estimators must not drift apart again -------------------------


def test_aim_view_and_the_run_gate_agree_on_the_same_field():
    """The aim view's target has to mean what the measurement means.

    These were three separate implementations -- `np.ptp` over 12x12 blocks in
    the aim view, `np.ptp` over `_coarse` blocks in the bench pre-flight, and a
    third in the photon-transfer gate. They disagreed by more than the 3% limit
    they were all comparing against, so a field could be aimed to "2.5%",
    pre-flighted as fine, and then gated at something else entirely.
    """
    from camchar.aim import analyze_frame

    truth = SensorTruth(
        width=192,
        height=192,
        offset_dn=120.0,
        illumination_falloff=0.18,
        prnu_fraction=0.01,
        seed=23,
    )
    sensor = SyntheticSensor(truth)
    lit = sensor.frames(2, 0.005, sensor.photon_rate_for_fraction(0.5, 0.005))

    from_aim = (
        analyze_frame(lit[0], dn_max=4095, black_level=truth.offset_dn)["uniformity_pct"] / 100.0
    )
    from_metric = field_uniformity(lit, np.full(lit.shape, truth.offset_dn))

    assert from_aim == pytest.approx(from_metric, rel=0.20), (
        f"aim view says {from_aim:.4f}, the run's estimator says {from_metric:.4f}"
    )


def test_bench_preflight_uniformity_uses_the_shared_estimator():
    from camchar.bench import _check_uniformity

    truth = SensorTruth(
        width=192,
        height=192,
        offset_dn=120.0,
        illumination_falloff=0.18,
        prnu_fraction=0.01,
        seed=23,
    )
    sensor = SyntheticSensor(truth)
    lit = sensor.frames(4, 0.005, sensor.photon_rate_for_fraction(0.5, 0.005))

    check = _check_uniformity(lit, dn_max=4095, dark_level=truth.offset_dn)
    expected = field_uniformity(lit, np.full(lit.shape, truth.offset_dn))

    # The check reports a percentage in its detail string; parse it back out.
    import re

    found = re.search(r"([\d.]+)%", check.detail)
    assert found, f"no percentage in {check.detail!r}"
    assert float(found.group(1)) == pytest.approx(100 * expected, rel=0.05)


class _VaryingLeakCamera(_LeakyCamera):
    """Ambient light: the same nominal rate, drifting between measurements.

    This is the real failure. On the bench the same measurement moved 4x in
    two minutes and 240x between two consecutive commands, while the sealed
    version repeated to 0.6%. Variability, not magnitude, is what identifies
    a leak -- magnitude alone cannot, because dark current is the same kind
    of signal.
    """

    _LEVELS = (0.4, 1.0, 2.5)

    def set_exposure_us(self, us: int) -> None:
        # A new ramp starts at the shortest exposure; the room has moved on.
        if int(us) <= 1_000:
            self._ramp = getattr(self, "_ramp", -1) + 1
        super().set_exposure_us(us)

    @property
    def _wobble(self):
        level = self._LEVELS[getattr(self, "_ramp", 0) % len(self._LEVELS)]
        while True:
            yield level


def test_darkness_check_accepts_real_dark_current_that_is_stable():
    """The bug this replaced: a correctly sealed bench was called MARGINAL.

    0.335 DN/s is what the reference camera genuinely produces at 40 C --
    about 2.9 e-/s. A threshold low enough to catch a leak fails on this, so
    the check must judge stability instead of magnitude.
    """
    from camchar.bench import check_darkness_over_exposure

    check = check_darkness_over_exposure(_LeakyCamera(leak_dn_per_s=0.335))
    assert check.ok, f"stable dark current must pass: {check.detail}"
    assert "dark current" in check.detail.lower()


def test_darkness_check_catches_a_leak_by_its_instability():
    """Same magnitude as the test above, but varying. Must fail."""
    from camchar.bench import check_darkness_over_exposure

    check = check_darkness_over_exposure(_VaryingLeakCamera(leak_dn_per_s=0.335))
    assert not check.ok, f"a varying signal must fail: {check.detail}"
    assert "ambient" in (check.detail + check.advice).lower()


def test_darkness_check_reports_where_a_leak_enters():
    """The direction is the actionable part -- it says where to look."""
    from camchar.bench import _accumulation_shape

    frame = np.ones((64, 64)) * 2.0
    frame[:, 48:] = 20.0  # bright down the right-hand edge
    assert "right" in _accumulation_shape(frame)

    frame = np.ones((64, 64)) * 2.0
    frame[:16, :] = 20.0  # bright along the top
    assert "top" in _accumulation_shape(frame)

    assert "flat" in _accumulation_shape(np.ones((64, 64)) * 5.0)


# --- defect 4: a shadow is not a dead pixel ---------------------------------


def _flat_pair(response_map: np.ndarray, pedestal: float = 126.0):
    """A (flat, dark) stack pair with a given per-pixel response."""
    rng = np.random.default_rng(11)
    dark = rng.normal(pedestal, 0.8, size=(2, *response_map.shape))
    flat = dark + response_map
    return flat, dark


def test_a_shadow_is_not_a_dead_pixel():
    """Dust on the diffuser halves the light reaching a patch of pixels.

    Those pixels are working perfectly. The old threshold of 0.5x median
    called them dead: three runs reported 1468, then 1054, then 0 "dead"
    pixels as the optical path changed, and the pixels flagged on the first
    run measured 100.1% of median on the third. Nothing in any run responded
    below 29.7% of median -- there were never any dead pixels at all.
    """
    from camchar.metrics.defects import find_dead_pixels

    response = np.full((128, 128), 1800.0)
    response[40:60, 40:60] *= 0.45  # a dust shadow, pixels still responding
    flat, dark = _flat_pair(response)

    result = find_dead_pixels(flat.mean(axis=0), dark.mean(axis=0))
    assert result.count == 0, (
        f"{result.count} pixels responding at 45% of median were called dead; "
        "a shadow is not a broken photodiode"
    )


def test_genuinely_dead_pixels_are_still_found():
    """A broken photodiode responds at essentially zero, not at 45%."""
    from camchar.metrics.defects import find_dead_pixels

    response = np.full((128, 128), 1800.0)
    rng = np.random.default_rng(3)
    ys, xs = rng.integers(0, 128, 40), rng.integers(0, 128, 40)
    response[ys, xs] = 0.0
    flat, dark = _flat_pair(response)

    result = find_dead_pixels(flat.mean(axis=0), dark.mean(axis=0))
    assert result.count == len({*zip(ys.tolist(), xs.tolist())}), (
        f"expected the injected dead pixels, found {result.count}"
    )


def test_dead_pixels_are_found_even_inside_a_shadow():
    """The two effects are independent: a dead pixel in a shadowed region is
    still dead, and must not be masked by the shadow around it."""
    from camchar.metrics.defects import find_dead_pixels

    response = np.full((128, 128), 1800.0)
    response[40:60, 40:60] *= 0.45
    response[50, 50] = 0.0  # one genuinely dead pixel, inside the shadow
    flat, dark = _flat_pair(response)

    result = find_dead_pixels(flat.mean(axis=0), dark.mean(axis=0))
    assert result.count == 1, f"expected exactly the dead pixel, got {result.count}"
