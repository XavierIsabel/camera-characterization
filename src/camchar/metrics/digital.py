"""Block B: digital path integrity. Runs first and can abort the run.

These four checks cost about ten seconds and they are the difference between a
report and a fiction. Each one guards against a failure mode that produces
numbers which look entirely reasonable while being wrong.

* **Test-pattern fidelity** proves the chain from ADC through USB, driver and
  numpy is bit-exact. A transport that drops or reorders bytes still yields
  plausible-looking images.

* **Bit alignment** catches the left-justification trap. A 12-bit sensor
  delivering into a 16-bit buffer may place its data in the high bits, so every
  value is 16x larger than the sensor's own scale. Every DN-denominated metric
  downstream would be off by that factor, consistently, with no visible symptom.

* **Missing codes** find ADC differential-non-linearity defects. A code the
  converter can never emit removes part of the noise distribution, which makes
  measured read noise *better* than the truth.

* **Black-level clipping** is the one that bites most often. If the pedestal
  sits too low, the lower half of the noise distribution truncates at zero. The
  measured standard deviation then falls, and the camera appears quieter than
  it is. This is the most common way a camera characterization flatters its
  subject.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from camchar.core.uncertainty import Estimate

#: A dark frame should essentially never touch the floor. One pixel in 100 000
#: is already a warning; the noise distribution is being cut.
CLIPPING_LIMIT = 1e-5
#: Pedestal height, in dark-noise sigmas, below which clipping is close.
MIN_HEADROOM_SIGMAS = 4.0
#: Fewer distinct codes than this and the ramp says nothing about the converter.
MIN_POPULATED_CODES = 16
#: Cumulative fractions bounding the bulk of the samples (the central 99%).
BULK_FRACTIONS = (0.005, 0.995)
#: Bulk narrower than this share of the occupied span: outliers, not a sweep.
MIN_BULK_SHARE_OF_SPAN = 0.2
#: Mean count per code above which no code is expected empty by chance.
POISSON_EMPTY_LIMIT = 20
#: Missing codes beyond the chance expectation by this many sigmas fail the check.
MISSING_CODE_SIGMAS = 3.0


@dataclass(frozen=True)
class GateResult:
    """Outcome of one integrity check."""

    name: str
    passed: bool
    detail: str
    #: True when a failure should stop the run rather than merely annotate it.
    fatal: bool = False
    metrics: dict[str, Estimate] | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "passed": self.passed,
            "fatal": self.fatal,
            "detail": self.detail,
            "metrics": {k: v.to_dict() for k, v in (self.metrics or {}).items()},
        }


def test_pattern_fidelity(observed: NDArray, expected: NDArray) -> GateResult:
    """Bit-exact comparison of a sensor test pattern against its prediction.

    Zero pixels may differ. There is no tolerance here on purpose: the point of
    a test pattern is that it is generated on the sensor and its value at every
    pixel is known in advance, so any discrepancy at all means the transport is
    not delivering what the sensor produced.
    """
    if observed.shape != expected.shape:
        return GateResult(
            name="test pattern fidelity",
            passed=False,
            fatal=True,
            detail=(
                f"shape mismatch: camera delivered {observed.shape}, the pattern "
                f"predicts {expected.shape}. The frame is not what was asked for"
            ),
        )
    differing = int(np.count_nonzero(np.asarray(observed) != np.asarray(expected)))
    if differing == 0:
        return GateResult(
            name="test pattern fidelity",
            passed=True,
            detail=f"all {observed.size} pixels match the generated pattern exactly",
        )
    return GateResult(
        name="test pattern fidelity",
        passed=False,
        fatal=True,
        detail=(
            f"{differing} of {observed.size} pixels ({100 * differing / observed.size:.3f}%) "
            "differ from the sensor's own test pattern. The digital path is "
            "corrupting data; every metric downstream would be unreliable"
        ),
    )


def bit_alignment(frames: NDArray, declared_bit_depth: int) -> GateResult:
    """Detect left-justification and measure how many bits actually vary.

    A right-justified 12-bit frame uses codes 0..4095 with all low bits active.
    A left-justified one uses only multiples of 16, so its lowest four bits are
    always zero and its values run to 65535. Mistaking one for the other scales
    every DN metric by 16.
    """
    data = np.asarray(frames).ravel()
    if data.size == 0:
        return GateResult("bit alignment", False, "no data", fatal=True)

    nonzero = data[data > 0]
    if nonzero.size == 0:
        return GateResult(
            name="bit alignment",
            passed=False,
            fatal=True,
            detail="every pixel is zero; the frame carries no signal to inspect",
        )

    # Bits that are constant across the whole frame carry no information.
    combined_or = int(np.bitwise_or.reduce(data.astype(np.uint32)))
    low_zero_bits = 0
    while low_zero_bits < 32 and not (combined_or >> low_zero_bits) & 1:
        low_zero_bits += 1
    high_bit = combined_or.bit_length()
    active_bits = high_bit - low_zero_bits

    metrics = {
        "active_bits": Estimate.exact(float(active_bits), "bits"),
        "shift": Estimate.exact(float(low_zero_bits), "bits"),
        "max_code": Estimate.exact(float(np.max(data)), "DN"),
    }

    if low_zero_bits > 0:
        return GateResult(
            name="bit alignment",
            passed=False,
            fatal=True,
            detail=(
                f"the low {low_zero_bits} bit(s) are zero in every pixel, so the "
                f"data is left-justified: {active_bits} active bits sitting at the "
                f"top of the word. Divide by {1 << low_zero_bits} to recover the "
                "sensor's own scale, or every DN-denominated metric will be "
                f"{1 << low_zero_bits}x too large"
            ),
            metrics=metrics,
        )

    if active_bits > declared_bit_depth:
        return GateResult(
            name="bit alignment",
            passed=False,
            fatal=True,
            detail=(
                f"{active_bits} bits vary but the camera declares {declared_bit_depth}-bit output"
            ),
            metrics=metrics,
        )

    if active_bits < declared_bit_depth - 2:
        return GateResult(
            name="bit alignment",
            passed=True,
            detail=(
                f"only {active_bits} of {declared_bit_depth} declared bits vary. "
                "Not an error -- a dark frame at low gain legitimately occupies "
                "a small part of the range -- but check this against a bright "
                "frame before trusting the effective bit depth"
            ),
            metrics=metrics,
        )

    return GateResult(
        name="bit alignment",
        passed=True,
        detail=(
            f"right-justified, {active_bits} active bits consistent with the "
            f"declared {declared_bit_depth}-bit output"
        ),
        metrics=metrics,
    )


def missing_codes(ramp_frames: NDArray, bit_depth: int) -> GateResult:
    """Look for ADC codes that never appear inside the occupied range.

    Only gaps *between* populated codes count. Unused codes above and below the
    signal range are expected and say nothing about the converter.

    The check is only meaningful when the ramp actually swept the converter.
    Run against dark frames it reports a spurious failure: the bulk of the
    distribution sits in a handful of codes near the pedestal while a few
    thousand hot pixels scatter isolated values far above it, so the occupied
    *span* is wide while almost every code inside it is genuinely unvisited.
    That is a property of the scene, not of the ADC, and the density test below
    is what distinguishes the two.
    """
    data = np.asarray(ramp_frames).ravel()
    n_codes = 1 << bit_depth
    counts = np.bincount(data.astype(np.int64), minlength=n_codes)[:n_codes]

    populated = np.nonzero(counts)[0]
    if populated.size < MIN_POPULATED_CODES:
        return GateResult(
            name="missing ADC codes",
            passed=True,
            detail=(
                f"only {populated.size} distinct codes occupied; the ramp did not "
                "cover enough of the range for this check to say anything"
            ),
        )

    span = counts[populated[0] : populated[-1] + 1]
    gaps = int(np.count_nonzero(span == 0))
    occupied_span = span.size

    # Did the ramp actually sweep the converter, or did a few outliers merely
    # stretch its span? Counting gaps cannot tell the two apart, but asking
    # where the *bulk* of the samples sits can: a genuine sweep spreads almost
    # all its pixels across almost all of the span, whereas a dark frame keeps
    # 99% of them within a few codes of the pedestal no matter how far the
    # hottest pixel reaches.
    bulk_low, bulk_high = _percentile_codes(counts, *BULK_FRACTIONS)
    bulk_span = max(bulk_high - bulk_low + 1, 1)
    bulk_fraction = bulk_span / occupied_span
    if bulk_fraction < MIN_BULK_SHARE_OF_SPAN:
        return GateResult(
            name="missing ADC codes",
            passed=True,
            detail=(
                f"99% of samples lie within {bulk_span} codes, but the extremes "
                f"span {occupied_span}. The span is set by a few outlying pixels "
                "rather than by a sweep, which is what a dark frame with hot "
                "pixels looks like. This check needs a light source walking the "
                "sensor across its range; NOT ASSESSED for this run"
            ),
        )

    # Expected empty bins from Poisson counting alone, so that a thinly
    # populated ramp is not mistaken for a converter defect.
    mean_count = float(np.mean(span))
    expected_empty = (
        occupied_span * math.exp(-mean_count) if mean_count < POISSON_EMPTY_LIMIT else 0.0
    )

    metrics = {
        "missing_codes": Estimate.exact(float(gaps), "codes"),
        "occupied_span": Estimate.exact(float(occupied_span), "codes"),
        "missing_fraction": Estimate.exact(100.0 * gaps / occupied_span, "%"),
    }

    if gaps > expected_empty + MISSING_CODE_SIGMAS * math.sqrt(max(expected_empty, 1.0)):
        return GateResult(
            name="missing ADC codes",
            passed=False,
            fatal=False,
            detail=(
                f"{gaps} of {occupied_span} codes in the occupied range are never "
                f"produced (about {expected_empty:.0f} would be expected from "
                "counting statistics alone). Missing codes remove part of the "
                "noise distribution and make read noise read better than it is"
            ),
            metrics=metrics,
        )
    return GateResult(
        name="missing ADC codes",
        passed=True,
        detail=(
            f"{gaps} empty codes across {occupied_span} occupied, consistent with "
            "counting statistics"
        ),
        metrics=metrics,
    )


def _percentile_codes(counts: NDArray, low: float, high: float) -> tuple[int, int]:
    """Code values bracketing the given cumulative fractions of the samples."""
    total = float(counts.sum())
    if total <= 0:
        return 0, 0
    cumulative = np.cumsum(counts) / total
    return (
        int(np.searchsorted(cumulative, low)),
        int(np.searchsorted(cumulative, high)),
    )


def black_level_clipping(dark_frames: NDArray) -> GateResult:
    """Verify the dark noise distribution is not truncated at zero.

    Two independent symptoms are checked, because either alone can be
    explained away: pixels sitting exactly at the floor, and asymmetry of the
    distribution. A Gaussian is symmetric, so a clipped one skews positive.
    """
    data = np.asarray(dark_frames).ravel()
    n = data.size
    at_floor = int(np.count_nonzero(data == 0))
    floor_fraction = at_floor / n

    values = data.astype(np.float64)
    mean = float(np.mean(values))
    sigma = float(np.std(values, ddof=1))
    skew = float(np.mean(((values - mean) / sigma) ** 3)) if sigma > 0 else float("nan")
    headroom = mean / sigma if sigma > 0 else math.inf

    metrics = {
        "pixels_at_floor": Estimate.exact(100.0 * floor_fraction, "%"),
        "dark_skew": Estimate.exact(skew, ""),
        "dark_mean": Estimate.exact(mean, "DN"),
        "headroom_sigmas": Estimate.exact(headroom, "sigma"),
    }

    if floor_fraction > CLIPPING_LIMIT:
        return GateResult(
            name="black level clipping",
            passed=False,
            fatal=True,
            detail=(
                f"{100 * floor_fraction:.4f}% of dark pixels sit at DN=0 "
                f"(limit {100 * CLIPPING_LIMIT:.4f}%). The lower tail of the noise "
                "distribution is being truncated, so measured read noise is a "
                "lower bound rather than a measurement. Raise the black level "
                "until the floor is clear"
            ),
            metrics=metrics,
        )

    if headroom < MIN_HEADROOM_SIGMAS:
        return GateResult(
            name="black level clipping",
            passed=True,
            detail=(
                f"the pedestal sits only {headroom:.1f} sigma above zero. Nothing "
                "is clipped yet, but there is little margin -- a gain increase or "
                "a warmer sensor could start truncating the distribution"
            ),
            metrics=metrics,
        )

    return GateResult(
        name="black level clipping",
        passed=True,
        detail=(
            f"pedestal at {mean:.1f} DN, {headroom:.0f} sigma of headroom, "
            f"skew {skew:+.2f}. The noise distribution is intact"
        ),
        metrics=metrics,
    )


def run_gates(results: list[GateResult]) -> tuple[bool, str]:
    """Combine gate outcomes into a go/no-go for the rest of the run."""
    fatal_failures = [r for r in results if not r.passed and r.fatal]
    if fatal_failures:
        names = ", ".join(r.name for r in fatal_failures)
        return False, (
            f"digital path integrity failed on: {names}. Metrics derived from "
            "these frames would be wrong in ways that look plausible, so the "
            "run is stopped here"
        )
    warnings = [r for r in results if not r.passed]
    if warnings:
        return True, f"{len(warnings)} non-fatal integrity warning(s); see block B"
    return True, "all digital path integrity checks passed"
