"""Measure how much light leaks in with the source blocked.

The dark blocks ramp to 2 s exposures, so a leak invisible at 200 us can
still dominate them. `camchar check`'s darkness test grabs frames at
whatever exposure the camera happens to be at, so it cannot see this.
This walks the exposure out to 2 s and fits the slope, which is exactly
what the dark-current estimator does -- a leak and real dark current are
mathematically identical, so the only defence is making the leak small.

Run with the source blocked and the room as dark as it will get:

    uv run python scripts/leak_test.py
"""

from __future__ import annotations

import numpy as np

EXPOSURES_US = [1_000, 10_000, 100_000, 500_000, 1_000_000, 2_000_000]
FRAMES = 3


def main() -> int:
    from qsensors.drivers.basler_ace import BaslerAceCamera

    from camchar.acquire.lamp import NullLamp
    from camchar.pipeline import ensure_black_level_headroom

    cam = BaslerAceCamera()
    original = {
        "exposure_us": cam.get_exposure_us(),
        "pixel_format": cam.get_pixel_format(),
    }
    level = None
    try:
        if "Mono12" in cam.get_available_pixel_formats():
            cam.set_pixel_format("Mono12")

        # Raise the pedestal before measuring anything. This camera ships with
        # the black level at 0.0, where the below-average half of the read
        # noise has nowhere to go and piles up at zero. Two things then go
        # wrong with this very test: the clipped mean is biased upward, and a
        # leak smaller than the clipping floor is invisible entirely -- the
        # frame reads 0.03 DN whether the room is dark or not.
        #
        # The source is already blocked (that is the point of the test), so a
        # NullLamp is honest here: nothing needs switching.
        level = ensure_black_level_headroom(cam, NullLamp())
        if level:
            print(f"black level {level['previous']} -> {level['selected']} "
                  f"({level['headroom_sigmas']} sigma of headroom)")
        else:
            print(f"black level {cam.get_black_level()} (unchanged)")

        gain_dn_per_e = 0.11603  # from the 2026-08-03 run
        e_per_dn = 1.0 / gain_dn_per_e

        print(f"{'exposure':>12s} {'mean DN':>10s} {'above 1ms':>10s}")
        print("-" * 36)
        means: list[float] = []
        secs: list[float] = []
        for us in EXPOSURES_US:
            cam.set_exposure_us(us)
            accepted = cam.get_exposure_us()
            cam.get_frame()  # discard: first frame after a change is stale
            stack = np.stack([np.asarray(cam.get_frame()) for _ in range(FRAMES)])
            mean = float(stack.mean())
            means.append(mean)
            secs.append(accepted / 1e6)
            print(f"{accepted / 1000:9.1f} ms {mean:10.3f} {mean - means[0]:10.3f}")

        slope, intercept = np.polyfit(secs, means, 1)
        apparent_e_per_s = slope * e_per_dn

        print()
        print(f"pedestal (intercept)   {intercept:8.2f} DN")
        print(f"slope                  {slope:8.4f} DN/s")
        print(f"apparent dark current  {apparent_e_per_s:8.1f} e-/s")
        print()
        if slope < 0.12:
            print("PASS  leak is below ~1 e-/s; darks are trustworthy")
        elif slope < 0.6:
            print("MARGINAL  leak is comparable to real dark current at this")
            print("          temperature. Dark current will read high.")
        else:
            print("FAIL  the dark frames are contaminated. Dark current, and")
            print("      anything derived from long-exposure darks, will be wrong.")
            print(f"      Need roughly {slope / 0.12:.0f}x less light.")
        return 0
    finally:
        # Leave the camera as it was found, stream first (see cli.restore_camera).
        for restore in (
            lambda: cam.stop_streaming(),
            lambda: cam.set_black_level(level["previous"]) if level else None,
            lambda: cam.set_exposure_us(original["exposure_us"]),
            lambda: cam.set_pixel_format(original["pixel_format"]),
        ):
            try:
                restore()
            except Exception:
                continue
        cam.close()


if __name__ == "__main__":
    raise SystemExit(main())
