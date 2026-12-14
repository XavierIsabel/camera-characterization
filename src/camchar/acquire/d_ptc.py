"""Block D: photon transfer. The core of the run.

One exposure sweep at fixed illumination yields system gain, read noise in
electrons, full well, dynamic range, SNR, the absolute sensitivity threshold,
linearity and PRNU -- and back-fills every electron-denominated metric that
block C had to leave pending.

Two acquisition decisions worth explaining:

**The sweep is run twice, not interleaved.** Every rung needs a matching dark
frame, and on a bench without a shutter that means covering the lamp. Asking an
operator to do that fifty times is how a run gets abandoned, so the lit pass
runs to completion, then the lamp goes off and the same exposures repeat.

**Rungs are packed near saturation.** Full well and dynamic range are located
by the turnover of the variance curve, so their precision is set by how finely
the sweep samples *that region* -- not by frames per rung, and not by the
precision of K. On an evenly spaced 40-rung sweep this alone was worth about 2%
of the full-well figure.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from camchar.acquire.blocks import Applicability, Block, BlockAborted
from camchar.acquire.lamp import Lamp, NullLamp
from camchar.core.run import CharacterizationRun
from camchar.core.uncertainty import Estimate
from camchar.metrics import digital, dsnu_prnu
from camchar.metrics.common import central_region, field_uniformity
from camchar.metrics.dark import dark_current_from_slope
from camchar.metrics.gain import (
    PTCDataset,
    PTCPoint,
    analyze,
    build_curve,
    read_noise_from_darks,
    snr_curve,
)

#: Illumination non-uniformity above which the sweep is refused outright. The
#: 3% figure in :mod:`camchar.metrics.gain` biases full well low and is reported
#: as such; past this one the gain fit itself stops meaning anything, because
#: different parts of the field are on different parts of the response curve.
UNIFORMITY_ABORT = 0.10

#: Frames discarded after each exposure change: the first may predate it.
SETTLE_FRAMES = 2
#: A pixel at or above this fraction of the ADC full scale counts as clipped.
CLIPPED_FRACTION_OF_FULL_SCALE = 0.99
#: Clipped share of the field at the shortest exposure past which the source is too bright.
MAX_CLIPPED_AT_SHORTEST_EXPOSURE = 0.02
#: Clipped share of the field that marks saturation while searching for it.
CLIPPED_SHARE_AT_SATURATION = 0.01
#: Doubling the exposure must raise the mean by this factor, or the sensor has stopped.
MIN_RISE_PER_DOUBLING = 1.02
#: A mean within this fraction of the saturated level is on the plateau.
PLATEAU_FRACTION = 0.98
#: Exposure the saturation search and the uniformity check start from, in us.
START_EXPOSURE_US = 100
#: Search limits: 2^40 covers any exposure range; 10 halvings reach 0.1% of the bracket.
MAX_DOUBLINGS = 40
MAX_BISECTIONS = 10


class PhotonTransferBlock(Block):
    name = "d_ptc"
    title = "Photon transfer: gain, full well, dynamic range, linearity, PRNU"
    tier = 1

    def __init__(self, lamp: Lamp | None = None) -> None:
        self.lamp = lamp or NullLamp()

    def applicable(self, capabilities) -> Applicability:
        if not self.lamp.can_switch:
            return Applicability.no(
                "no controllable light source. The photon-transfer sweep needs "
                "matched lit and dark frames at every exposure, so the lamp must "
                "be switchable. Without it, gain, full well, dynamic range, "
                "linearity and PRNU cannot be measured, and read noise stays in "
                "DN rather than electrons"
            )
        return Applicability.yes()

    # ---- acquisition ---------------------------------------------------

    def acquire(self, camera: Any, run: CharacterizationRun) -> None:
        self.lamp.on()
        self._require_uniform_field(camera, run)
        saturation_us = self._find_saturation_exposure(camera, run)
        exposures = self._sweep_exposures(camera, saturation_us, run.config)
        run.add_figure("ptc_requested_exposures_us", exposures.tolist())

        actual: list[int] = []
        lit_means: list[float] = []
        for index, target in enumerate(exposures):
            accepted = self.set_exposure(camera, int(target))
            stack = self.grab(camera, run.config.frames_per_level, settle_frames=SETTLE_FRAMES)
            run.save_frames(self.name, f"lit_{index:03d}", stack, exposure_us=accepted)
            actual.append(accepted)
            lit_means.append(float(np.mean(stack)))

        # Revisit the first rung: the difference measures how far the lamp
        # drifted during the sweep, turning an unstated assumption into a
        # quantified Type B uncertainty.
        self.set_exposure(camera, actual[0])
        run.save_frames(
            self.name,
            "lit_revisit",
            self.grab(camera, run.config.frames_per_level, settle_frames=SETTLE_FRAMES),
            exposure_us=actual[0],
        )

        # Deep stack at roughly half saturation for PRNU. Two frames per rung is
        # enough for a temporal variance but nowhere near enough for a spatial
        # one, where the temporal residue would otherwise dominate.
        #
        # The rung is chosen by *measured* signal, not by exposure. Picking it
        # from the exposure estimate means an overestimated saturation point
        # puts the flat stack in the clipped region, where every pixel reads the
        # same value and PRNU measures as exactly zero -- a plausible-looking
        # number with no relationship to the sensor.
        half_index = self._half_saturation_rung(lit_means)
        self.set_exposure(camera, actual[half_index])
        run.save_frames(
            self.name,
            "flat_half",
            self.grab(camera, run.config.flat_frames, settle_frames=SETTLE_FRAMES),
            exposure_us=actual[half_index],
        )

        self.lamp.off()
        for index, exposure in enumerate(actual):
            self.set_exposure(camera, exposure)
            run.save_frames(
                self.name,
                f"dark_{index:03d}",
                self.grab(camera, run.config.frames_per_level, settle_frames=SETTLE_FRAMES),
                exposure_us=exposure,
            )
        self.set_exposure(camera, actual[0])
        run.save_frames(
            self.name,
            "dark_revisit",
            self.grab(camera, run.config.frames_per_level, settle_frames=SETTLE_FRAMES),
            exposure_us=actual[0],
        )
        self.set_exposure(camera, actual[half_index])
        run.save_frames(
            self.name,
            "flat_half_dark",
            self.grab(camera, run.config.flat_frames, settle_frames=SETTLE_FRAMES),
            exposure_us=actual[half_index],
        )

        run.add_figure("ptc_exposures_us", actual)
        run.add_figure("ptc_half_index", half_index)
        run.add_figure("ptc_saturation_exposure_us", saturation_us)
        self.lamp.on()

    def _require_uniform_field(self, camera: Any, run: CharacterizationRun) -> None:
        """Refuse to sweep a field that is too uneven to mean anything.

        The photon-transfer method assumes every pixel is on the same part of
        its response curve. When the illumination varies by a large factor,
        part of the field is clipping while part is still in the read-noise
        floor, and the fitted slope is an average over incompatible regimes --
        a number that looks entirely reasonable and is not the system gain.

        Milder non-uniformity is handled by cropping and reported as a
        one-sided bias on full well. This is the case beyond rescue.
        """
        low, _ = camera.get_exposure_limits()
        dn_max = (1 << run.capabilities.bit_depth) - 1
        self.set_exposure(camera, max(low, START_EXPOSURE_US))
        frames = self.grab(camera, 4, settle_frames=SETTLE_FRAMES)
        mean_frame = np.mean(frames.astype(np.float64), axis=0)

        clipped = float((mean_frame >= CLIPPED_FRACTION_OF_FULL_SCALE * dn_max).mean())
        if clipped > MAX_CLIPPED_AT_SHORTEST_EXPOSURE:
            raise BlockAborted(
                "the field is already clipping at the shortest usable exposure. "
                "The source is far too bright to sweep; dim it or move it back"
            )

        # Subtract the pedestal before taking a ratio. The black level is a
        # constant carrying no lamp structure, so leaving it in inflates the
        # denominator and leaves the numerator alone: the same physical field
        # then reads flatter the fainter the frame. On the bench this gate
        # reported 2.07% where the brightest rung reported 6.66% -- an apparent
        # threefold drift over six minutes that was entirely the pedestal
        # washing out. Dark-subtracted, that field was flat to 0.4 percentage
        # points across the whole sweep.
        #
        # The pedestal is taken from the dark block, which has already run,
        # rather than by covering the source again here. A fresh dark would be
        # marginally better and would cost two more physical interventions per
        # run; DSNU is a fraction of a DN against a signal of hundreds, so a
        # scalar pedestal is entirely adequate for a *uniformity* ratio.
        pedestal = self._measured_pedestal(camera, run)
        spread = field_uniformity(
            mean_frame[None, :, :],
            np.full((1,) + mean_frame.shape, pedestal),
        )
        if not np.isfinite(spread):
            raise BlockAborted("no light reaching the sensor")

        run.add_figure("field_uniformity_at_sweep_start_pct", 100.0 * spread)
        if spread > UNIFORMITY_ABORT:
            raise BlockAborted(
                f"illumination varies by {100 * spread:.0f}% across the measured "
                f"region (limit {100 * UNIFORMITY_ABORT:.0f}%). Parts of the field "
                "would saturate while others are still in the noise floor, so the "
                "fitted gain would be an average over incompatible regimes -- a "
                "plausible-looking number that is not the system gain. Widen or "
                "re-centre the illumination so it overfills the sensor, then re-run"
            )

    @staticmethod
    def _measured_pedestal(camera: Any, run: CharacterizationRun) -> float:
        """The dark level to subtract before judging uniformity.

        Preference order, best first: the dark block's own measurement, the
        camera's reported black level, then zero. Zero is a last resort and
        biases uniformity *low* -- the same direction as the bug this exists
        to fix -- so it is worth knowing it is being used.
        """
        measured = run.metrics.get("dark_offset_dn")
        if measured is not None and math.isfinite(float(measured.value)):
            return float(measured.value)
        try:
            return float(camera.get_black_level())
        except Exception:
            return 0.0

    def _find_saturation_exposure(self, camera: Any, run: CharacterizationRun) -> int:
        """Shortest exposure at which the sensor stops responding.

        Two stages, because getting this wrong wrecks the whole block: an
        overestimate spends most of the sweep's rungs above saturation, leaves
        too few below it to fit a slope, and puts the flat-field stack in the
        clipped region where PRNU measures as exactly zero.

        1. Double until the mean stops rising, which brackets the knee between
           the last two exposures tried.
        2. Bisect inside that bracket for the *smallest* exposure that reaches
           the plateau.

        The plateau is detected against the sensor's own saturated level rather
        than against the ADC's full scale, because a well that fills before the
        converter does -- 14 ke- at 0.27 DN/e- tops out at 3826 of 4095 codes --
        never reaches a fixed fraction of full scale, and a test written that
        way silently never fires.

        The *mean* is used rather than the peak pixel: a handful of hot pixels
        would otherwise declare saturation almost immediately.
        """
        low, high = camera.get_exposure_limits()

        dn_max = (1 << run.capabilities.bit_depth) - 1

        def region_at(exposure_us: int) -> np.ndarray:
            self.set_exposure(camera, int(exposure_us))
            frames = self.grab(camera, 1, settle_frames=SETTLE_FRAMES)
            return central_region(np.mean(frames.astype(np.float64), axis=0))

        def mean_at(exposure_us: int) -> float:
            return float(region_at(exposure_us).mean())

        unsaturated = max(low, START_EXPOSURE_US)
        exposure = unsaturated
        previous = mean_at(exposure)

        saturated: int | None = None
        for _ in range(MAX_DOUBLINGS):
            if exposure >= high:
                break
            unsaturated = exposure
            exposure = min(int(exposure * 2), high)
            region = region_at(exposure)
            mean = float(region.mean())
            clipped = float((region >= CLIPPED_FRACTION_OF_FULL_SCALE * dn_max).mean())
            # Two independent stopping conditions. The mean plateau is the
            # textbook one, but it fails badly when the field is not flat: the
            # bright part clips while the dim part keeps integrating, so the mean
            # creeps for hundreds of milliseconds after the sensor stopped being
            # useful. Counting clipped pixels catches that immediately.
            if clipped > CLIPPED_SHARE_AT_SATURATION or mean < MIN_RISE_PER_DOUBLING * previous:
                saturated = exposure
                break
            previous = mean

        if saturated is None:
            raise BlockAborted(
                "the sensor never stopped responding, even at maximum exposure. "
                "The source is too dim for a photon-transfer sweep; increase the "
                "lamp output or open the aperture"
            )

        plateau = mean_at(saturated)
        for _ in range(MAX_BISECTIONS):
            # Stop once the bracket is within 1% of the exposure.
            if saturated - unsaturated <= max(1, saturated // 100):
                break
            middle = (unsaturated + saturated) // 2
            if mean_at(middle) < PLATEAU_FRACTION * plateau:
                unsaturated = middle
            else:
                saturated = middle

        run.log(
            "located saturation",
            exposure_us=saturated,
            plateau_dn=round(plateau, 1),
            note="smallest exposure reaching the saturated level",
        )
        return int(saturated)

    @staticmethod
    def _half_saturation_rung(lit_means: list[float]) -> int:
        """Index of the rung sitting closest to half the saturated level.

        Chosen among rungs that are actually still responding: the saturated
        plateau is excluded first, then the remaining rungs are searched for the
        one nearest 50% of the plateau.
        """
        means = np.array(lit_means, dtype=np.float64)
        if means.size == 0:
            return 0
        plateau = float(np.max(means))
        below = np.nonzero(means < PLATEAU_FRACTION * plateau)[0]
        if below.size == 0:
            return 0
        target = 0.5 * plateau
        return int(below[np.argmin(np.abs(means[below] - target))])

    @staticmethod
    def _sweep_exposures(camera: Any, saturation_us: int, config) -> np.ndarray:
        """Rungs from near-zero to just past saturation, packed near the top.

        Two thirds of the rungs sample the range linearly; the remaining third
        is concentrated in the last 25% before saturation, where the variance
        turnover that fixes full well actually happens.
        """
        low = max(camera.get_exposure_limits()[0], 1)
        n_main = int(config.ptc_levels * 2 / 3)
        n_top = max(config.ptc_levels - n_main, 4)

        main = np.linspace(low, saturation_us * 0.85, n_main)
        # Overshoot to 1.15x so the variance peak is bracketed, not clipped at
        # the end of the sweep where a parabola cannot be fitted through it.
        top = np.linspace(saturation_us * 0.85, saturation_us * 1.15, n_top + 1)[1:]
        return np.unique(np.round(np.concatenate([main, top])).astype(int))

    # ---- analysis ------------------------------------------------------

    def analyze(self, run: CharacterizationRun) -> None:
        exposures = run.figures["ptc_exposures_us"]
        points = []
        for index, exposure in enumerate(exposures):
            try:
                lit = run.load_frames(self.name, f"lit_{index:03d}")
                dark = run.load_frames(self.name, f"dark_{index:03d}")
            except FileNotFoundError:
                continue
            points.append(PTCPoint(exposure_us=float(exposure), lit=lit, dark=dark))

        if len(points) < 5:
            raise BlockAborted(f"only {len(points)} usable sweep rungs were stored")

        revisit = None
        try:
            revisit = PTCPoint(
                exposure_us=float(exposures[0]),
                lit=run.load_frames(self.name, "lit_revisit"),
                dark=run.load_frames(self.name, "dark_revisit"),
            )
        except FileNotFoundError:
            pass

        dataset = PTCDataset(
            points=tuple(points),
            bit_depth=run.capabilities.bit_depth,
            revisit=revisit,
            wavelength_nm=run.bench.wavelength_nm,
            source_fwhm_nm=run.bench.source_fwhm_nm,
        )

        read_noise_dn = run.metrics.get("read_noise_dn")
        if read_noise_dn is None or not read_noise_dn.is_measured:
            read_noise_dn, _ = read_noise_from_darks(points[0].dark)

        results = analyze(
            dataset,
            read_noise_dn,
            n_resamples=run.config.bootstrap_resamples,
            seed=run.config.seed,
        )
        run.add_metrics(results)

        gain = results["system_gain_dn_per_e"]
        self._backfill_electron_metrics(run, gain)
        self._analyze_prnu(run, gain)

        # The missing-codes check moved here from block B: this sweep walks the
        # converter across its whole range with matched darks, which is a better
        # ramp than block B could acquire, and it costs no extra lamp handling.
        lit_stack = np.concatenate([p.lit for p in points[:: max(len(points) // 8, 1)]])
        gate = digital.missing_codes(lit_stack, run.capabilities.bit_depth)
        run.add_gate(gate)
        if gate.metrics:
            run.add_metrics({f"missing_ADC_codes_{k}": v for k, v in gate.metrics.items()})

        curve = build_curve(dataset)
        run.add_figure(
            "ptc_curve",
            {
                "exposure_us": curve.exposure_us.tolist(),
                "signal_dn": curve.signal_dn.tolist(),
                "photo_variance_dn2": curve.photo_variance_dn2.tolist(),
                "total_variance_dn2": curve.total_variance_dn2.tolist(),
                "saturation_signal_dn": curve.saturation_signal_dn,
                "fit_mask": curve.fit_mask().tolist(),
            },
        )
        run.add_figure(
            "snr_curve",
            {
                k: np.asarray(v).tolist()
                for k, v in snr_curve(dataset, gain.value, read_noise_dn.value).items()
            },
        )

    def _backfill_electron_metrics(self, run: CharacterizationRun, gain: Estimate) -> None:
        """Convert block C's DN-denominated results into electrons.

        Block C runs before any lamp is needed, so it cannot know K. Rather
        than duplicate its acquisition, its stored frames are re-read here.
        """
        try:
            darks = run.load_frames("c_dark", "dark_min")
        except FileNotFoundError:
            return

        _, read_noise_e = read_noise_from_darks(darks, gain)
        run.add_metrics({"read_noise_e": read_noise_e})

        dsnu_result = dsnu_prnu.dsnu(darks, gain, run.capabilities.pixel_classes)
        run.add_metrics(
            {
                "dsnu_e": dsnu_result.combined,
                "dsnu_cross_class_pct": dsnu_result.cross_class_spread,
            }
        )
        run.add_figure("dsnu_per_class", {k: v.to_dict() for k, v in dsnu_result.per_class.items()})

        slope = run.metrics.get("dark_signal_slope_dn_per_s")
        if slope is not None and slope.is_measured and gain.is_measured:
            dark_current = dark_current_from_slope(
                slope.value,
                float(slope.meta.get("slope_u", 0.0)),
                gain,
                slope.meta.get("temperature_c"),
            )
            run.add_metrics({"dark_current_e_per_s": dark_current})

    def _analyze_prnu(self, run: CharacterizationRun, gain: Estimate) -> None:
        try:
            lit = run.load_frames(self.name, "flat_half")
            dark = run.load_frames(self.name, "flat_half_dark")
        except FileNotFoundError:
            run.add_metrics(
                {"prnu_pct": Estimate.not_measured("%", "no flat-field stack was stored")}
            )
            return

        classes = run.capabilities.pixel_classes
        result, surface = dsnu_prnu.prnu(lit, dark, classes, remove_lamp=True)
        uncorrected, _ = dsnu_prnu.prnu(lit, dark, classes, remove_lamp=False)

        metrics = {
            "prnu_pct": result.combined,
            "prnu_uncorrected_pct": uncorrected.combined,
            "prnu_cross_class_pct": result.cross_class_spread,
        }

        if result.combined.is_measured:
            ceiling = dsnu_prnu.fpn_ceiling_snr(result.combined.value / 100.0)
            metrics["fpn_snr_ceiling"] = Estimate.exact(
                ceiling,
                "x",
                note=(
                    "the highest SNR a flat scene can reach once PRNU dominates. "
                    "Independent of brightness, exposure and frame averaging; "
                    "only flat-fielding raises it"
                ),
            )

        if not classes.is_trivial:
            naive = dsnu_prnu.prnu_naive_across_classes(lit, dark)
            metrics["prnu_naive_across_classes_pct"] = Estimate.exact(
                naive * 100.0,
                "%",
                note=(
                    "PRNU computed ignoring pixel classes -- shown only to make "
                    "the mosaic's contribution visible. Not a property of the "
                    "sensor's pixel-to-pixel response"
                ),
            )

        run.add_metrics(metrics)
        run.add_figure("prnu_per_class", {k: v.to_dict() for k, v in result.per_class.items()})
        run.add_figure(
            "illumination_surface",
            {
                "surface": _downsample(surface).tolist(),
                "peak_to_peak_pct": float(
                    100.0 * (np.max(surface) - np.min(surface)) / max(np.mean(surface), 1e-9)
                ),
            },
        )


def _downsample(image: np.ndarray, target: int = 96) -> np.ndarray:
    """Shrink a map for embedding in the report without carrying megapixels."""
    rows, cols = image.shape
    row_step = max(rows // target, 1)
    col_step = max(cols // target, 1)
    return image[::row_step, ::col_step]
