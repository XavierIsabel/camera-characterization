"""Acquisition blocks: the unit of camera time.

A block owns one coherent set of exposures and the metrics derived from them.
Grouping by acquisition rather than by metric matters because camera time
dominates a run: the photon-transfer sweep produces gain, full well, dynamic
range, SNR, linearity *and* PRNU from a single pass, and splitting those into
separate blocks would mean sweeping the exposure range six times.

Every block separates two phases:

* :meth:`Block.acquire` talks to the camera and writes frames to disk.
* :meth:`Block.analyze` reads those frames back and produces metrics.

Nothing in ``analyze`` may touch the camera. That is what makes a whole report
regenerable from stored raw data with better estimators later.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from camchar.core.capability import Capabilities
from camchar.core.run import CharacterizationRun


@dataclass(frozen=True)
class Applicability:
    """Whether a block can run here, and why not if it cannot."""

    ok: bool
    reason: str = ""

    @classmethod
    def yes(cls) -> Applicability:
        return cls(True)

    @classmethod
    def no(cls, reason: str) -> Applicability:
        return cls(False, reason)


class Block(ABC):
    """One acquisition + analysis stage."""

    #: Short identifier used for the raw-data subdirectory and the report.
    name: str = "block"
    #: Human-readable title.
    title: str = ""
    #: Capability tier: 0 dark-only, 1 needs a stable lamp, 2 calibrated
    #: irradiance, 3 monochromator or focused source.
    tier: int = 0
    #: A failing block at this level stops the run.
    fatal_on_failure: bool = False

    def applicable(self, capabilities: Capabilities) -> Applicability:
        """Whether this camera supports what the block needs. Default: yes."""
        return Applicability.yes()

    @abstractmethod
    def acquire(self, camera: Any, run: CharacterizationRun) -> None:
        """Talk to the camera; write frames via ``run.save_frames``."""

    @abstractmethod
    def analyze(self, run: CharacterizationRun) -> None:
        """Derive metrics from stored frames. Must not touch the camera."""

    # ---- helpers available to subclasses -------------------------------

    @staticmethod
    def grab(camera: Any, n: int, settle_frames: int = 1) -> Any:
        """Capture ``n`` frames, discarding ``settle_frames`` first.

        The discard is not superstition: most drivers return whatever is
        already in the ring buffer for the first frame after a settings change,
        so frame zero is often still at the *previous* exposure. Silently
        including it puts a wrong-exposure frame into a variance calculation.
        """
        import numpy as np

        for _ in range(settle_frames):
            camera.get_frame()
        frames = [np.asarray(camera.get_frame()) for _ in range(n)]
        return np.stack(frames)

    @staticmethod
    def set_exposure(camera: Any, exposure_us: int) -> int:
        """Set exposure and return what the camera actually accepted.

        Cameras quantize exposure to their internal timebase and clamp to their
        limits. Using the requested value rather than the accepted one puts a
        systematic error straight into the linearity and dark-current fits.
        """
        camera.set_exposure_us(int(exposure_us))
        return int(camera.get_exposure_us())

    @staticmethod
    def temperature(camera: Any) -> float | None:
        for method in ("get_temperature", "get_tec_temperature"):
            fn = getattr(camera, method, None)
            if fn is None:
                continue
            try:
                value = fn()
                if value is not None:
                    return float(value)
            except Exception:
                continue
        return None


def run_blocks(
    blocks: list[Block],
    camera: Any,
    run: CharacterizationRun,
    prompt=None,
) -> None:
    """Execute blocks in order, honouring applicability and fatal failures.

    ``prompt`` is called as ``prompt(message)`` when a block needs the bench
    changed -- covering the lamp, uncovering it. Without one, blocks requiring
    intervention are skipped rather than silently acquiring the wrong thing.
    """
    for block in blocks:
        verdict = block.applicable(run.capabilities)
        if not verdict.ok:
            run.skip_block(block.name, verdict.reason)
            continue

        started = time.monotonic()
        try:
            run.log(f"acquiring {block.name}", title=block.title, tier=block.tier)
            block.acquire(camera, run)
            block.analyze(run)
            run.blocks_run.append(block.name)
            run.log(
                f"completed {block.name}",
                seconds=round(time.monotonic() - started, 1),
            )
        except BlockAborted as exc:
            run.skip_block(block.name, str(exc))
            if block.fatal_on_failure:
                run.log("run stopped by a fatal block", block=block.name, reason=str(exc))
                raise
        except Exception as exc:
            run.skip_block(block.name, f"{type(exc).__name__}: {exc}")
            if block.fatal_on_failure:
                raise


class BlockAborted(RuntimeError):
    """Raised by a block that cannot proceed, with the reason for the report."""
