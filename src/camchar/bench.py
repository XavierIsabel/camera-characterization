"""Bench pre-flight: is the optical setup ready for a photon-transfer run?

Sixty seconds of checks that catch the handful of setup faults which would
otherwise waste a full acquisition. Unlike the report, this *does* give advice --
it is judging the bench, not the camera, and the bench is something you adjust.

What it checks, and why each one matters:

**Saturation reachable, at a sensible exposure.** The sweep needs to walk the
sensor from near-zero to past full well. If the lamp is so bright that the
shortest possible exposure already saturates, there is nothing to sweep; if it
is so dim that saturation needs seconds, dark current contaminates the bright
end and the run takes an hour.

**Illumination flat enough.** Above ~3% non-uniformity the bright part of the
field saturates while the rest is still responding, and full well reads low.

**Lamp stable.** Drift during the sweep is indistinguishable from a curved
response, so it lands directly on linearity and PRNU.

**Darkness actually dark.** If covering the source leaves stray light, every
dark frame is contaminated and read noise, dark current and DSNU are all wrong.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import numpy as np

from camchar.acquire.lamp import Lamp
from camchar.metrics.gain import central_region

#: Exposure below which the lamp is too bright to sweep comfortably.
MIN_SATURATION_US = 2_000
#: Exposure above which dark current starts contaminating the bright end.
MAX_SATURATION_US = 200_000
#: EMVA's uniformity requirement over the measured area.
UNIFORMITY_LIMIT = 0.03


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    advice: str = ""


def preflight(camera: Any, lamp: Lamp, stability_seconds: float = 20.0) -> list[Check]:
    """Run the bench checks and return them in reading order."""
    checks: list[Check] = []
    dn_max = (1 << int(camera.get_bit_depth())) - 1
    low, high = camera.get_exposure_limits()

    lamp.off()
    dark = _grab(camera, 4)
    dark_level = float(np.mean(dark))
    checks.append(_check_darkness(dark, dn_max))

    lamp.on()
    saturation_us, plateau = _find_saturation(camera, dn_max, low, high)
    checks.append(
        _check_saturation(saturation_us, plateau, dark_level, dn_max, low, high)
    )

    if saturation_us is None or plateau <= dark_level * 1.05 + 2.0:
        return checks

    camera.set_exposure_us(int(saturation_us * 0.5))
    _grab(camera, 2)
    half = _grab(camera, 4)
    checks.append(_check_uniformity(half))
    checks.append(_check_stability(camera, stability_seconds))
    return checks


def _grab(camera: Any, n: int) -> np.ndarray:
    camera.get_frame()
    return np.stack([np.asarray(camera.get_frame()) for _ in range(n)])


def _find_saturation(
    camera: Any, dn_max: int, low: int, high: int
) -> tuple[int | None, float]:
    """Smallest exposure at which the response plateaus."""
    exposure = max(low, 50)
    previous = -1.0
    for _ in range(30):
        camera.set_exposure_us(int(exposure))
        mean = float(np.mean(_grab(camera, 1)))
        if previous > 0 and mean < 1.02 * previous:
            return int(exposure), mean
        previous = mean
        if exposure >= high:
            return None, previous
        exposure = min(int(exposure * 2), high)
    return None, previous


def _check_darkness(dark: np.ndarray, dn_max: int) -> Check:
    mean = float(np.mean(dark))
    spread = float(np.std(dark))
    # Stray light shows up as structure across the frame, not as a raised mean:
    # a raised mean alone could just be the black-level pedestal.
    smooth = central_region(np.mean(dark.astype(np.float64), axis=0), 0.9)
    structure = float(np.ptp(_coarse(smooth)))
    if structure > max(5.0 * spread, 2.0):
        return Check(
            "darkness",
            False,
            f"with the source covered the frame still varies by {structure:.1f} DN "
            f"across the field, against a temporal noise of {spread:.2f} DN",
            "Stray light is reaching the sensor. Every dark frame is contaminated, "
            "so read noise, dark current and DSNU would all be wrong. Enclose the "
            "camera, or run in a darkened room.",
        )
    return Check(
        "darkness",
        True,
        f"covered frame is flat at {mean:.1f} DN, no structure above the noise",
    )


def _check_saturation(
    saturation_us: int | None,
    plateau: float,
    dark_level: float,
    dn_max: int,
    low: int,
    high: int,
) -> Check:
    # A dark frame plateaus immediately, so the "response stopped rising" test
    # fires at the second doubling and the sweep looks blindingly bright. Check
    # against the dark pedestal first, or a disconnected lamp is misdiagnosed as
    # an over-bright one and the operator is sent to fix the wrong thing.
    if plateau <= dark_level * 1.05 + 2.0:
        return Check(
            "brightness",
            False,
            f"the frame sits at {plateau:.1f} DN against a dark level of "
            f"{dark_level:.1f} DN -- no light is reaching the sensor",
            "Check that the LED is on and powered, that the lens cap is off, and "
            "that the camera is pointed at the source. Everything the "
            "photon-transfer block measures needs light.",
        )
    if saturation_us is None:
        return Check(
            "brightness",
            False,
            f"the sensor never stopped responding, up to the maximum exposure of "
            f"{high / 1e6:.1f} s (reached {plateau:.0f} of {dn_max} counts)",
            "The lamp is too dim to saturate the sensor, so full well and dynamic "
            "range cannot be measured. Move the LED closer, raise its current, or "
            "remove a layer of diffuser.",
        )
    if saturation_us <= max(low * 4, MIN_SATURATION_US):
        return Check(
            "brightness",
            False,
            f"saturates at {saturation_us} us, close to the camera's {low} us floor",
            "Too bright: there is not enough exposure range below saturation to "
            "sweep, so the gain fit would have very few points. Move the LED "
            "further away, add a diffuser layer, or reduce its current until "
            f"saturation needs at least {MIN_SATURATION_US / 1000:.0f} ms.",
        )
    if saturation_us > MAX_SATURATION_US:
        return Check(
            "brightness",
            True,
            f"saturates at {saturation_us / 1000:.0f} ms",
            f"Workable, but dim: the sweep will take a while and dark current will "
            f"contribute at the bright end. Somewhere between "
            f"{MIN_SATURATION_US / 1000:.0f} and {MAX_SATURATION_US / 1000:.0f} ms "
            "is the comfortable band.",
        )
    return Check(
        "brightness",
        True,
        f"saturates at {saturation_us / 1000:.1f} ms, {plateau:.0f} of {dn_max} counts "
        "-- a good working level",
    )


def _check_uniformity(frames: np.ndarray) -> Check:
    region = central_region(np.mean(frames.astype(np.float64), axis=0), 0.5)
    coarse = _coarse(region)
    mean = float(np.mean(coarse))
    if mean <= 0:
        return Check("uniformity", False, "no signal in the measured region", "")
    spread = float(np.ptp(coarse) / mean)
    if spread > UNIFORMITY_LIMIT:
        return Check(
            "uniformity",
            False,
            f"illumination varies by {100 * spread:.1f}% across the measured area",
            f"Above {100 * UNIFORMITY_LIMIT:.0f}% the bright part of the field "
            "saturates first, so full well and dynamic range read low. Move the "
            "LED further back, add diffusion, or centre it better on the sensor. "
            "The run will still work and will flag the bias, but the numbers are "
            "better with this fixed.",
        )
    return Check(
        "uniformity",
        True,
        f"illumination is flat to {100 * spread:.1f}% across the measured area",
    )


def _check_stability(camera: Any, seconds: float) -> Check:
    """Watch the lamp for drift, which linearity cannot distinguish from curvature."""
    samples, deadline = [], time.monotonic() + seconds
    while time.monotonic() < deadline:
        samples.append(float(np.mean(np.asarray(camera.get_frame()))))
    if len(samples) < 8:
        return Check("lamp stability", True, "too few samples to judge drift", "")

    values = np.array(samples)
    times = np.arange(values.size, dtype=np.float64)
    slope = float(np.polyfit(times, values, 1)[0])
    drift_pct = 100.0 * slope * values.size / max(float(np.mean(values)), 1e-9)
    noise_pct = 100.0 * float(np.std(values)) / max(float(np.mean(values)), 1e-9)

    if abs(drift_pct) > 1.0:
        return Check(
            "lamp stability",
            False,
            f"output changed {drift_pct:+.2f}% over {seconds:.0f} s",
            "The lamp is still warming up, or its drive is not stable. Drift "
            "during a sweep is indistinguishable from a curved response, so it "
            "lands straight on linearity and PRNU. Let the LED run for 20-30 "
            "minutes and re-check.",
        )
    return Check(
        "lamp stability",
        True,
        f"output held to {drift_pct:+.2f}% over {seconds:.0f} s "
        f"(frame-to-frame scatter {noise_pct:.2f}%)",
    )


def _coarse(image: np.ndarray, blocks: int = 12) -> np.ndarray:
    """Block-average an image so pixel noise does not read as lamp structure."""
    rows, cols = image.shape
    r, c = max(rows // blocks, 1), max(cols // blocks, 1)
    trimmed = image[: r * blocks, : c * blocks]
    if trimmed.size == 0:
        return image
    return trimmed.reshape(blocks, r, blocks, c).mean(axis=(1, 3))
