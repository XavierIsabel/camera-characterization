"""The run store: raw frames on disk, metrics derived from them afterwards.

Acquisition and analysis are strictly separated. Blocks write frames and
metadata; every metric is a pure function over what was written. The whole
report can therefore be regenerated with improved estimators without touching
the camera again -- which matters because camera time is the expensive part and
because a year from now the estimators will be better than they are today.

Layout on disk::

    runs/<run_id>/
      manifest.json          identity, capabilities, bench, timing, gate results
      raw/<block>/<name>.npy  frame stacks, uncompressed
      metrics.json           derived values with uncertainties
      report.html            the rendered page
"""

from __future__ import annotations

import json
import platform
import subprocess
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from camchar.core.capability import Capabilities
from camchar.core.uncertainty import Estimate, _jsonable


@dataclass
class BenchConfig:
    """The optical bench around the camera.

    Source wavelength and bandwidth are recorded because PRNU is
    wavelength-dependent -- silicon absorbs red light deeper than green, so
    charge spreads further sideways between pixels -- and a PRNU figure without
    its colour cannot be compared with anything, including a later run of the
    same camera.
    """

    source: str = "unknown"
    wavelength_nm: float | None = None
    source_fwhm_nm: float | None = None
    diffuser: str = "unknown"
    ambient_temperature_c: float | None = None
    operator: str = ""
    notes: str = ""

    def warnings(self) -> list[str]:
        issues = []
        if self.wavelength_nm is None:
            issues.append(
                "no source wavelength recorded; PRNU cannot be compared against "
                "any other measurement"
            )
        elif self.source_fwhm_nm is not None and self.source_fwhm_nm > 50:
            issues.append(
                f"source bandwidth is {self.source_fwhm_nm:.0f} nm FWHM. Above "
                "about 50 nm the illumination is broadband, so wavelength-"
                "dependent quantities (PRNU, and QE if ever measured) describe a "
                "spectral average rather than a wavelength"
            )
        if self.ambient_temperature_c is None:
            issues.append("no ambient temperature recorded")
        return issues


@dataclass
class RunConfig:
    """Everything that decides what a run does."""

    profile: str = "full"
    ptc_levels: int = 40
    frames_per_level: int = 2
    dark_frames: int = 100
    flat_frames: int = 16
    dark_ramp_points: int = 8
    max_dark_exposure_s: float = 2.0
    stability_minutes: float = 30.0
    stability_period_s: float = 1.0
    gain_points: int = 5
    bootstrap_resamples: int = 200
    seed: int = 0
    #: Extra sweep density near saturation, where full well and dynamic range
    #: are actually determined. See the design note in section 7.
    saturation_oversampling: float = 2.0
    #: Switch the camera to its deepest unpacked mono format before measuring,
    #: and restore it afterwards. Cameras default to 8-bit for preview, where
    #: read noise can be smaller than one code and therefore unmeasurable.
    prefer_max_bit_depth: bool = True

    @classmethod
    def quick(cls) -> RunConfig:
        """Blocks B, C and D only: about 20 minutes on real hardware."""
        return cls(
            profile="quick",
            ptc_levels=24,
            dark_frames=50,
            flat_frames=12,
            dark_ramp_points=5,
            stability_minutes=0.0,
            gain_points=0,
            bootstrap_resamples=120,
        )


@dataclass
class Provenance:
    """Who, what, when, and with which code."""

    run_id: str
    started_utc: str
    host: str
    platform: str
    python: str
    camchar_version: str
    git_commit: str | None = None
    finished_utc: str | None = None

    @classmethod
    def create(cls, run_id: str) -> Provenance:
        from camchar import __version__

        return cls(
            run_id=run_id,
            started_utc=datetime.now(UTC).isoformat(timespec="seconds"),
            host=platform.node(),
            platform=platform.platform(),
            python=platform.python_version(),
            camchar_version=__version__,
            git_commit=_git_commit(),
        )


def _git_commit() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            check=False,
            text=True,
            timeout=5,
            cwd=Path(__file__).resolve().parent,
        )
        return result.stdout.strip() or None if result.returncode == 0 else None
    except Exception:
        return None


class CharacterizationRun:
    """One characterization session: its directory, frames, and results."""

    def __init__(
        self,
        root: Path,
        capabilities: Capabilities,
        bench: BenchConfig,
        config: RunConfig,
        run_id: str | None = None,
    ) -> None:
        self.config = config
        self.bench = bench
        self.capabilities = capabilities
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.run_id = run_id or f"{capabilities.model}-{capabilities.serial}-{stamp}".replace(
            "/", "_"
        ).replace(" ", "_")
        self.provenance = Provenance.create(self.run_id)
        self.directory = Path(root) / self.run_id
        self.raw_directory = self.directory / "raw"
        self.raw_directory.mkdir(parents=True, exist_ok=True)

        self.metrics: dict[str, Estimate] = {}
        self.figures: dict[str, Any] = {}
        self.gates: list[dict[str, Any]] = []
        self.events: list[dict[str, Any]] = []
        self.blocks_run: list[str] = []
        self.blocks_skipped: dict[str, str] = {}
        self._start = time.monotonic()

    # ---- raw data ------------------------------------------------------

    def save_frames(self, block: str, name: str, frames: NDArray, **meta: Any) -> Path:
        """Persist a frame stack and its metadata under ``raw/<block>/``."""
        block_dir = self.raw_directory / block
        block_dir.mkdir(parents=True, exist_ok=True)
        path = block_dir / f"{name}.npy"
        np.save(path, frames)
        if meta:
            (block_dir / f"{name}.json").write_text(
                json.dumps(_jsonable(meta), indent=2), encoding="utf-8"
            )
        return path

    def load_frames(self, block: str, name: str) -> NDArray:
        return np.load(self.raw_directory / block / f"{name}.npy")

    # ---- results -------------------------------------------------------

    def add_metrics(self, metrics: dict[str, Estimate]) -> None:
        self.metrics.update(metrics)

    def add_figure(self, name: str, payload: Any) -> None:
        self.figures[name] = payload

    def add_gate(self, gate: Any) -> None:
        self.gates.append(gate.to_dict() if hasattr(gate, "to_dict") else dict(gate))

    def log(self, message: str, **fields: Any) -> None:
        self.events.append(
            {
                "t": round(time.monotonic() - self._start, 3),
                "message": message,
                **_jsonable(fields),
            }
        )

    def skip_block(self, block: str, reason: str) -> None:
        self.blocks_skipped[block] = reason
        self.log(f"skipped block {block}", reason=reason)

    # ---- persistence ---------------------------------------------------

    def manifest(self) -> dict[str, Any]:
        return {
            "provenance": asdict(self.provenance),
            "capabilities": self.capabilities.to_dict(),
            "bench": asdict(self.bench),
            "bench_warnings": self.bench.warnings(),
            "config": asdict(self.config),
            "gates": self.gates,
            "blocks_run": self.blocks_run,
            "blocks_skipped": self.blocks_skipped,
            "events": self.events,
            # Every re-derivation of these numbers from the stored frames, with
            # the code version that produced it. Without this a replayed report
            # looks identical to the acquired one while containing different
            # numbers, which is a provenance hole rather than a convenience.
            "replays": getattr(self, "replays", []),
            "elapsed_s": round(time.monotonic() - self._start, 1),
        }

    def record_replay(self, note: str = "") -> None:
        """Note that these results were re-derived, not freshly acquired."""
        from camchar import __version__

        if not hasattr(self, "replays"):
            self.replays = []
        self.replays.append(
            {
                "at": datetime.now(UTC).isoformat(timespec="seconds"),
                "camchar_version": __version__,
                "git_commit": _git_commit(),
                "note": note,
            }
        )

    def save(self) -> Path:
        self.provenance.finished_utc = datetime.now(UTC).isoformat(
            timespec="seconds"
        )
        (self.directory / "manifest.json").write_text(
            json.dumps(self.manifest(), indent=2), encoding="utf-8"
        )
        (self.directory / "metrics.json").write_text(
            json.dumps(
                {name: est.to_dict() for name, est in sorted(self.metrics.items())},
                indent=2,
            ),
            encoding="utf-8",
        )
        (self.directory / "figures.json").write_text(
            json.dumps(_jsonable(self.figures), indent=2), encoding="utf-8"
        )
        return self.directory

    @classmethod
    def reopen(cls, directory: Path) -> CharacterizationRun:
        """Bind to a run already on disk, for re-deriving it from its frames.

        Everything the analysis half needs is restored: the capabilities it
        probed, the bench it ran on, the config it used, and the figures the
        acquisition recorded (the photon-transfer block, for one, hands its
        accepted exposures to its own analysis through them).

        Metrics and gates are deliberately *not* restored. They are exactly
        what is about to be recomputed, and carrying the old ones forward would
        let a metric that a corrected estimator no longer emits survive as a
        stale number with nothing marking it as such.

        The run identity is preserved -- same ``run_id``, same ``started_utc``.
        The acquisition happened when it happened; re-deriving it later does
        not change that, and rewriting those fields would quietly destroy the
        link between a report and the session that produced it.
        """
        directory = Path(directory)
        manifest_path = directory / "manifest.json"
        if not manifest_path.exists():
            raise FileNotFoundError(f"{directory} has no manifest.json")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        raw = directory / "raw"
        if not raw.exists() or not any(raw.rglob("*.npy")):
            raise ValueError(
                f"{directory} has no raw frames under raw/, so there is nothing "
                "to re-derive. Runs acquired under a rights mode that forbids "
                "retaining raw data cannot be replayed"
            )

        run = cls.__new__(cls)
        run.config = RunConfig(**manifest.get("config", {}))
        run.bench = BenchConfig(**manifest.get("bench", {}))
        run.capabilities = Capabilities.from_dict(manifest.get("capabilities", {}))
        run.provenance = Provenance(**manifest["provenance"])
        run.run_id = run.provenance.run_id
        run.directory = directory
        run.raw_directory = raw

        figures_path = directory / "figures.json"
        run.figures = (
            json.loads(figures_path.read_text(encoding="utf-8"))
            if figures_path.exists()
            else {}
        )
        run.metrics = {}
        run.gates = []
        run.events = list(manifest.get("events", []))
        run.blocks_run = list(manifest.get("blocks_run", []))
        run.blocks_skipped = dict(manifest.get("blocks_skipped", {}))
        run.replays = list(manifest.get("replays", []))
        run._start = time.monotonic()
        return run

    @staticmethod
    def load_results(directory: Path) -> dict[str, Any]:
        """Read back a saved run for reporting or comparison."""
        directory = Path(directory)
        return {
            "manifest": json.loads((directory / "manifest.json").read_text()),
            "metrics": json.loads((directory / "metrics.json").read_text()),
            "figures": json.loads((directory / "figures.json").read_text()),
            "directory": str(directory),
        }
