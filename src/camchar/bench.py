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
from camchar.metrics.common import field_uniformity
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
    checks.append(check_darkness_over_exposure(camera))

    lamp.on()
    saturation_us, plateau = _find_saturation(camera, dn_max, low, high)
    checks.append(
        _check_saturation(saturation_us, plateau, dark_level, dn_max, low, high)
    )

    if saturation_us is None or plateau <= dark_level * 1.05 + 2.0:
        return checks

    # A quarter of the saturation exposure, not a half: with a soft knee the
    # response is already clipping at half, and a clipped field reads as
    # perfectly uniform because every pixel is pinned to the same ceiling.
    camera.set_exposure_us(max(int(saturation_us * 0.25), low))
    _grab(camera, 2)
    lit = _grab(camera, 4)
    checks.append(_check_uniformity(lit, dn_max, dark_level))
    checks.append(_check_stability(camera, stability_seconds))
    return checks


def _grab(camera: Any, n: int) -> np.ndarray:
    camera.get_frame()
    return np.stack([np.asarray(camera.get_frame()) for _ in range(n)])


def _find_saturation(
    camera: Any, dn_max: int, low: int, high: int
) -> tuple[int | None, float]:
    """Smallest exposure at which pixels start hitting the ceiling.

    Judged on the *central region*, because that is where the photon-transfer
    statistics are computed, and by counting saturated pixels rather than
    watching the frame mean plateau.

    Both details matter under non-uniform illumination. If part of the field is
    ten times brighter than the rest, the bright part clips early while the dim
    part keeps integrating, so the frame mean creeps upward for hundreds of
    milliseconds after the sensor has stopped being useful. Watching the mean
    then reports a saturation exposure a thousand times too long, and every rung
    of the resulting sweep sits in the clipped region.

    Two stopping conditions, because either can come first. Pixels piling up at
    the ADC ceiling is one. The other is the response plateauing, which is what
    happens when the charge well fills *below* the converter's full scale --
    common, and on this reference sensor the well tops out at 3826 of 4095
    codes, so a clipped-pixel test alone would never fire.
    """
    exposure = max(low, 50)
    previous = -1.0
    for _ in range(30):
        camera.set_exposure_us(int(exposure))
        region = central_region(np.mean(_grab(camera, 1), axis=0), 0.5)
        saturated = float((region >= 0.99 * dn_max).mean())
        mean = float(region.mean())
        if saturated > 0.01 or (previous > 0 and mean < 1.02 * previous):
            return int(exposure), mean
        previous = mean
        if exposure >= high:
            return None, previous
        exposure = min(int(exposure * 2), high)
    return None, previous


#: Slope above which no plausible uncooled sensor's dark current could
#: account for the signal, so it must be stray light regardless of shape. This
#: is deliberately generous: at pre-flight time K is not yet known, so the
#: check cannot convert DN/s into electrons and must not pretend to.
LEAK_CEILING_DN_PER_S = 5.0

#: Accumulated signal, in DN at the longest exposure tested, below which
#: there is simply nothing to judge. Both tests below are *ratios*, and a
#: ratio against a near-zero denominator explodes: a genuinely dark bench
#: measured 0.003 DN/s and was reported as varying by 539% and having a
#: 41-millionfold edge gradient, both of which are noise divided by nothing.
#: Kept low: averaging millions of pixels pins the mean to a thousandth of a
#: DN, so the slope is well determined long before the accumulated signal is
#: visible in a single frame. The reference bench accumulates 0.67 DN.
LEAK_NEGLIGIBLE_DN = 0.1

#: Fractional variation between repeats above which the signal is ambient
#: rather than thermal. This is the discriminator that actually works. Dark
#: current at a fixed temperature is reproducible to well under a percent; on
#: the reference bench it repeated to 0.6% across three trials, while the
#: ambient it was competing with swung by 4x in two minutes and 240x between
#: two consecutive commands.
LEAK_INSTABILITY_LIMIT = 0.10

#: Exposures the leak test walks, in microseconds. The top of the range must
#: reach the longest exposure the dark blocks actually use, or the test cannot
#: see what they will see.
LEAK_TEST_EXPOSURES_US = (1_000, 100_000, 500_000, 1_000_000, 2_000_000)


def check_darkness_over_exposure(camera: Any, repeats: int = 3) -> Check:
    """Is the bench dark *at the exposures the dark blocks actually use*?

    :func:`_check_darkness` looks for stray-light structure in a single frame
    at whatever exposure the camera happens to be at. That misses the failure
    that matters, because a leak is a *flux*: it accumulates with exposure
    time, so it is invisible when short and dominant when long. A leak of
    47 DN/s is 0.01 DN at 200 us -- far below the read noise -- and 95 DN over
    the 2 s dark ramp, where dark current is fitted.

    **A single slope cannot answer the question**, and an earlier version of
    this check pretended otherwise. A leak and dark current are both a
    constant rate accumulating with exposure; they are mathematically
    identical, so no threshold on the slope alone can separate them. Setting
    that threshold low enough to catch a leak makes it fail on real dark
    current -- this check called a correctly sealed bench MARGINAL because the
    sensor was at 40 C and genuinely producing 2.9 e-/s.

    Two things do separate them:

    **Repeatability.** Dark current at a fixed temperature is reproducible to
    a fraction of a percent. Ambient light is not, because rooms are not
    stable: on the reference bench the same measurement moved 4x in two
    minutes and 240x between consecutive commands, while the sealed version
    repeated to 0.6%.

    **Shape.** A leak enters through an opening, so it falls off with distance
    from it -- a monotonic gradient toward one edge. This is reported rather
    than judged, because real dark current is not flat either: readout
    electronics along one edge self-heat, and dark current doubles every 6-8 C,
    so a genuine 3x edge gradient is unremarkable. The direction is what makes
    it useful -- it says where to look.
    """
    original = camera.get_exposure_us()
    low, high = camera.get_exposure_limits()
    exposures = [e for e in LEAK_TEST_EXPOSURES_US if e <= high] or [max(low, 1_000)]

    try:
        slopes: list[float] = []
        accumulated: np.ndarray | None = None
        for _ in range(max(int(repeats), 1)):
            secs, levels, frames = [], [], {}
            for target in exposures:
                camera.set_exposure_us(max(int(target), low))
                accepted = float(camera.get_exposure_us())
                camera.get_frame()  # discard: first frame after a change is stale
                stack = np.stack(
                    [np.asarray(camera.get_frame(), dtype=np.float64) for _ in range(2)]
                )
                secs.append(accepted / 1e6)
                levels.append(float(stack.mean()))
                frames[target] = stack.mean(axis=0)
            if len(secs) >= 2:
                slopes.append(float(np.polyfit(secs, levels, 1)[0]))
            if len(exposures) >= 2:
                accumulated = frames[exposures[-1]] - frames[exposures[0]]
    finally:
        camera.set_exposure_us(int(original))

    if not slopes:
        return Check(
            "darkness over exposure",
            True,
            "camera's exposure range is too narrow to run the leak test",
        )

    slope = float(np.mean(slopes))
    longest_s = max(exposures) / 1e6
    accumulated_dn = slope * longest_s

    if accumulated_dn < LEAK_NEGLIGIBLE_DN:
        return Check(
            "darkness over exposure",
            True,
            f"only {accumulated_dn:.2f} DN accumulates over {longest_s:.1f} s "
            f"({slope:.4f} DN/s); nothing measurable is reaching the sensor",
        )

    spread = (max(slopes) - min(slopes)) / max(abs(slope), 1e-9) if len(slopes) > 1 else 0.0
    shape = _accumulation_shape(accumulated)

    if slope > LEAK_CEILING_DN_PER_S:
        return Check(
            "darkness over exposure",
            False,
            f"the level rises {slope:.2f} DN/s with exposure{shape}",
            "Far too much for any uncooled sensor's dark current, so this is a "
            "light leak. It accumulates with exposure exactly as dark current "
            "does and cannot be separated afterwards. Cap the aperture -- that "
            "seals at the last surface before the sensor, rather than trying to "
            "make the whole enclosure light-tight.",
        )

    if len(slopes) > 1 and spread > LEAK_INSTABILITY_LIMIT:
        return Check(
            "darkness over exposure",
            False,
            f"the level rises {slope:.3f} DN/s, but varied by {100 * spread:.0f}% "
            f"between repeats{shape}",
            "Dark current at a fixed temperature repeats to well under a "
            "percent; something this variable is ambient light. Cap the "
            "aperture, turn the room lights off, and keep the room settled "
            "while measuring.",
        )

    return Check(
        "darkness over exposure",
        True,
        f"level rises {slope:.3f} DN/s, repeatable to {100 * spread:.1f}%"
        f"{shape}. Stable enough to be the sensor's own dark current",
    )


def _accumulation_shape(accumulated: np.ndarray | None) -> str:
    """Describe where the accumulated signal is strongest, if anywhere.

    Reported, not judged. Hot pixels are masked first or a few hundred point
    defects dominate the extremes and every bench looks structured.
    """
    if accumulated is None or accumulated.size == 0:
        return ""
    if float(np.mean(accumulated)) < LEAK_NEGLIGIBLE_DN:
        return ""
    median = float(np.median(accumulated))
    clean = np.where(accumulated > median + 20.0, median, accumulated)
    rows, cols = clean.mean(axis=1), clean.mean(axis=0)

    def ends(profile: np.ndarray) -> tuple[float, float]:
        edge = max(len(profile) // 8, 1)
        return float(profile[:edge].mean()), float(profile[-edge:].mean())

    left, right = ends(cols)
    top, bottom = ends(rows)
    floor = max(min(left, right, top, bottom), 1e-9)
    horizontal, vertical = max(left, right) / floor, max(top, bottom) / floor

    if max(horizontal, vertical) < 1.5:
        return ", and flat across the frame"
    if horizontal >= vertical:
        where = "the right" if right > left else "the left"
        return f", concentrated toward {where} edge ({horizontal:.1f}x)"
    where = "the bottom" if bottom > top else "the top"
    return f", concentrated toward {where} edge ({vertical:.1f}x)"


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


def _check_uniformity(
    frames: np.ndarray, dn_max: int, dark_level: float = 0.0
) -> Check:
    mean_frame = np.mean(frames.astype(np.float64), axis=0)
    if float((mean_frame >= 0.99 * dn_max).mean()) > 0.02:
        return Check(
            "uniformity",
            False,
            "the field is already clipping at the measurement level, so its "
            "uniformity cannot be judged",
            "Reduce the source or shorten the exposure and re-check. A clipped "
            "field reads as perfectly flat because every pixel is pinned to the "
            "same ceiling.",
        )
    # Same estimator as the run's gate and the aim view. A pre-flight that
    # judges uniformity differently from the measurement it is a pre-flight
    # for can pass a bench the run then flags, or the reverse.
    #
    # `dark_level` is the pedestal measured moments earlier with the source
    # covered. Subtracting it is not optional: peak-to-peak over a mean that
    # still contains the pedestal reads flatter the fainter the frame.
    spread = field_uniformity(
        mean_frame[None, :, :],
        np.full((1,) + mean_frame.shape, float(dark_level)),
    )
    if not np.isfinite(spread):
        return Check("uniformity", False, "no signal in the measured region", "")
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
