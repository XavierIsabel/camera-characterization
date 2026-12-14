"""A synthetic CMOS sensor with known parameters.

This is the tool's test oracle. Every estimator in :mod:`camchar.metrics` is
validated by generating frames whose true system gain, read noise, dark
current, DSNU, PRNU and full well are known by construction, then asserting the
estimator recovers them *within its own stated uncertainty*. A tool that claims
+/-1.6% must actually land within +/-1.6% on data whose answer we know.

For that test to mean anything this module must share no code with the
estimators. It is written forward (parameters -> frames) from the textbook
model; the estimators work backward (frames -> parameters) by an independent
route. Do not refactor common helpers out of the two sides.

The forward model, per pixel, per frame::

    mu_e     = photon_rate * t * illumination(x,y) * class_gain * (1 + prnu)
    signal_e = Poisson(mu_e) + Poisson(dark_rate * t) + dsnu_offset
    total_e  = min(signal_e, full_well)                     # charge saturation
    DN       = round(offset_dn + K * total_e + N(0, K*read_noise_e))
    DN       = clip(DN, 0, 2**bits - 1)                     # ADC saturation

Read noise is added after the gain because it is a readout-chain quantity; it
is specified in electrons and scaled by K so the two views agree.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Self

import numpy as np
from numpy.typing import NDArray

from camchar.core.pixel_classes import PixelClassMap


@dataclass
class SensorTruth:
    """Ground-truth parameters of a synthetic sensor.

    Defaults approximate a Sony IMX249-class mono global-shutter CMOS at
    unity-ish gain, which is what the Basler acA1920-40um carries.
    """

    width: int = 256
    height: int = 256
    bit_depth: int = 12

    #: System gain, DN per electron. A 12-bit ADC spanning a ~14 ke- well
    #: implies roughly 4000/14000 = 0.27 DN/e-; anything much smaller would
    #: waste most of the available codes, and anything much larger would clip
    #: the well before the ADC fills.
    gain_dn_per_e: float = 0.269
    #: Temporal read noise, electrons RMS. At the gain above this is ~1.8 DN,
    #: comfortably above the 1 DN quantization step, so the ADC resolves the
    #: noise it is meant to measure.
    read_noise_e: float = 6.8
    #: Dark offset pedestal, DN. Must be high enough that the noise is not
    #: clipped at zero -- Block B checks exactly this.
    offset_dn: float = 60.0
    #: Charge capacity, electrons. Sits just below the ADC ceiling so charge
    #: saturation, not digital clipping, sets the turnover.
    full_well_e: float = 14_000.0
    #: Dark current, electrons per second at the reference temperature.
    dark_current_e_per_s: float = 12.0
    #: Dark signal non-uniformity: std of the fixed per-pixel offset, electrons.
    dsnu_e: float = 3.0
    #: Photo response non-uniformity: std of the fixed per-pixel gain, fraction.
    prnu_fraction: float = 0.010
    #: Fraction of pixels that are hot, and their dark-current multiplier.
    hot_pixel_fraction: float = 2e-4
    hot_pixel_factor: float = 60.0

    #: Peak-to-edge falloff of the illumination profile, fraction. This is the
    #: lamp's non-uniformity, which PRNU estimation must separate out.
    illumination_falloff: float = 0.12
    #: Per-pixel-class photo gain (DoFP analyzer transmissions, Bayer filter
    #: throughput). Keyed by class name; missing classes default to 1.0.
    class_gains: dict[str, float] = field(default_factory=dict)

    #: Fixed-pattern column offsets, electrons RMS -- the classic CMOS
    #: per-column amplifier signature the spectrogram is meant to find.
    column_fpn_e: float = 0.0
    #: Fixed-pattern row offsets, electrons RMS.
    row_fpn_e: float = 0.0

    seed: int = 1234

    @property
    def dn_max(self) -> int:
        return (1 << self.bit_depth) - 1

    @property
    def read_noise_dn(self) -> float:
        return self.read_noise_e * self.gain_dn_per_e

    @property
    def saturation_dn(self) -> float:
        """Where the response stops -- charge or ADC limit, whichever is lower."""
        return min(self.offset_dn + self.gain_dn_per_e * self.full_well_e, self.dn_max)

    @property
    def full_well_effective_e(self) -> float:
        """Electrons actually reachable before something clips."""
        return min(self.full_well_e, (self.dn_max - self.offset_dn) / self.gain_dn_per_e)

    @property
    def dynamic_range_db(self) -> float:
        return 20.0 * np.log10(self.full_well_effective_e / self.read_noise_e)


class SyntheticSensor:
    """Generates frames from a :class:`SensorTruth`.

    Fixed-pattern maps (DSNU, PRNU, hot pixels, row/column FPN, illumination)
    are drawn once at construction and reused for every frame, exactly as a
    real sensor's are. Temporal noise is redrawn per frame.
    """

    def __init__(
        self,
        truth: SensorTruth | None = None,
        pixel_classes: PixelClassMap | None = None,
    ) -> None:
        self.truth = truth or SensorTruth()
        self.pixel_classes = pixel_classes or PixelClassMap.mono()
        self._rng = np.random.default_rng(self.truth.seed)
        self._build_fixed_patterns()
        #: Redrawn per frame; exposed so tests can seed reproducibly.
        self._temporal_rng = np.random.default_rng(self.truth.seed + 1)

    # ---- fixed patterns ------------------------------------------------

    def _build_fixed_patterns(self) -> None:
        t = self.truth
        shape = (t.height, t.width)
        rng = self._rng

        # Per-pixel dark offset, electrons. This is what DSNU measures.
        self.dsnu_map = rng.normal(0.0, t.dsnu_e, size=shape)

        # Row and column banding, added on top of the per-pixel term.
        if t.column_fpn_e > 0:
            self.dsnu_map += rng.normal(0.0, t.column_fpn_e, size=(1, t.width))
        if t.row_fpn_e > 0:
            self.dsnu_map += rng.normal(0.0, t.row_fpn_e, size=(t.height, 1))

        # Per-pixel photo gain deviation. This is what PRNU measures.
        self.prnu_map = rng.normal(1.0, t.prnu_fraction, size=shape)

        # Hot pixels: a dark-current multiplier on a sparse set.
        self.dark_rate_map = np.full(shape, t.dark_current_e_per_s, dtype=np.float64)
        n_hot = round(t.hot_pixel_fraction * t.width * t.height)
        if n_hot > 0:
            flat_idx = rng.choice(t.width * t.height, size=n_hot, replace=False)
            self.hot_pixel_indices = np.unravel_index(flat_idx, shape)
            self.dark_rate_map[self.hot_pixel_indices] *= t.hot_pixel_factor
        else:
            self.hot_pixel_indices = (np.array([], int), np.array([], int))

        # Lamp profile: a smooth radial falloff, normalized to 1.0 at centre.
        yy, xx = np.mgrid[0 : t.height, 0 : t.width]
        cy, cx = (t.height - 1) / 2.0, (t.width - 1) / 2.0
        r2 = ((yy - cy) / max(cy, 1)) ** 2 + ((xx - cx) / max(cx, 1)) ** 2
        self.illumination_map = 1.0 - t.illumination_falloff * (r2 / 2.0)

        # Per-class photo gain: analyzer transmission on DoFP, filter on Bayer.
        self.class_gain_map = np.ones(shape, dtype=np.float64)
        for pixel_class in self.pixel_classes:
            gain = t.class_gains.get(pixel_class.name, 1.0)
            if gain != 1.0:
                view = pixel_class.extract(self.class_gain_map)
                view[...] = gain

    # ---- frame generation ----------------------------------------------

    def frame(self, exposure_s: float, photon_rate_e_per_s: float = 0.0) -> NDArray[np.uint16]:
        """One frame. ``photon_rate_e_per_s`` is the photoelectron rate at the
        centre of an unvignetted, unity-gain pixel."""
        return self.frames(1, exposure_s, photon_rate_e_per_s)[0]

    def frames(
        self, n: int, exposure_s: float, photon_rate_e_per_s: float = 0.0
    ) -> NDArray[np.uint16]:
        """``n`` independent frames, shape ``(n, height, width)``."""
        t = self.truth
        rng = self._temporal_rng

        mean_photo_e = (
            photon_rate_e_per_s
            * exposure_s
            * self.illumination_map
            * self.class_gain_map
            * self.prnu_map
        )
        mean_dark_e = self.dark_rate_map * exposure_s

        out = np.empty((n, t.height, t.width), dtype=np.uint16)
        for i in range(n):
            # Shot noise on photo and dark charge, independently Poisson.
            collected_e = rng.poisson(np.maximum(mean_photo_e, 0.0)).astype(np.float64)
            collected_e += rng.poisson(np.maximum(mean_dark_e, 0.0))
            # Charge saturation happens in the well. Collected charge cannot be
            # negative, so this clip is physical.
            np.clip(collected_e, 0.0, t.full_well_e, out=collected_e)

            # DSNU is added after the well, not before. It originates in
            # per-pixel reset and source-follower offsets, which sit downstream
            # of charge collection, so it is signed and is not clipped at zero.
            # Clipping it here would truncate half of a zero-mean distribution
            # and make the injected DSNU unrecoverable by construction.
            signal_e = collected_e + self.dsnu_map

            dn = t.offset_dn + t.gain_dn_per_e * signal_e
            dn += rng.normal(0.0, t.read_noise_dn, size=dn.shape)
            np.clip(np.rint(dn), 0, t.dn_max, out=dn)
            out[i] = dn.astype(np.uint16)
        return out

    def dark_frames(self, n: int, exposure_s: float) -> NDArray[np.uint16]:
        """``n`` frames with the lamp off."""
        return self.frames(n, exposure_s, photon_rate_e_per_s=0.0)

    # ---- introspection for tests ---------------------------------------

    def expected_mean_dn(self, exposure_s: float, photon_rate_e_per_s: float) -> float:
        """Analytic mean DN, ignoring clipping. Used to place sweep points."""
        t = self.truth
        mean_e = (
            photon_rate_e_per_s
            * exposure_s
            * float(np.mean(self.illumination_map * self.class_gain_map))
            + t.dark_current_e_per_s * exposure_s
        )
        return t.offset_dn + t.gain_dn_per_e * min(mean_e, t.full_well_e)

    def photon_rate_for_fraction(self, fraction: float, exposure_s: float) -> float:
        """Photoelectron rate that fills ``fraction`` of the well in ``exposure_s``."""
        t = self.truth
        target_e = fraction * t.full_well_effective_e
        mean_response = float(np.mean(self.illumination_map * self.class_gain_map))
        return target_e / (exposure_s * mean_response)


class SyntheticCamera:
    """A ``qsensors.CameraBase``-shaped façade over :class:`SyntheticSensor`.

    Lets the acquisition blocks run end to end with no hardware. It is
    deliberately duck-typed rather than a subclass so that :mod:`camchar` does
    not require ``qsensors`` to be installed for its own test suite.
    """

    def __init__(
        self,
        truth: SensorTruth | None = None,
        pixel_classes: PixelClassMap | None = None,
        illumination_e_per_s: float = 0.0,
    ) -> None:
        self.sensor = SyntheticSensor(truth, pixel_classes)
        self.illumination_e_per_s = illumination_e_per_s
        self._exposure_us = 10_000
        self._gain_db = 0.0
        self._temperature_c = 38.0

    # --- identity ---
    @classmethod
    def driver_name(cls) -> str:
        return "synthetic"

    @classmethod
    def sensor_type(cls) -> str:
        return "camera"

    def get_model(self) -> str:
        return "SyntheticCMOS"

    def get_serial_number(self) -> str:
        return f"SYN-{self.sensor.truth.seed}"

    def is_connected(self) -> bool:
        return True

    def close(self) -> None:
        return None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --- required CameraBase surface ---
    def get_resolution(self) -> tuple[int, int]:
        return (self.sensor.truth.width, self.sensor.truth.height)

    def get_bit_depth(self) -> int:
        return self.sensor.truth.bit_depth

    def get_exposure_us(self) -> int:
        return self._exposure_us

    def set_exposure_us(self, time_us: int) -> None:
        low, high = self.get_exposure_limits()
        self._exposure_us = int(min(max(time_us, low), high))

    def get_exposure_limits(self) -> tuple[int, int]:
        return (20, 10_000_000)

    def get_gain(self) -> float:
        return self._gain_db

    def set_gain(self, gain: float) -> None:
        low, high = self.get_gain_limits()
        self._gain_db = float(min(max(gain, low), high))

    def get_gain_limits(self) -> tuple[float, float]:
        return (0.0, 24.0)

    def get_frame(self) -> NDArray[np.uint16]:
        """One frame at the current settings.

        Analog gain scales both the conversion factor and the electron-referred
        full well, which is why raising gain costs dynamic range -- the
        behaviour Block F measures.
        """
        exposure_s = self._exposure_us / 1e6
        linear_gain = 10.0 ** (self._gain_db / 20.0)
        base = self.sensor.truth
        scaled = SensorTruth(**{**base.__dict__, "gain_dn_per_e": base.gain_dn_per_e * linear_gain})
        # Swap the gain in place rather than rebuilding fixed patterns, so the
        # DSNU/PRNU maps stay identical across gain settings, as on real silicon.
        previous = self.sensor.truth
        self.sensor.truth = scaled
        try:
            return self.sensor.frames(1, exposure_s, self.illumination_e_per_s)[0]
        finally:
            self.sensor.truth = previous

    # --- optional capability surface ---
    def has_temperature_readback(self) -> bool:
        return True

    def get_sensor_temperature_c(self) -> float:
        """Named to match the CameraBase contract.

        A simulator that invents its own accessor name lets a probe bug through:
        camchar once looked for get_temperature(), which the synthetic camera had
        and the Basler did not, so every synthetic test passed while real runs
        silently lost their temperature tag.
        """
        return self._temperature_c

    def has_tec(self) -> bool:
        return False

    def has_binning(self) -> bool:
        return False

    def has_roi(self) -> bool:
        return False

    def has_black_level(self) -> bool:
        return True

    def get_black_level(self) -> int:
        return int(self.sensor.truth.offset_dn)

    def set_black_level(self, level: int) -> None:
        self.sensor.truth.offset_dn = float(level)

    def has_gamma(self) -> bool:
        return False

    def get_gamma(self) -> float:
        return 1.0

    def has_polarization(self) -> bool:
        return self.sensor.pixel_classes.kind == "dofp"

    def get_polar_phase(self) -> int | None:
        return 0 if self.has_polarization() else None
