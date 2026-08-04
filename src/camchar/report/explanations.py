"""Plain-language explanations for every metric in the report.

Each entry answers four questions, in this order:

``what``  -- what the quantity is, in words, with no jargon and no formula.
``how``   -- how it was measured, so the number can be judged.
``error`` -- where its uncertainty comes from and what would shrink it.
``read``  -- how to use it: what a bigger or smaller value would mean for an image.

These are written for someone who has never characterized a camera. Where a term
of art is unavoidable it is defined at first use. Nothing here recommends an
action -- the report shows the decomposition and the reader draws the conclusion.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Explanation:
    title: str
    what: str
    how: str
    error: str
    read: str
    #: Section the metric belongs to in the report.
    group: str = "other"


E = Explanation

EXPLANATIONS: dict[str, Explanation] = {
    # ---- photon transfer ------------------------------------------------
    "system_gain_dn_per_e": E(
        title="System gain (K)",
        group="core",
        what=(
            "The exchange rate between the numbers the camera reports and the "
            "electrons actually collected in a pixel. A gain of 0.27 DN/e- means "
            "each electron moves the output by about a quarter of a count. It is "
            "not a quality metric -- it is the conversion factor that makes every "
            "other measurement expressible in physical units instead of arbitrary "
            "camera counts."
        ),
        how=(
            "From the shot noise of the light itself, with no calibrated source "
            "needed. Photons arrive at random, so the number landing in a pixel "
            "follows Poisson statistics, whose variance equals its mean. Plot the "
            "measured variance against the measured mean across an exposure sweep "
            "and the slope is exactly K. The light's own randomness is the ruler."
        ),
        error=(
            "Mostly the scatter of the sweep points about the fitted line, found "
            "by re-fitting on resampled rungs. More rungs below 70% of saturation "
            "tighten it; more frames per rung barely help."
        ),
        read=(
            "Everything quoted in electrons is divided by this number, so its "
            "uncertainty propagates into read noise, full well, DSNU and dark "
            "current. It cancels in dynamic range, which is why that figure is "
            "more certain than either of its parts."
        ),
    ),
    "read_noise_e": E(
        title="Read noise",
        group="core",
        what=(
            "The electronic hiss the camera adds to every frame, whether or not "
            "any light arrived. Expressed as the number of electrons it is "
            "equivalent to. It is the reason a photograph of perfect darkness is "
            "not perfectly uniform, and it sets the faintest signal you can "
            "distinguish in a single exposure."
        ),
        how=(
            "From a stack of frames taken with the lens capped. The temporal "
            "standard deviation is measured per pixel and averaged, so that "
            "fixed pattern -- which does not change frame to frame -- cannot "
            "contaminate it. The known 1/12 count of variance added by rounding "
            "to integers is subtracted."
        ),
        error=(
            "Dominated by the system gain, not by the dark frames: with enough "
            "frames the noise in counts is known to a fraction of a percent, and "
            "converting to electrons imports K's uncertainty. Taking more dark "
            "frames will not improve it; measuring K better will."
        ),
        read=(
            "Halving it lets you see fainter things in a single frame, but only "
            "below the read/shot crossover -- above that the light's own shot "
            "noise is already larger and read noise is irrelevant. Compare it "
            "against where you actually work before treating it as a limitation."
        ),
    ),
    "read_noise_dn": E(
        title="Read noise (in counts)",
        group="dark",
        what=(
            "The same electronic hiss, expressed in the camera's own output units "
            "before conversion to electrons."
        ),
        how="Temporal standard deviation over a capped-lens stack, quantization removed.",
        error="Counting statistics over frames and pixels, plus the quantization model.",
        read=(
            "Should comfortably exceed 1 count. Below about half a count the "
            "converter cannot resolve the noise it is measuring, the distribution "
            "is being rounded flat, and the measured value becomes a lower bound "
            "rather than a measurement."
        ),
    ),
    "full_well_e": E(
        title="Full well capacity",
        group="core",
        what=(
            "The most electrons a single pixel can hold before it stops "
            "responding. Beyond it, extra light produces no extra signal -- the "
            "pixel is simply full, and any detail in that part of the scene is "
            "gone and cannot be recovered."
        ),
        how=(
            "The exposure sweep is pushed past saturation and the level at which "
            "the mean signal stops rising is read off, then divided by the system "
            "gain. The peak of the temporal variance -- the textbook definition -- "
            "is also computed and reported as a cross-check; the two agree for a "
            "sensor that clips sharply and diverge for one with a soft knee."
        ),
        error=(
            "Now dominated by the system gain. The saturation level itself is "
            "read from a plateau of several sweep rungs and is known to well "
            "under a percent."
        ),
        read=(
            "Together with read noise this fixes the dynamic range. On its own a "
            "larger well only helps if the fixed-pattern ceiling is not already "
            "lower -- there is no point collecting more electrons if the "
            "pixel-to-pixel gain spread caps your SNR before you get there."
        ),
    ),
    "dynamic_range_db": E(
        title="Dynamic range",
        group="core",
        what=(
            "How much brighter the brightest measurable thing is than the "
            "faintest, in one frame, expressed in decibels. It answers: how much "
            "contrast can this camera capture at once, without either clipping "
            "the highlights or losing the shadows in noise? 60 dB is a ratio of "
            "1000:1; every 6 dB is a doubling."
        ),
        how="Full well divided by read noise, both in electrons; 20 log10 of the ratio.",
        error=(
            "The system gain cancels exactly here -- it divides into both the "
            "numerator and the denominator -- so this figure does not carry K's "
            "uncertainty at all, and is more certain than either input."
        ),
        read=(
            "This is the total span. The more useful question is how much of it "
            "is shot-noise-limited, i.e. as good as physics allows; see the "
            "shot-limited share."
        ),
    ),
    "linearity_error_max_pct": E(
        title="Linearity error",
        group="core",
        what=(
            "How far the camera's response bends away from a straight line. If "
            "doubling the light does not double the reported signal, then any "
            "measurement of relative brightness is wrong by that amount -- and "
            "unlike noise, this error does not average away, because it is the "
            "same every time."
        ),
        how=(
            "A straight line is fitted to signal against exposure time over the "
            "middle of the range (5% to 95% of saturation), and the largest "
            "deviations above and below are reported."
        ),
        error=(
            "The most source-sensitive metric in the report. If the lamp drifts "
            "during the sweep, the drift is indistinguishable from curvature -- "
            "so the sweep revisits its first exposure at the end, and the "
            "difference is folded in as a measured uncertainty rather than left "
            "as an assumption."
        ),
        read=(
            "For photometry this is a systematic floor: a 1% linearity error "
            "means intensity ratios are good to about 1% no matter how long you "
            "average. But read it with the three figures below before treating "
            "it as a fault -- on a sensor whose response bends smoothly, this "
            "number describes the straight line as much as the camera, and the "
            "largest relative miss always lands on the smallest signal."
        ),
    ),
    "linearity_compression_pct": E(
        title="Response compression",
        group="core",
        what=(
            "How much steepness the response loses between the faint end and "
            "saturation. This is the knee itself: as the well fills, each extra "
            "photon moves the output slightly less."
        ),
        how=(
            "The slope over the bottom third of the assessed range against the "
            "slope over the top third. Local slopes rather than one global fit, "
            "so the number is about the response and not about where a line "
            "happened to be anchored."
        ),
        error=(
            "Lamp drift is folded in as a measured term, exactly as for the "
            "linearity error: a source that fades during the sweep looks like "
            "a response that compresses, and nothing in the data can tell them "
            "apart after the fact."
        ),
        read=(
            "Unlike the linearity error above, this does not depend on the "
            "choice of fit, so it is the honest description of the curve. A few "
            "percent is ordinary for a CMOS sensor near full well."
        ),
    ),
    "linearity_residual_quadratic_pct": E(
        title="Irregularity after a smooth fit",
        group="core",
        what=(
            "What is left of the linearity error once smooth curvature is "
            "accounted for. Smooth compression can be calibrated out with a "
            "single second-order correction; a kink or a step cannot."
        ),
        how=(
            "A second-order polynomial is fitted over the same range, and the "
            "largest remaining deviation is reported."
        ),
        error=(
            "Carries the same measured lamp-drift term as the linearity error, "
            "since smooth drift is absorbed by a smooth fit and would flatter "
            "this figure."
        ),
        read=(
            "Compare it against the linearity error. Large linear error with a "
            "small residual here means the response is a smooth curve and is "
            "correctable. Both large means it is genuinely irregular, and no "
            "simple correction will help."
        ),
    ),
    "linearity_range_1pct_frac": E(
        title="Linear range (to 1%)",
        group="core",
        what=(
            "The fraction of saturation below which a straight line still fits "
            "the response to within one percent."
        ),
        how=(
            "The fit is extended upward from the faint end until the deviation "
            "first exceeds 1%; the last level that held is reported."
        ),
        error=(
            "Quantised by the sweep itself: the answer can only land on a rung "
            "that was actually measured, so a coarse sweep reports a coarse "
            "range."
        ),
        read=(
            "The directly actionable figure. Work below this level and "
            "linearity costs you nothing, with no correction and no "
            "calibration. Above it, either apply a response curve or accept the "
            "compression."
        ),
    ),
    "prnu_pct": E(
        title="PRNU (photo response non-uniformity)",
        group="core",
        what=(
            "Pixel-to-pixel differences in sensitivity. Illuminate the sensor "
            "perfectly evenly and the pixels still do not read the same, because "
            "each has a slightly different photodiode and microlens. Expressed as "
            "a percentage of the mean signal. Unlike noise, this pattern is "
            "frozen -- it is the same in every frame."
        ),
        how=(
            "The spatial spread of a heavily averaged flat field, after "
            "subtracting a matching dark and after removing the residual temporal "
            "noise. The lamp's own unevenness is separated by fitting and "
            "dividing out a smooth low-order surface; both the corrected and "
            "uncorrected figures are reported, along with the surface removed, "
            "so the separation can be judged rather than trusted."
        ),
        error=(
            "Statistical over the pixel count, which is large, so the honest "
            "uncertainty is dominated by how well the lamp profile was separated "
            "-- which is why the uncorrected value is shown beside it."
        ),
        read=(
            "This sets a hard ceiling on SNR of about 1/PRNU, reached at bright "
            "signal levels and unaffected by more light or more averaging, "
            "because averaging removes only what changes between frames. Flat-"
            "field correction is the only thing that lifts it."
        ),
    ),
    "dsnu_e": E(
        title="DSNU (dark signal non-uniformity)",
        group="dark",
        what=(
            "Pixel-to-pixel differences in the offset each pixel sits at with no "
            "light -- the static grain visible in a dark frame. Like PRNU it is "
            "frozen rather than random, so it survives averaging."
        ),
        how=(
            "The spatial spread of a heavily averaged dark frame, with the "
            "residual temporal noise subtracted, converted to electrons. Computed "
            "within each pixel class, so a colour filter or micro-polarizer "
            "mosaic is not mistaken for sensor structure."
        ),
        error="Pixel statistics plus the system gain's uncertainty.",
        read=(
            "Matters most for faint, heavily averaged measurements. Average 100 "
            "frames and the read noise drops by ten while this does not move at "
            "all, so it typically becomes the limiting term -- which is the "
            "quantitative reason to subtract a dark frame."
        ),
    ),
    "dark_current_e_per_s": E(
        title="Dark current",
        group="dark",
        what=(
            "Electrons generated by heat rather than by light, accumulating for "
            "as long as the shutter is open. It is why a long exposure of nothing "
            "is not black. It sets a limit on exposure *time* rather than on "
            "scene brightness."
        ),
        how=(
            "The slope of mean dark signal against exposure time over a ramp of "
            "exposures, divided by the system gain."
        ),
        error=(
            "The ramp fit and the system gain. But the honest uncertainty is "
            "temperature: dark current roughly doubles every 6-8 C, so a figure "
            "without a recorded sensor temperature is ambiguous by a large "
            "factor, and the report marks it as such."
        ),
        read=(
            "Multiply by your exposure time to get the electrons it contributes, "
            "and compare against your signal. If it is small, cooling would buy "
            "you nothing. It brings its own shot noise as well as an offset, and "
            "only the offset can be subtracted."
        ),
    ),
    "sensitivity_threshold_e": E(
        title="Absolute sensitivity threshold",
        group="core",
        what=(
            "The faintest signal, in electrons, that produces a signal-to-noise "
            "ratio of 1 -- the point at which a thing is as strong as the noise "
            "hiding it. The practical floor of a single frame."
        ),
        how="Derived from the read noise by solving SNR = 1 for the signal.",
        error="Inherited from read noise.",
        read=(
            "To detect something fainter you must average (which improves this as "
            "the square root of the frame count, until fixed pattern stops it) or "
            "collect more light."
        ),
    ),
    # ---- integrity ------------------------------------------------------
    "black_level_clipping_pixels_at_floor": E(
        title="Pixels at the floor",
        group="integrity",
        what=(
            "The fraction of dark pixels reading exactly zero. It should be "
            "essentially none."
        ),
        how="Counted directly in a capped-lens stack.",
        error="Exact count; no uncertainty.",
        read=(
            "If pixels are piling up at zero, the bottom half of the noise "
            "distribution is being cut off and the measured read noise is better "
            "than the truth. This is the most common way a camera "
            "characterization flatters its subject, which is why it is a gate "
            "rather than a metric."
        ),
    ),
    "illumination_uniformity_pct": E(
        title="Illumination uniformity",
        group="integrity",
        what=(
            "How evenly the lamp lit the measured area, peak to peak, after "
            "blurring away pixel-to-pixel structure."
        ),
        how="Measured on the brightest unsaturated sweep rung, over the analysis region.",
        error="A measurement of the bench, not of the camera.",
        read=(
            "Below about 3% the photon-transfer results are sound. Above it, the "
            "brightest part of the field saturates while the rest is still "
            "responding, so full well and dynamic range read LOW -- a one-sided "
            "bias, not a symmetric error."
        ),
    ),
    "source_drift_pct": E(
        title="Source drift",
        group="integrity",
        what=(
            "How much the lamp's output changed between the start and the end of "
            "the exposure sweep."
        ),
        how=(
            "The sweep revisits its very first exposure setting after finishing, "
            "and the two signals are compared."
        ),
        error="Directly measured, not estimated.",
        read=(
            "Lamp drift is indistinguishable from a curved response, so it "
            "contaminates linearity and PRNU. Measuring it converts an unstated "
            "assumption into a stated uncertainty."
        ),
    ),
    # ---- fixed pattern structure ---------------------------------------
    "fpn_column_dn": E(
        title="Column fixed pattern",
        group="dark",
        what=(
            "The part of the static pattern that is organised into vertical "
            "stripes. Classic CMOS behaviour: each column has its own amplifier "
            "and converter, and they do not match perfectly."
        ),
        how=(
            "The dark frame's variance is split into row, column and per-pixel "
            "parts, which are orthogonal so their shares add to 100%."
        ),
        error="Exact decomposition of the measured frame.",
        read=(
            "Column structure is the cheapest fixed pattern to remove -- a single "
            "offset per column, rather than a full per-pixel map. If most of the "
            "pattern lives here, a small correction buys a lot."
        ),
    ),
    "fpn_pixel_dn": E(
        title="Per-pixel fixed pattern",
        group="dark",
        what="The part of the static pattern that is genuinely pixel-to-pixel.",
        how="Whatever remains once row and column structure is removed.",
        error="Exact decomposition.",
        read=(
            "Irreducible without a full per-pixel calibration map. This is the "
            "part that is a property of the silicon rather than of the readout."
        ),
    ),
    "read_noise_excess_kurtosis": E(
        title="Noise distribution shape",
        group="dark",
        what=(
            "Whether the per-pixel noise is one well-behaved population or a "
            "quiet majority plus a tail of misbehaving pixels. Zero means a "
            "textbook bell curve; positive means heavy tails."
        ),
        how="The distribution of per-pixel temporal spread across a dark stack.",
        error="Statistical over the pixel count.",
        read=(
            "A clearly positive value means some pixels flip between discrete "
            "levels -- random telegraph signal, a known CMOS behaviour. A single "
            "read-noise figure hides them, and they are where measurement "
            "outliers come from. Read it beside the 99.9th percentile."
        ),
    ),
    # ---- defects --------------------------------------------------------
    "hot_pixel_clustered": E(
        title="Clustered hot pixels",
        group="defects",
        what=(
            "Defective pixels that touch another defective pixel. The count that "
            "actually matters."
        ),
        how="Connected-component analysis of the defect map.",
        error="Exact count at the stated threshold.",
        read=(
            "An isolated bad pixel is repairable -- its neighbours are good, so "
            "interpolation recovers it with no real loss. A cluster is not: there "
            "is no local information left to interpolate from, and whatever was "
            "in the scene there is gone. Four hundred isolated defects are less "
            "damaging than forty arranged in eight clusters."
        ),
    ),
    # ---- regimes --------------------------------------------------------
    "read_shot_crossover_e": E(
        title="Read/shot crossover",
        group="regimes",
        what=(
            "The signal level below which the camera's own electronics are the "
            "dominant noise, and above which the light's own randomness is."
        ),
        how="Where read noise squared equals the signal, which follows from the noise model.",
        error="Inherited from read noise.",
        read=(
            "Below this point more light helps enormously and a quieter camera "
            "helps too. Above it, a quieter camera changes nothing at all."
        ),
    ),
    "shot_fpn_crossover_e": E(
        title="Shot/fixed-pattern crossover",
        group="regimes",
        what=(
            "The signal level above which the frozen pixel-to-pixel pattern "
            "dominates everything else."
        ),
        how="Where the PRNU term equals the shot noise: one over PRNU squared.",
        error="Inherited from PRNU.",
        read=(
            "The most consequential number here. Above it, SNR stops improving "
            "no matter how bright the scene or how many frames you average, "
            "because the pattern is identical in every frame. Only flat-field "
            "correction moves this."
        ),
    ),
    "shot_limited_fraction": E(
        title="Shot-limited share of range",
        group="regimes",
        what=(
            "How much of the camera's dynamic range sits in the regime where the "
            "only meaningful noise is the light's own randomness."
        ),
        how="The span between the two crossovers, as a share of the total range.",
        error="Propagated from read noise and PRNU.",
        read=(
            "In this band the camera is as good as physics permits and no "
            "different camera would do better. Outside it, something in the "
            "hardware is responsible -- which is where an upgrade could change "
            "the answer."
        ),
    ),
    "fpn_snr_ceiling": E(
        title="Fixed-pattern SNR ceiling",
        group="regimes",
        what=(
            "The highest signal-to-noise ratio a flat scene can reach, set "
            "entirely by PRNU."
        ),
        how="One divided by PRNU.",
        error="Inherited from PRNU.",
        read=(
            "Independent of brightness, exposure and averaging. If your target "
            "precision is finer than this, no amount of light or time will get "
            "you there -- flat-fielding is not optional in that case, it is the "
            "measurement."
        ),
    ),
    # ---- controls -------------------------------------------------------
    "unity_gain_db": E(
        title="Unity gain point",
        group="controls",
        what=(
            "The analog gain setting at which one electron moves the output by "
            "one count."
        ),
        how="Interpolated from the system gain measured at several gain settings.",
        error="From the fit across gain points.",
        read=(
            "Gain amplifies signal and noise together, so it cannot improve SNR. "
            "Its only real job is to lift the read noise above the converter's "
            "step size, and past this point that job is done. Further gain buys "
            "nothing while shrinking the electron-referred full well. Most "
            "cameras are run well past it because nothing on the interface says "
            "where it is."
        ),
    ),
    "binning_signal_ratio": E(
        title="Binning behaviour",
        group="controls",
        what=(
            "Whether 2x2 binning adds the four pixels' charge together or "
            "averages them."
        ),
        how="The measured signal ratio between binned and unbinned flat fields.",
        error="Ratio of two well-averaged means; small.",
        read=(
            "About 4 means charge summing: four times the signal, roughly double "
            "the SNR, a genuine sensitivity gain paid for in resolution. About 1 "
            "means averaging: no signal gain and only a square-root-of-two noise "
            "improvement. The datasheet often does not say which, and the "
            "difference decides whether binning is worth doing."
        ),
    ),
    # ---- stability ------------------------------------------------------
    "optimal_averaging_time_s": E(
        title="Optimal averaging time",
        group="stability",
        what=(
            "How long you can usefully average before drift starts costing you "
            "more than noise reduction gains you."
        ),
        how=(
            "The minimum of the Allan deviation curve, which compares adjacent "
            "time-averages rather than comparing everything to a global mean, and "
            "so separates random noise from slow drift."
        ),
        error=(
            "Set by how long the series ran: an optimum near either end of the "
            "measured range means the true one lies outside it, and the report "
            "says so."
        ),
        read=(
            "Averaging for less than this throws away precision you could have "
            "had. Averaging for longer actively makes the measurement worse. This "
            "is the single most useful number for planning a photometric "
            "measurement."
        ),
    ),
    "signal_drift_pct_per_hour": E(
        title="Signal drift",
        group="stability",
        what="How much the measured signal wanders over an hour with nothing changing.",
        how="A straight-line fit through the mean signal of a long unchanging run.",
        error="Fit uncertainty over the run.",
        read=(
            "This is a systematic, so averaging cannot remove it. Only "
            "re-referencing to a standard -- or waiting for thermal equilibrium, "
            "if the drift correlates with temperature -- will."
        ),
    ),
    "temperature_rise_c": E(
        title="Self-heating",
        group="stability",
        what="How much the sensor warmed during the run under its own power.",
        how="Sensor temperature readback logged throughout.",
        error="Sensor readback resolution.",
        read=(
            "Dark current roughly doubles every 6-8 C, so this is how much your "
            "dark frame changes while you work. It is also the lever arm that "
            "makes the dark-current doubling temperature measurable without any "
            "temperature control at all."
        ),
    ),
    # ---- correction -----------------------------------------------------
    "prnu_residual_pct": E(
        title="PRNU after correction",
        group="correction",
        what=(
            "How much fixed pattern is left once a flat-field correction has been "
            "applied. This, not the raw PRNU, is what your system actually "
            "experiences."
        ),
        how=(
            "A gain map is built from one set of frames and applied to an "
            "independent set. Correcting frames with a map built from those same "
            "frames would divide out the temporal noise as well and report a "
            "residual no real measurement could reproduce."
        ),
        error="Pixel statistics on the corrected frames.",
        read=(
            "The SNR ceiling after correction is one over this. If it is ten "
            "times smaller than the raw PRNU, flat-fielding has bought you a "
            "factor of ten at the bright end."
        ),
    ),
    "correction_decay_ratio": E(
        title="Correction stability",
        group="correction",
        what=(
            "How much worse a flat-field correction gets when applied later than "
            "it was built."
        ),
        how=(
            "The same correction is applied to fresh frames taken after a delay, "
            "and the residual is compared."
        ),
        error="Ratio of two residual measurements.",
        read=(
            "A ratio near 1 means the correction holds and can be built rarely. "
            "Well above 1 sets your recalibration interval directly -- an "
            "operational number that appears on no datasheet."
        ),
    ),
    "prnu_naive_across_classes_pct": E(
        title="PRNU ignoring pixel classes",
        group="core",
        what=(
            "What PRNU would be if the sensor's colour-filter or micro-polarizer "
            "mosaic were ignored. Shown only to make the mosaic's size visible."
        ),
        how="The spatial spread across all pixels, with no regard for which class they belong to.",
        error="Not a meaningful measurement of the sensor.",
        read=(
            "On a polarization or colour sensor this is several times the real "
            "PRNU, because it is measuring the analyzer or filter mosaic rather "
            "than pixel-to-pixel variation. It is here as a demonstration of why "
            "the per-class figure is the one to use."
        ),
    ),
    "prnu_cross_class_pct": E(
        title="Cross-class spread",
        group="core",
        what=(
            "How much the average response differs between the sensor's pixel "
            "classes -- the four micro-polarizer orientations, or the colour "
            "filter positions."
        ),
        how="The spread of the per-class mean responses.",
        error=(
            "The dominant error is not statistical. This figure cannot "
            "distinguish the camera's own analyzer mismatch from polarization "
            "in the illumination, because both make the classes read "
            "differently. See below."
        ),
        read=(
            "Not a defect, and on a polarization camera it is the number that "
            "sets your polarimetric accuracy -- but it is TWO things added "
            "together, and only one of them belongs to the camera. "
            "Analyzer transmission mismatch is a fixed calibration constant. "
            "Polarization in your illumination is a property of the bench and "
            "changes whenever you move it. Baking the second into a "
            "calibration file makes every later measurement inherit tonight's "
            "setup. Separate them by rotating the camera about its optical "
            "axis and re-measuring: the camera term rotates with the sensor, "
            "the illumination term stays fixed in the lab frame. On the "
            "reference CS505MUP1 a measured 4.37% split into 4.00% "
            "illumination and 1.12% camera -- four fifths of it was the "
            "bench. Zero by construction on a mono sensor."
        ),
    ),
}


def explanation_for(name: str) -> Explanation | None:
    return EXPLANATIONS.get(name)


#: Order and titles of the report's metric sections.
GROUPS: list[tuple[str, str, str]] = [
    (
        "core",
        "Core response",
        ("What the camera does with light: how counts relate to electrons, how "
        "much it can hold, how cleanly it responds."),
    ),
    (
        "regimes",
        "Where the limits are",
        ("Which noise source dominates at which signal level -- and therefore "
        "which part of the operating range is limited by physics rather than by "
        "this particular camera."),
    ),
    (
        "dark",
        "Dark behaviour",
        "What the camera contributes before any light arrives.",
    ),
    (
        "defects",
        "Defective pixels",
        ("Not how many, but how they are arranged -- which is what decides "
        "whether they can be repaired."),
    ),
    (
        "controls",
        "Response to controls",
        "What each knob actually buys, and where it stops helping.",
    ),
    (
        "stability",
        "Stability over time",
        "How long the camera can be trusted, and how long averaging keeps paying.",
    ),
    (
        "correction",
        "After correction",
        ("What survives dark subtraction and flat-fielding -- the figures your "
        "system actually experiences."),
    ),
    (
        "integrity",
        "Measurement integrity",
        "Checks on the measurement itself, so the numbers above can be judged.",
    ),
]
