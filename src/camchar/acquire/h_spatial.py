"""Block H: spatial and optical behaviour. The imaging-role block.

Field uniformity comes free from the flat fields the other blocks already
acquired. Resolution does not: MTF needs a slanted-edge target physically in
front of the camera, which is an intervention no software can arrange. So this
block measures what it can from stored frames and reports the rest as
NOT MEASURED with the rig named, rather than omitting it.

The Nyquist limit is computed regardless, from pixel pitch alone. It is the
yardstick that makes any MTF number meaningful: without it, "MTF50 at 0.25
cycles per pixel" is a number with no scale attached.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from camchar.acquire.blocks import Block
from camchar.core.run import CharacterizationRun
from camchar.core.uncertainty import Estimate
from camchar.metrics import defects, mtf
from camchar.metrics.common import fit_low_order_surface
from camchar.metrics.dsnu_prnu import LAMP_PROFILE_ORDER
from camchar.metrics.frame_stack import FrameStack


class SpatialBlock(Block):
    name = "h_spatial"
    title = "Spatial: uniformity, resolution, defect geometry"
    tier = 1

    def __init__(
        self,
        pixel_pitch_um: float | None = None,
        edge_frame: Path | str | None = None,
    ) -> None:
        self.pixel_pitch_um = pixel_pitch_um
        #: Optional path to a stored frame of a slanted-edge target.
        self.edge_frame = Path(edge_frame) if edge_frame else None

    def acquire(self, camera: Any, run: CharacterizationRun) -> None:
        # Nothing to acquire: this block reuses the flat fields block D stored.
        # Deliberate -- re-illuminating for a second flat would cost camera time
        # and give no new information.
        return None

    def analyze(self, run: CharacterizationRun) -> None:
        self._nyquist(run)
        self._uniformity(run)
        self._defect_geometry(run)
        self._resolution(run)

    def _nyquist(self, run: CharacterizationRun) -> None:
        if not self.pixel_pitch_um:
            run.add_metrics(
                {
                    "nyquist_lp_mm": Estimate.not_measured(
                        "lp/mm",
                        "pixel pitch was not supplied; pass it so the resolution "
                        "figures have a physical scale (the acA1920-40um is 5.86 um)",
                    )
                }
            )
            return
        run.add_metrics(
            {
                "nyquist_lp_mm": Estimate.exact(
                    1000.0 / (2.0 * self.pixel_pitch_um),
                    "lp/mm",
                    note=(
                        f"a {self.pixel_pitch_um:.2f} um pixel grid cannot represent "
                        "detail finer than this, whatever the optics. Everything "
                        "above it aliases rather than resolves"
                    ),
                ),
                "pixel_pitch_um": Estimate.exact(self.pixel_pitch_um, "um"),
            }
        )

    def _uniformity(self, run: CharacterizationRun) -> None:
        try:
            lit = run.load_frames("d_ptc", "flat_half")
            dark = run.load_frames("d_ptc", "flat_half_dark")
        except FileNotFoundError:
            run.add_metrics(
                {
                    "field_uniformity_pct": Estimate.not_measured(
                        "%", "no flat field was stored; the photon-transfer block did not run"
                    )
                }
            )
            return

        signal = FrameStack(lit).mean - FrameStack(dark).mean
        surface = fit_low_order_surface(signal, LAMP_PROFILE_ORDER)
        mean = float(np.mean(surface))
        if mean <= 0:
            return
        peak_to_peak = float((np.max(surface) - np.min(surface)) / mean)

        run.add_metrics(
            {
                "field_uniformity_pct": Estimate.exact(
                    100.0 * peak_to_peak,
                    "%",
                    note=(
                        "smooth response variation across the frame. This is the "
                        "camera and the lamp together -- with a bare sensor and a "
                        "diffuse source most of it is the source, which is why the "
                        "fitted profile is shown alongside"
                    ),
                )
            }
        )

    def _defect_geometry(self, run: CharacterizationRun) -> None:
        try:
            lit = run.load_frames("d_ptc", "flat_half")
            dark = run.load_frames("c_dark", "dark_min")
        except FileNotFoundError:
            return
        dead = defects.find_dead_pixels(FrameStack(lit).mean, FrameStack(dark).mean)
        run.add_metrics(dead.summary())
        run.add_figure("defects_dead", dead.to_dict())

    def _resolution(self, run: CharacterizationRun) -> None:
        if self.edge_frame is None or not self.edge_frame.exists():
            reason = (
                "resolution needs a slanted-edge target in front of the camera: a "
                "printed black-to-white edge tilted about 5 degrees, filling part "
                "of the frame. Capture one and pass it with --edge-frame. Without "
                "it, MTF and effective resolution cannot be measured -- pixel "
                "count alone does not determine what a camera resolves"
            )
            for name in ("mtf50_cycles_per_pixel", "mtf_at_nyquist", "mtf50_lp_mm"):
                run.add_metrics({name: Estimate.not_measured("cy/px", reason)})
            return

        image = np.load(self.edge_frame) if self.edge_frame.suffix == ".npy" else None
        if image is None:
            run.add_metrics(
                {
                    "mtf50_cycles_per_pixel": Estimate.invalid(
                        "cy/px", f"cannot read an edge frame from {self.edge_frame}"
                    )
                }
            )
            return
        if image.ndim == 3:
            image = image.mean(axis=0)

        try:
            result = mtf.slanted_edge_mtf(image)
        except ValueError as exc:
            run.add_metrics(
                {
                    "mtf50_cycles_per_pixel": Estimate.invalid(
                        "cy/px", f"slanted-edge analysis failed: {exc}"
                    )
                }
            )
            return

        run.add_metrics(mtf.summarize(result, self.pixel_pitch_um))
        run.add_figure(
            "mtf",
            {
                "frequency_cycles_per_pixel": result["frequency_cycles_per_pixel"].tolist(),
                "mtf": result["mtf"].tolist(),
                "angle_deg": result["angle_deg"],
                "mtf50": result["mtf50"],
            },
        )
