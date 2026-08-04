"""Probe a camera for what can actually be measured on it.

The tool drives whatever ``qsensors`` hands it. Rather than special-casing
drivers, it asks each camera what it supports and records the answer. Anything
unsupported becomes a ``NOT MEASURED`` row naming the missing capability --
never a silently absent metric, because a report with a hole in it reads as a
report with nothing wrong.

Probing is duck-typed on purpose: the synthetic camera used for testing is not
a ``qsensors.CameraBase`` subclass, and requiring it to be would make the whole
suite depend on hardware libraries.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from camchar.core.pixel_classes import PixelClassMap


def _call(camera: Any, name: str, default: Any = None) -> Any:
    """Call ``camera.name()`` if it exists and does not raise."""
    method = getattr(camera, name, None)
    if method is None:
        return default
    try:
        return method()
    except Exception:
        return default


@dataclass
class Capabilities:
    """What this camera can do, and therefore what the run will measure."""

    driver: str = "unknown"
    model: str = "unknown"
    serial: str = "unknown"
    width: int = 0
    height: int = 0
    bit_depth: int = 8
    exposure_limits_us: tuple[int, int] = (0, 0)
    gain_limits: tuple[float, float] = (0.0, 0.0)
    #: The gain the run actually used. Recorded because the limits alone do
    #: not identify a measurement: K, read noise and full well all move with
    #: gain, so two runs at different settings are indistinguishable in a
    #: manifest that stores only the range. ``None`` when the camera exposes
    #: no gain control.
    gain: float | None = None

    pixel_format: str | None = None
    available_pixel_formats: tuple[str, ...] = ()

    has_temperature: bool = False
    has_tec: bool = False
    has_binning: bool = False
    has_roi: bool = False
    has_black_level: bool = False
    has_gamma: bool = False
    has_test_pattern: bool = False
    has_trigger: bool = False
    has_chunk_timestamps: bool = False
    is_polarization: bool = False
    polar_phase: int | None = None
    bayer_pattern: str | None = None

    notes: list[str] = field(default_factory=list)

    @property
    def pixel_classes(self) -> PixelClassMap:
        return PixelClassMap.for_camera(
            is_polarization=self.is_polarization,
            polar_phase=self.polar_phase,
            bayer_pattern=self.bayer_pattern,
        )

    @property
    def n_pixels(self) -> int:
        return self.width * self.height

    def missing(self, capability: str) -> str:
        """The standard ``NOT MEASURED`` reason for an absent capability."""
        return f"this camera reports no {capability} support"

    def to_dict(self) -> dict[str, Any]:
        return {
            "driver": self.driver,
            "model": self.model,
            "serial": self.serial,
            "resolution": [self.width, self.height],
            "bit_depth": self.bit_depth,
            "pixel_format": self.pixel_format,
            "available_pixel_formats": list(self.available_pixel_formats),
            "exposure_limits_us": list(self.exposure_limits_us),
            "gain_limits": list(self.gain_limits),
            "gain": self.gain,
            "features": {
                "temperature": self.has_temperature,
                "tec": self.has_tec,
                "binning": self.has_binning,
                "roi": self.has_roi,
                "black_level": self.has_black_level,
                "gamma": self.has_gamma,
                "test_pattern": self.has_test_pattern,
                "trigger": self.has_trigger,
                "chunk_timestamps": self.has_chunk_timestamps,
                "polarization": self.is_polarization,
            },
            "pixel_classes": self.pixel_classes.describe(),
            # The two fields the pixel-class map is derived from. `describe()`
            # is a human summary and cannot be parsed back, so record these or
            # a replayed polarization run silently re-derives as mono.
            "polar_phase": self.polar_phase,
            "bayer_pattern": self.bayer_pattern,
            "notes": list(self.notes),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Capabilities:
        """Rebuild from :meth:`to_dict`, for re-deriving a stored run.

        ``pixel_classes`` is a derived property, so it is not restored from its
        description -- that is a summary, not a serialization. What is restored
        are the three fields it derives from, which is what makes a
        polarization sensor re-derive per class exactly as it did live.

        Manifests written before ``polar_phase`` and ``bayer_pattern`` were
        recorded fall back to the mosaic kind stored alongside them, so older
        runs still replay correctly.
        """
        width, height = data.get("resolution", [0, 0])
        features = data.get("features", {})
        mosaic = data.get("pixel_classes") or {}
        kind = str(mosaic.get("kind", "mono"))

        bayer = data.get("bayer_pattern")
        if bayer is None and kind == "bayer":
            bayer = "RGGB"

        return cls(
            driver=data.get("driver", "unknown"),
            model=data.get("model", "unknown"),
            serial=data.get("serial", "unknown"),
            width=int(width),
            height=int(height),
            bit_depth=int(data.get("bit_depth", 8)),
            exposure_limits_us=tuple(data.get("exposure_limits_us", (0, 0))),
            gain_limits=tuple(data.get("gain_limits", (0.0, 0.0))),
            gain=data.get("gain"),
            pixel_format=data.get("pixel_format"),
            available_pixel_formats=tuple(data.get("available_pixel_formats", ())),
            has_temperature=bool(features.get("temperature", False)),
            has_tec=bool(features.get("tec", False)),
            has_binning=bool(features.get("binning", False)),
            has_roi=bool(features.get("roi", False)),
            has_black_level=bool(features.get("black_level", False)),
            has_gamma=bool(features.get("gamma", False)),
            has_test_pattern=bool(features.get("test_pattern", False)),
            has_trigger=bool(features.get("trigger", False)),
            has_chunk_timestamps=bool(features.get("chunk_timestamps", False)),
            is_polarization=bool(
                features.get("polarization", False) or kind == "dofp"
            ),
            polar_phase=data.get("polar_phase"),
            bayer_pattern=bayer,
            notes=list(data.get("notes", ())),
        )


def probe(camera: Any) -> Capabilities:
    """Interrogate a camera object for everything the run needs to know."""
    resolution = _call(camera, "get_resolution", (0, 0)) or (0, 0)
    exposure_limits = _call(camera, "get_exposure_limits", (0, 0)) or (0, 0)
    gain_limits = _call(camera, "get_gain_limits", (0.0, 0.0)) or (0.0, 0.0)

    driver = "unknown"
    driver_name = getattr(camera, "driver_name", None)
    if callable(driver_name):
        try:
            driver = str(driver_name())
        except Exception:
            driver = type(camera).__name__

    capabilities = Capabilities(
        driver=driver,
        model=str(_call(camera, "get_model", "unknown")),
        serial=str(_call(camera, "get_serial_number", "unknown")),
        width=int(resolution[0]),
        height=int(resolution[1]),
        bit_depth=int(_call(camera, "get_bit_depth", 8) or 8),
        exposure_limits_us=(int(exposure_limits[0]), int(exposure_limits[1])),
        gain_limits=(float(gain_limits[0]), float(gain_limits[1])),
        gain=_call(camera, "get_gain", None),
        # Verified by actually reading, not by asking: a driver that advertises
        # a capability and then returns None would make the dark-current metric
        # claim a temperature tag it never got.
        has_temperature=_temperature_readable(camera),
        has_tec=bool(_call(camera, "has_tec", False)),
        has_binning=bool(_call(camera, "has_binning", False)),
        has_roi=bool(_call(camera, "has_roi", False)),
        has_black_level=bool(_call(camera, "has_black_level", False)),
        has_gamma=bool(_call(camera, "has_gamma", False)),
        has_trigger=bool(_call(camera, "has_trigger", False)),
        is_polarization=bool(_call(camera, "has_polarization", False)),
        polar_phase=_call(camera, "get_polar_phase", None),
    )

    patterns = _call(camera, "get_test_patterns", None)
    capabilities.has_test_pattern = bool(patterns)

    formats = _call(camera, "get_available_pixel_formats", None) or ()
    capabilities.available_pixel_formats = tuple(str(f) for f in formats)
    capabilities.pixel_format = _call(camera, "get_pixel_format", None)

    chunks = _call(camera, "get_available_chunks", None)
    capabilities.has_chunk_timestamps = bool(chunks) and any(
        "timestamp" in str(c).lower() for c in chunks
    )

    _record_configuration_warnings(camera, capabilities)
    return capabilities


def _temperature_readable(camera: Any) -> bool:
    """Whether a temperature can actually be read, not merely advertised."""
    if not _call(camera, "has_temperature_readback", False):
        return False
    return read_temperature(camera) is not None


#: Temperature accessors, most specific first. ``get_sensor_temperature_c`` is
#: the CameraBase contract for an uncooled sensor's readback; the others are
#: fallbacks for cooled cameras and for drivers using their own naming.
TEMPERATURE_METHODS = (
    "get_sensor_temperature_c",
    "get_tec_temperature",
    "get_temperature",
)


def read_temperature(camera: Any) -> float | None:
    """Sensor temperature in Celsius, or None if this camera has none.

    One place, so the probe and the acquisition blocks can never disagree about
    which method to call -- they did once, and the result was every dark-current
    figure silently losing its temperature tag.
    """
    for method in TEMPERATURE_METHODS:
        value = _call(camera, method, None)
        if value is not None:
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
    return None


#: Bit depth implied by common GenICam pixel-format names.
_FORMAT_BITS = {"mono8": 8, "mono10": 10, "mono12": 12, "mono14": 14, "mono16": 16}


def deepest_mono_format(formats: Sequence[str]) -> tuple[str | None, int]:
    """The unpacked mono format with the most bits, and how many.

    Packed variants (``Mono12p``) are skipped: they carry the same information
    but need bit-level unpacking, and an unpacking bug would show up as a
    plausible-looking noise measurement rather than as an error.
    """
    best, best_bits = None, 0
    for name in formats:
        key = str(name).lower()
        if key.endswith("p"):
            continue
        bits = _FORMAT_BITS.get(key)
        if bits and bits > best_bits:
            best, best_bits = str(name), bits
    return best, best_bits


def _record_configuration_warnings(camera: Any, capabilities: Capabilities) -> None:
    """Flag settings that would invalidate the measurement before it starts.

    A gamma curve or an active LUT makes the response non-linear, which breaks
    the photon-transfer assumption that variance is proportional to mean. The
    run must not proceed silently in that state.
    """
    if capabilities.has_gamma:
        gamma = _call(camera, "get_gamma", 1.0)
        if gamma is not None and abs(float(gamma) - 1.0) > 1e-6:
            capabilities.notes.append(
                f"gamma is {gamma}, not 1.0. The response is non-linear, so the "
                "photon-transfer analysis is invalid until it is reset"
            )

    lut_enabled = _call(camera, "is_lut_enabled", None)
    if lut_enabled:
        capabilities.notes.append(
            "a lookup table is active. It remaps output values, so measured "
            "gain, linearity and noise would describe the LUT rather than the "
            "sensor"
        )

    binning = _call(camera, "get_binning", (1, 1))
    if binning and tuple(binning) != (1, 1):
        capabilities.notes.append(
            f"binning is {binning[0]}x{binning[1]}. Results describe the binned "
            "super-pixel, not the native one"
        )

    best_format, best_bits = deepest_mono_format(capabilities.available_pixel_formats)
    if best_format and best_bits > capabilities.bit_depth:
        capabilities.notes.append(
            f"the camera is delivering {capabilities.pixel_format} "
            f"({capabilities.bit_depth}-bit) but supports {best_format} "
            f"({best_bits}-bit). Characterizing at the shallower depth throws away "
            f"{best_bits - capabilities.bit_depth} bits: read noise may fall below "
            "one quantization step and become unmeasurable, and dynamic range is "
            "capped by the converter rather than by the sensor"
        )

    if capabilities.is_polarization and capabilities.polar_phase is None:
        capabilities.notes.append(
            "camera reports a polarization sensor but no polar phase. The "
            "micro-polarizer lattice origin is unknown, so pixel classes may be "
            "misassigned; verify against the driver before trusting per-class "
            "figures"
        )


def required_but_missing(capabilities: Capabilities, needed: list[str]) -> list[str]:
    """Which of ``needed`` capability flags this camera lacks."""
    return [name for name in needed if not getattr(capabilities, name, False)]
