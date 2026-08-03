"""Top-level orchestration: probe, acquire, analyze, model, report.

The order of blocks is not arbitrary. Integrity gates run first because a
failure there invalidates everything after. Dark runs before photon transfer
because it needs no lamp and its frames are re-read once the gain is known.
Correction efficacy runs last because it needs both a dark and a flat to
correct with.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from camchar.acquire.b_digital import DigitalIntegrityBlock
from camchar.acquire.blocks import Block, run_blocks
from camchar.acquire.c_dark import DarkBlock
from camchar.acquire.d_ptc import PhotonTransferBlock
from camchar.acquire.e_timing import TimingBlock
from camchar.acquire.f_response import ControlResponseBlock
from camchar.acquire.g_stability import StabilityBlock
from camchar.acquire.h_spatial import SpatialBlock
from camchar.acquire.i_correction import CorrectionEfficacyBlock
from camchar.acquire.lamp import Lamp, NullLamp
from camchar.core import capability
from camchar.core.run import BenchConfig, CharacterizationRun, RunConfig
from camchar.core.uncertainty import Estimate
from camchar.model.camera_model import CameraModel, counterfactuals


def default_blocks(
    lamp: Lamp,
    config: RunConfig,
    pixel_pitch_um: float | None = None,
    edge_frame: Path | str | None = None,
) -> list[Block]:
    """Blocks for a run, in dependency order.

    Order is not arbitrary: the integrity gate runs first because a failure
    there invalidates everything after; the dark block runs before photon
    transfer because it needs no lamp and its stored frames are re-read once the
    gain is known; the spatial and correction blocks run last because they
    consume flats the earlier blocks produced.
    """
    blocks: list[Block] = [
        DigitalIntegrityBlock(lamp=lamp),
        DarkBlock(lamp=lamp),
        PhotonTransferBlock(lamp=lamp),
    ]
    if config.profile != "quick":
        blocks.extend(
            [
                TimingBlock(),
                ControlResponseBlock(lamp=lamp),
                StabilityBlock(lamp=lamp),
                SpatialBlock(pixel_pitch_um=pixel_pitch_um, edge_frame=edge_frame),
                CorrectionEfficacyBlock(lamp=lamp),
            ]
        )
    else:
        blocks.append(SpatialBlock(pixel_pitch_um=pixel_pitch_um, edge_frame=edge_frame))
    return blocks


def replay(
    directory: Path | str,
    pixel_pitch_um: float | None = None,
    edge_frame: Path | str | None = None,
    note: str = "",
) -> CharacterizationRun:
    """Re-derive a stored run's metrics from its raw frames.

    The reason to keep every raw frame is to be able to answer a question the
    run did not ask, and the commonest such question is "what would this say
    with the estimator fixed?". Three estimators were corrected on 2026-08-03
    -- illumination uniformity, the saturation guard, and the bench darkness
    check -- and the two runs already on disk had been derived by the broken
    ones. Their frames were never in doubt.

    This works because every block splits ``acquire``, which touches the
    camera, from ``analyze``, which touches only stored frames, and because
    every metric is emitted from ``analyze``. Replay re-runs the second half.
    It deliberately takes no camera: a replay able to touch the bench could
    change the thing it is re-deriving.

    Blocks that were skipped during acquisition stay skipped -- there are no
    frames for them, and inventing a reason to run them now would produce a
    metric with no measurement behind it.
    """
    run = CharacterizationRun.reopen(Path(directory))

    acquired = set(run.blocks_run)
    candidates = default_blocks(
        NullLamp(), run.config, pixel_pitch_um, edge_frame
    )
    replayed: list[str] = []
    for block in candidates:
        if block.name not in acquired:
            continue
        try:
            block.analyze(run)
            replayed.append(block.name)
        except Exception as exc:
            run.log(
                "replay could not re-derive a block",
                block=block.name,
                reason=f"{type(exc).__name__}: {exc}",
            )

    # Blocks that were acquired but whose analysis no longer runs would
    # otherwise vanish from blocks_run without explanation.
    for name in acquired:
        if name not in replayed:
            run.blocks_skipped.setdefault(
                name, "acquired, but could not be re-derived on replay"
            )
    run.blocks_run = [name for name in run.blocks_run if name in replayed]

    build_derived_views(run)
    run.record_replay(note)
    run.save()

    # Re-render immediately. Leaving the old report beside the new metrics is
    # the failure mode this whole function exists to correct, one directory
    # further along: an artifact that looks current and is not.
    from camchar.report.render import write_report

    write_report(CharacterizationRun.load_results(run.directory))
    return run


def characterize(
    camera: Any,
    bench: BenchConfig | None = None,
    config: RunConfig | None = None,
    lamp: Lamp | None = None,
    root: Path | str = "runs",
    blocks: list[Block] | None = None,
    pixel_pitch_um: float | None = None,
    edge_frame: Path | str | None = None,
) -> CharacterizationRun:
    """Run a full characterization and return the completed run."""
    config = config or RunConfig()
    bench = bench or BenchConfig()
    lamp = lamp or NullLamp()

    restore = _select_deepest_format(camera, config)
    # Do not relight after measuring the pedestal: block B is next and wants
    # the source covered anyway. Every lamp request is someone walking to the
    # bench and moving a cover, and handling is what knocks a carefully aimed
    # field out of alignment. Relighting here cost two of the run's six
    # interventions -- an `on` nobody needed, and the `off` that undid it.
    black_level = ensure_black_level_headroom(camera, lamp, restore_lamp=False)
    capabilities = capability.probe(camera)
    run = CharacterizationRun(Path(root), capabilities, bench, config)
    if restore:
        run.log("switched pixel format for the run", **restore)
    if black_level:
        run.log(
            "raised black level so the dark noise distribution is not clipped",
            **black_level,
        )

    for note in capabilities.notes:
        run.log("capability warning", note=note)
    for warning in bench.warnings():
        run.log("bench warning", note=warning)

    try:
        run_blocks(
            blocks or default_blocks(lamp, config, pixel_pitch_um, edge_frame),
            camera,
            run,
        )
    finally:
        # Restore the camera *before* saving, so the manifest records that it
        # happened. Saving first left the run with no evidence the camera had
        # been put back the way it was found.
        if black_level:
            _restore_black_level(camera, black_level["previous"], run)
        if restore:
            _restore_format(camera, restore["previous"], run)
        build_derived_views(run)
        run.save()
    return run


def _select_deepest_format(camera: Any, config: RunConfig) -> dict[str, Any] | None:
    """Switch the camera to its deepest unpacked mono format for the run.

    Cameras commonly sit in 8-bit by default because that is what preview
    wants. Characterizing there is close to pointless: on the acA1920 the read
    noise is a fraction of one 8-bit code, so the ADC cannot resolve the noise
    it is supposed to be measuring, and dynamic range describes the converter
    rather than the sensor.

    The change is recorded and reverted afterwards, because leaving a camera in
    a different state than it was found in is how the *next* measurement gets a
    surprise.
    """
    if not getattr(config, "prefer_max_bit_depth", True):
        return None
    getter = getattr(camera, "get_pixel_format", None)
    setter = getattr(camera, "set_pixel_format", None)
    lister = getattr(camera, "get_available_pixel_formats", None)
    if not (getter and setter and lister):
        return None

    try:
        available = list(lister())
        current = str(getter())
        best, bits = capability.deepest_mono_format(available)
        if not best or best == current:
            return None
        setter(best)
        return {"previous": current, "selected": best, "bits": bits}
    except Exception:
        return None


def ensure_black_level_headroom(
    camera: Any, lamp: Lamp, target_sigmas: float = 8.0, restore_lamp: bool = True
) -> dict[str, Any] | None:
    """Raise the black level until the dark noise distribution is not clipped.

    Cameras ship with the black level at or near zero because it looks good in
    a preview: the background is properly black. For a measurement it is
    ruinous. With no pedestal the lower half of the noise distribution is
    truncated at zero, and the measured read noise collapses toward zero -- on
    the acA1920 as delivered, 100% of dark pixels read exactly 0 and the
    apparent read noise was 0.003 counts.

    The block B gate catches this and refuses to continue. Refusing is right,
    but the fix is mechanical, so it is applied here first: raise the pedestal
    until the mean sits several sigma clear of the floor. The original value is
    returned so it can be restored.
    """
    getter = getattr(camera, "get_black_level", None)
    setter = getattr(camera, "set_black_level", None)
    if not (getter and setter):
        return None

    try:
        original = float(getter())
        limits = getattr(camera, "get_black_level_limits", lambda: (0.0, 0.0))()
        ceiling = float(limits[1]) if limits and limits[1] else 0.0
        if ceiling <= 0:
            return None

        lamp.off()
        for level in _black_level_candidates(original, ceiling):
            setter(level)
            frames = np.stack([np.asarray(camera.get_frame()) for _ in range(8)])
            values = frames.astype(np.float64)
            mean, sigma = float(values.mean()), float(values.std())
            at_floor = float((frames == 0).mean())
            if at_floor < 1e-5 and (sigma <= 0 or mean / sigma >= target_sigmas):
                if restore_lamp:
                    lamp.on()
                if level == original:
                    return None
                return {
                    "previous": original,
                    "selected": level,
                    "pedestal_dn": round(mean, 2),
                    "headroom_sigmas": round(mean / sigma, 1) if sigma > 0 else None,
                }
        setter(original)
        if restore_lamp:
            lamp.on()
        return None
    except Exception:
        return None


def _black_level_candidates(original: float, ceiling: float) -> list[float]:
    """Try the current setting first, then increasing pedestals up to the limit."""
    steps = [original]
    fraction = 0.25
    while fraction <= 1.0:
        candidate = round(ceiling * fraction, 3)
        if candidate > original:
            steps.append(candidate)
        fraction += 0.25
    return steps


def _restore_format(camera: Any, previous: str, run: CharacterizationRun) -> None:
    try:
        camera.set_pixel_format(previous)
        run.log("restored pixel format", pixel_format=previous)
    except Exception as exc:
        run.log("could not restore pixel format", previous=previous, error=str(exc))


def _restore_black_level(camera: Any, previous: float, run: CharacterizationRun) -> None:
    """Leave the camera as it was found; the next user did not ask for our pedestal."""
    try:
        camera.set_black_level(previous)
        run.log("restored black level", black_level=previous)
    except Exception as exc:
        run.log("could not restore black level", previous=previous, error=str(exc))


def build_derived_views(run: CharacterizationRun) -> None:
    """Compose measured metrics into the model and the reasoning views.

    Everything here is derivation, not measurement: if the underlying metrics
    are missing the views are omitted with a reason rather than invented.
    """
    required = ("read_noise_e", "full_well_e", "system_gain_dn_per_e")
    missing = [
        name
        for name in required
        if name not in run.metrics or not run.metrics[name].is_measured
    ]
    if missing:
        run.add_metrics(
            {
                "operating_summary": Estimate.not_measured(
                    "",
                    "the noise model needs "
                    + ", ".join(missing)
                    + "; run the photon-transfer block with a switchable lamp",
                )
            }
        )
        return

    def value(name: str, default: float = 0.0) -> float:
        estimate = run.metrics.get(name)
        return float(estimate.value) if estimate is not None and estimate.is_measured else default

    model = CameraModel(
        read_noise_e=value("read_noise_e", 1.0),
        full_well_e=value("full_well_e", 1.0),
        dark_current_e_per_s=value("dark_current_e_per_s", 0.0),
        prnu_fraction=value("prnu_pct") / 100.0,
        dsnu_e=value("dsnu_e", 0.0),
        system_gain_dn_per_e=value("system_gain_dn_per_e", 1.0),
        bit_depth=run.capabilities.bit_depth,
        temperature_c=value("sensor_temperature_c", float("nan")) or None,
    )
    run.model = model  # type: ignore[attr-defined]

    reference_exposure_s = _reference_exposure(run)
    run.add_metrics(model.crossovers(reference_exposure_s))
    run.add_figure("headline", model.headline_sentence(reference_exposure_s))
    run.add_figure("reference_exposure_s", reference_exposure_s)
    run.add_figure("model", _model_dict(model))

    _add_noise_budget(run, model, reference_exposure_s)
    _add_regime_map(run, model)
    _add_counterfactuals(run, model, reference_exposure_s)
    _add_headroom(run, model)


def _reference_exposure(run: CharacterizationRun) -> float:
    """Exposure the reasoning views are drawn at: the sweep's half-saturation rung."""
    exposures = run.figures.get("ptc_exposures_us")
    half_index = run.figures.get("ptc_half_index")
    if exposures and half_index is not None and half_index < len(exposures):
        return float(exposures[int(half_index)]) / 1e6
    return 0.01


def _model_dict(model: CameraModel) -> dict[str, Any]:
    return {
        "read_noise_e": model.read_noise_e,
        "full_well_e": model.full_well_e,
        "dark_current_e_per_s": model.dark_current_e_per_s,
        "prnu_fraction": model.prnu_fraction,
        "dsnu_e": model.dsnu_e,
        "system_gain_dn_per_e": model.system_gain_dn_per_e,
        "bit_depth": model.bit_depth,
    }


def _add_noise_budget(run: CharacterizationRun, model: CameraModel, exposure_s: float) -> None:
    """Each noise term against signal level -- the stacked decomposition."""
    signal = np.logspace(0, np.log10(max(model.full_well_e, 10.0)), 120)
    components = model.noise_components_e(signal, exposure_s)
    run.add_figure(
        "noise_budget",
        {
            "signal_e": signal.tolist(),
            "components": {k: np.asarray(v).tolist() for k, v in components.items()},
            "total": model.total_noise_e(signal, exposure_s).tolist(),
            "snr": model.snr(signal, exposure_s).tolist(),
            "snr_shot_limited": np.sqrt(signal).tolist(),
            "snr_flat_fielded": model.snr_after_flat_field(
                signal, exposure_s, residual_prnu=model.prnu_fraction * 0.1
            ).tolist(),
            "exposure_s": exposure_s,
        },
    )


def _add_regime_map(run: CharacterizationRun, model: CameraModel) -> None:
    exposures = np.logspace(-5, 1, 48)
    rates = np.logspace(1, 9, 48)
    result = model.regime_map(exposures, rates)
    run.add_figure(
        "regime_map",
        {
            "exposures_s": result["exposures_s"].tolist(),
            "photon_rates_e_per_s": result["photon_rates_e_per_s"].tolist(),
            "regime_index": result["regime_index"].tolist(),
            "regime_names": [str(n) for n in result["regime_names"]],
            "snr": np.where(np.isfinite(result["snr"]), result["snr"], 0.0).tolist(),
        },
    )


def _add_counterfactuals(
    run: CharacterizationRun, model: CameraModel, exposure_s: float
) -> None:
    """Dashed what-if curves. Not ranked, not recommended -- just drawn."""
    signal = np.logspace(0, np.log10(max(model.full_well_e, 10.0)), 120)
    baseline = model.snr(signal, exposure_s)
    variants = []
    for variant in counterfactuals(model):
        snr = variant.model.snr(signal, exposure_s)
        ratio = np.where(baseline > 0, snr / baseline, np.nan)
        variants.append(
            {
                "name": variant.name,
                "description": variant.description,
                "snr": snr.tolist(),
                "gain_ratio": np.where(np.isfinite(ratio), ratio, 1.0).tolist(),
                "max_gain": float(np.nanmax(ratio)) if np.any(np.isfinite(ratio)) else 1.0,
                "signal_at_max_gain_e": float(signal[int(np.nanargmax(ratio))])
                if np.any(np.isfinite(ratio))
                else float("nan"),
            }
        )
    run.add_figure(
        "counterfactuals",
        {"signal_e": signal.tolist(), "baseline_snr": baseline.tolist(), "variants": variants},
    )


def _add_headroom(run: CharacterizationRun, model: CameraModel) -> None:
    """Where the camera has slack and where it is pinned."""
    dn_max = (1 << model.bit_depth) - 1
    saturation_dn = run.metrics.get("saturation_dn")
    used_dn = saturation_dn.value if saturation_dn is not None and saturation_dn.is_measured else 0.0

    bars = [
        {
            "name": "ADC codes used",
            "value": 100.0 * used_dn / dn_max,
            "unit": "%",
            "note": (
                f"the signal spans {used_dn:.0f} of {dn_max} available codes. "
                "Unused codes are resolution paid for and not collected"
            ),
        },
        {
            "name": "electrons per ADC code",
            "value": 1.0 / model.system_gain_dn_per_e if model.system_gain_dn_per_e else float("nan"),
            "unit": "e-/DN",
            "note": (
                "below 1 the ADC resolves individual electrons and quantization "
                "is irrelevant; far above 1 the converter is coarser than the "
                "noise and is discarding information"
            ),
        },
        {
            "name": "read noise in codes",
            "value": model.read_noise_e * model.system_gain_dn_per_e,
            "unit": "DN",
            "note": (
                "should exceed about 1 DN. Below that the ADC cannot resolve the "
                "noise, and measured read noise becomes a lower bound"
            ),
        },
        {
            "name": "shot-limited share of range",
            "value": run.metrics.get(
                "shot_limited_fraction", Estimate.exact(float("nan"), "%")
            ).value,
            "unit": "%",
            "note": "the part of the dynamic range limited by physics, not hardware",
        },
    ]
    run.add_figure("headroom", bars)
