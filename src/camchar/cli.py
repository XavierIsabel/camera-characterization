"""Command line: run a characterization, re-render a report, compare two runs."""

from __future__ import annotations

import json
import math
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import typer

from camchar.acquire.lamp import FileLamp, NullLamp, PromptLamp, SyntheticLamp
from camchar.core.run import BenchConfig, CharacterizationRun, RunConfig
from camchar.report.render import write_report

app = typer.Typer(
    add_completion=False,
    help=(
        "Characterize a camera: measure its limits, show the decomposition, and "
        "leave the conclusion to you."
    ),
)


def restore_camera(
    camera: Any,
    fmt: dict[str, Any] | None,
    level: dict[str, Any] | None,
) -> None:
    """Put the camera back as it was found, in the order the hardware allows.

    Three things have to be right here, and the aim view got all three wrong.

    **Stop the stream first.** Real drivers refuse a pixel-format change while
    streaming -- qsensors raises ``Cannot change pixel_format while streaming``
    -- so a teardown that restores before stopping raises every single time.
    The aim view did exactly this, so every Ctrl-C ended in a traceback and the
    format was never restored. It went unnoticed because the exception happens
    on the way out, when the useful work is already done.

    **Keep going after a failure.** These are independent restorations; one
    failing is no reason to abandon the rest, and the camera is left in a worse
    state if we stop early.

    **Restore in reverse order of application**, so a device that couples the
    settings sees the same sequence backwards.
    """
    for restore in (
        lambda: camera.stop_streaming(),
        lambda: camera.set_black_level(level["previous"]) if level else None,
        lambda: camera.set_pixel_format(fmt["previous"]) if fmt else None,
    ):
        try:
            restore()
        except Exception:  # teardown must not mask the real error
            continue


def _bench(
    source: str,
    wavelength: float | None,
    fwhm: float | None,
    diffuser: str,
    ambient: float | None,
    operator: str,
) -> BenchConfig:
    return BenchConfig(
        source=source,
        wavelength_nm=wavelength,
        source_fwhm_nm=fwhm,
        diffuser=diffuser,
        ambient_temperature_c=ambient,
        operator=operator,
    )


@app.command()
def run(
    driver: str = typer.Option(
        "synthetic",
        help="qsensors driver name, or 'synthetic' for the built-in simulator.",
    ),
    serial: str | None = typer.Option(None, help="Pin to a specific camera serial."),
    profile: str = typer.Option("full", help="'full' (~2.5 h) or 'quick' (blocks B/C/D)."),
    root: Path = typer.Option(Path("runs"), help="Where run directories are written."),
    source: str = typer.Option("red LED, DC driven", help="Light source description."),
    wavelength: float | None = typer.Option(
        630.0, help="Source centre wavelength in nm. PRNU is wavelength-dependent."
    ),
    fwhm: float | None = typer.Option(
        20.0, help="Source spectral width (FWHM) in nm. Under 50 nm counts as narrowband."
    ),
    diffuser: str = typer.Option("unknown", help="Diffuser description."),
    ambient: float | None = typer.Option(None, help="Ambient temperature in C."),
    operator: str = typer.Option("", help="Who ran it."),
    lamp: str = typer.Option(
        "prompt",
        help=(
            "How the source is switched: 'prompt' asks you to cover it, 'none' "
            "means it cannot be switched (skips everything needing matched darks)."
        ),
    ),
    stability_minutes: float | None = typer.Option(
        None, help="Override the length of the stability/Allan block."
    ),
    pixel_pitch_um: float | None = typer.Option(
        None, help="Pixel pitch in micrometres, so resolution figures get a scale."
    ),
    edge_frame: Path | None = typer.Option(
        None, help="A .npy capture of a slanted-edge target, for the MTF measurement."
    ),
) -> None:
    """Acquire a full characterization and write the report."""
    from camchar.pipeline import characterize

    config = RunConfig.quick() if profile == "quick" else RunConfig()
    if stability_minutes is not None:
        config.stability_minutes = stability_minutes

    bench = _bench(source, wavelength, fwhm, diffuser, ambient, operator)

    typer.echo(f"Characterizing {driver} (profile: {config.profile})")
    # The camera's lifetime is pinned to this stack. qsensors hands cameras out
    # through a context manager, and letting that manager fall out of scope
    # closes the device -- the acquisition then fails partway through with the
    # driver's internal handle already torn down.
    with ExitStack() as stack:
        camera, lamp_control = _open_camera(stack, driver, serial, lamp)
        completed = characterize(
            camera,
            bench=bench,
            config=config,
            lamp=lamp_control,
            root=root,
            pixel_pitch_um=pixel_pitch_um,
            edge_frame=edge_frame,
        )

    results = CharacterizationRun.load_results(completed.directory)
    report = write_report(results)

    typer.echo(f"\nBlocks run:     {', '.join(completed.blocks_run) or 'none'}")
    for block, reason in completed.blocks_skipped.items():
        typer.echo(f"  skipped {block}: {reason}")
    headline = completed.figures.get("headline")
    if headline:
        typer.echo(f"\n{headline}")
    typer.echo(f"\nRun:    {completed.directory}")
    typer.echo(f"Report: {report}")


@app.command()
def check(
    driver: str = typer.Option("basler", help="qsensors driver name, or 'synthetic'."),
    serial: str | None = typer.Option(None, help="Pin to a specific camera serial."),
    lamp: str = typer.Option("prompt", help="'prompt' asks you to cover the source."),
    seconds: float = typer.Option(20.0, help="How long to watch the lamp for drift."),
) -> None:
    """Pre-flight the bench before committing to a full run.

    Checks that the source saturates the sensor at a workable exposure, that the
    illumination is flat enough, that the lamp is not drifting, and that covered
    really means dark. About a minute, and it catches the setup faults that would
    otherwise waste the whole acquisition.
    """
    from camchar import bench as bench_checks
    from camchar.pipeline import _select_deepest_format, ensure_black_level_headroom

    with ExitStack() as stack:
        camera, lamp_control = _open_camera(stack, driver, serial, lamp)

        # Check the bench in the same state the run will use it, or the result
        # would describe a configuration the measurement never sees.
        fmt = _select_deepest_format(camera, RunConfig())
        level = ensure_black_level_headroom(camera, lamp_control)
        try:
            if fmt:
                typer.echo(
                    f"pixel format  {fmt['previous']} -> {fmt['selected']} "
                    f"({fmt['bits']}-bit) for the measurement"
                )
            if level:
                typer.echo(
                    f"black level   {level['previous']} -> {level['selected']} "
                    f"({level['headroom_sigmas']} sigma of headroom)"
                )
            typer.echo("")
            results = bench_checks.preflight(camera, lamp_control, seconds)
        finally:
            restore_camera(camera, fmt, level)

    for result in results:
        mark = "OK  " if result.ok else "FIX "
        typer.echo(f"{mark} {result.name:<16} {result.detail}")
        if result.advice:
            for line in _wrap(result.advice):
                typer.echo(f"                      {line}")
        typer.echo("")

    if all(r.ok for r in results):
        typer.echo("Bench is ready. Run:  camchar run --driver "
                   f"{driver} --lamp {lamp} --pixel-pitch-um 5.86")
    else:
        typer.echo("Fix the items marked FIX, then re-run this check.")
        raise typer.Exit(1)


def _wrap(text: str, width: int = 74) -> list[str]:
    import textwrap

    return textwrap.wrap(text, width=width)


@app.command()
def aim(
    driver: str = typer.Option("basler", help="qsensors driver name, or 'synthetic'."),
    serial: str | None = typer.Option(None, help="Pin to a specific camera serial."),
    port: int = typer.Option(8008, help="Port for the alignment view."),
) -> None:
    """Live view for aiming the illumination, in a browser.

    Shows the illumination profile as contour bands with the measured region
    drawn on it, so aiming becomes "cover the box with the flat band". Exposure
    is adjusted automatically while you move things. Ctrl-C to stop.
    """
    from camchar import aim as aim_view
    from camchar.pipeline import _select_deepest_format, ensure_black_level_headroom

    with ExitStack() as stack:
        camera, lamp_control = _open_camera(stack, driver, serial, "none")
        fmt = _select_deepest_format(camera, RunConfig())
        level = ensure_black_level_headroom(camera, lamp_control)
        black = float(camera.get_black_level()) if level else 0.0
        try:
            typer.echo(f"Aiming view on http://localhost:{port}  (Ctrl-C to stop)")
            if fmt:
                typer.echo(f"  using {fmt['selected']} for the duration")
            aim_view.serve(camera, port=port, black_level=black)
        except KeyboardInterrupt:
            typer.echo("\nstopped")
        finally:
            # Leave the camera as it was found, exactly as a run does.
            restore_camera(camera, fmt, level)


@app.command()
def field(
    driver: str = typer.Option("basler", help="qsensors driver name, or 'synthetic'."),
    serial: str | None = typer.Option(None, help="Pin to a specific camera serial."),
) -> None:
    """Measure the illumination field once, then let go of the camera.

    A one-shot alternative to `camchar aim`. The live view holds a stream open
    for as long as you leave it running, and on a fragile USB3Vision control
    channel that eventually times out. This opens the camera, takes a few
    frames, prints the numbers and closes -- so it cannot wedge anything. Run it
    after each adjustment.
    """
    import numpy as np

    from camchar import aim as aim_view
    from camchar.pipeline import _select_deepest_format, ensure_black_level_headroom

    with ExitStack() as stack:
        camera, lamp_control = _open_camera(stack, driver, serial, "none")
        fmt = _select_deepest_format(camera, RunConfig())
        level = ensure_black_level_headroom(camera, lamp_control)
        black = float(camera.get_black_level())
        try:
            dn_max = (1 << int(camera.get_bit_depth())) - 1
            low, _high = camera.get_exposure_limits()

            # Find an exposure that does not clip, walking down from a short
            # start. Clipping would flatter the uniformity reading.
            exposure = min(max(low, 5_000), aim_view.MAX_VIEW_EXPOSURE_US)
            stats = {}
            for _ in range(12):
                camera.set_exposure_us(int(exposure))
                camera.get_frame()
                frame = np.stack([np.asarray(camera.get_frame()) for _ in range(3)])
                mean_frame = frame.mean(axis=0)
                stats = aim_view.analyze_frame(
                    mean_frame, aim_view.frame_dn_max(frame, dn_max), black
                )
                if not stats.get("lit"):
                    exposure = min(exposure * 3, aim_view.MAX_VIEW_EXPOSURE_US)
                    continue
                if stats["saturated_pct"] > 0.1:
                    exposure = max(int(exposure * 0.4), low)
                    continue
                if stats["peak_dn"] < 0.25 * dn_max:
                    exposure = min(int(exposure * 2.5), aim_view.MAX_VIEW_EXPOSURE_US)
                    continue
                break
        finally:
            if level:
                camera.set_black_level(level["previous"])
            if fmt:
                camera.set_pixel_format(fmt["previous"])

    if not stats.get("lit"):
        typer.echo("no light reaching the sensor")
        raise typer.Exit(1)

    ready = stats["ready"]
    typer.echo(f"  uniformity   {stats['uniformity_pct']:6.2f} %   (target <= 3)")
    typer.echo(f"  flat area    {stats['flat_area_pct']:6.1f} %   (of frame within tolerance)")
    typer.echo(f"  aim offset   x {stats['peak_offset_x']:+.2f}  y {stats['peak_offset_y']:+.2f}")
    typer.echo(f"  saturated    {stats['saturated_pct']:6.2f} %")
    typer.echo(f"  exposure     {exposure / 1000:6.2f} ms")
    typer.echo("")
    typer.echo("READY - the sweep will accept this field" if ready
               else "not ready yet - keep widening the flat region")


@app.command()
def report(
    directory: Path = typer.Argument(..., help="A run directory containing metrics.json."),
) -> None:
    """Re-render the report from a stored run's *metrics*, without touching the camera.

    This does not re-derive anything: it redraws the report from metrics.json
    exactly as stored. To recompute the metrics themselves from the raw frames
    -- after an estimator is corrected, say -- use `camchar replay`.
    """
    results = CharacterizationRun.load_results(directory)
    path = write_report(results)
    typer.echo(f"Report: {path}")


@app.command()
def replay(
    directory: Path = typer.Argument(..., help="A run directory containing raw/."),
    pixel_pitch_um: float | None = typer.Option(
        None, help="Pixel pitch in micrometres, so resolution figures get a scale."
    ),
    edge_frame: Path | None = typer.Option(
        None, help="A .npy capture of a slanted-edge target, for the MTF measurement."
    ),
    note: str = typer.Option("", help="Why this run was re-derived."),
) -> None:
    """Re-derive a stored run's metrics from its raw frames, and re-render it.

    Raw frames are kept precisely so a run can be re-derived when an estimator
    improves. Nothing here touches the camera; the numbers change only because
    the derivation did. The manifest records every replay, with the code
    version, so a re-derived report is never mistaken for the acquired one.
    """
    from camchar.pipeline import replay as replay_run

    before = {}
    metrics_path = directory / "metrics.json"
    if metrics_path.exists():
        before = {
            name: entry.get("value")
            for name, entry in json.loads(metrics_path.read_text()).items()
        }

    run = replay_run(
        directory, pixel_pitch_um=pixel_pitch_um, edge_frame=edge_frame, note=note
    )

    # Compare what was *written*, not what is in memory. `to_dict` normalises
    # a NaN value to null, so diffing against the in-memory Estimate reports
    # every NOT_MEASURED metric as having changed None -> nan when nothing in
    # the file moved at all.
    after = {
        name: entry.get("value")
        for name, entry in json.loads(metrics_path.read_text()).items()
    }
    changed = [
        (name, before[name], after[name])
        for name in sorted(set(before) & set(after))
        if _materially_different(before[name], after[name])
    ]

    typer.echo(f"Re-derived {len(after)} metrics from {directory}")
    if changed:
        typer.echo(f"\n{len(changed)} changed:")
        for name, old, new in changed:
            typer.echo(f"  {name:<34} {old!s:>14} -> {new!s:<14}")
    else:
        typer.echo("  no metric changed")
    for name in sorted(set(before) - set(after)):
        typer.echo(f"  dropped: {name}")
    for name in sorted(set(after) - set(before)):
        typer.echo(f"  new:     {name}")
    typer.echo(f"\nReport: {run.directory / 'report.html'}")


def _materially_different(old: object, new: object) -> bool:
    """Ignore float noise, so a replay that changed nothing says so."""
    if old is None or new is None:
        return old is not new
    try:
        a, b = float(old), float(new)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return old != new
    if math.isnan(a) or math.isnan(b):
        return math.isnan(a) != math.isnan(b)
    return abs(a - b) > 1e-9 * max(abs(a), abs(b), 1.0)


@app.command()
def compare(
    first: Path = typer.Argument(..., help="First run directory."),
    second: Path = typer.Argument(..., help="Second run directory."),
    metrics: str | None = typer.Option(
        None, help="Comma-separated metric names; default is the headline set."
    ),
) -> None:
    """Put two runs side by side: the same camera over time, or two cameras."""
    default = [
        "system_gain_dn_per_e",
        "read_noise_e",
        "full_well_e",
        "dynamic_range_db",
        "prnu_pct",
        "dsnu_e",
        "dark_current_e_per_s",
        "shot_limited_fraction",
    ]
    names = [n.strip() for n in metrics.split(",")] if metrics else default

    left = CharacterizationRun.load_results(first)
    right = CharacterizationRun.load_results(second)

    def label(results: dict) -> str:
        capabilities = results["manifest"]["capabilities"]
        return f"{capabilities['model']} ({capabilities['serial']})"

    typer.echo(f"{'metric':<26} {label(left):>26} {label(right):>26}   change")
    typer.echo("-" * 92)
    for name in names:
        a = left["metrics"].get(name) or {}
        b = right["metrics"].get(name) or {}
        av, bv = a.get("value"), b.get("value")
        text_a = f"{av:.4g} {a.get('unit', '')}".strip() if av is not None else "-"
        text_b = f"{bv:.4g} {b.get('unit', '')}".strip() if bv is not None else "-"
        if av and bv and av != 0:
            change = f"{100 * (bv - av) / abs(av):+.1f}%"
        else:
            change = "-"
        typer.echo(f"{name:<26} {text_a:>26} {text_b:>26}   {change}")


@app.command("list-runs")
def list_runs(root: Path = typer.Option(Path("runs"), help="Runs directory.")) -> None:
    """List stored runs."""
    if not root.exists():
        typer.echo(f"No runs directory at {root}")
        raise typer.Exit(1)
    for directory in sorted(p for p in root.iterdir() if (p / "manifest.json").exists()):
        manifest = json.loads((directory / "manifest.json").read_text())
        capabilities = manifest["capabilities"]
        typer.echo(
            f"{directory.name:<48} {capabilities['model']:<20} "
            f"{manifest['provenance']['started_utc']}"
        )


def _open_camera(stack: ExitStack, driver: str, serial: str | None, lamp: str):
    """Open a camera and its lamp control, keeping the camera alive on ``stack``.

    The synthetic driver wires its own lamp so the whole pipeline can be
    exercised end to end with no hardware.
    """
    if driver == "synthetic":
        from camchar.core.synthetic import SyntheticCamera

        camera = SyntheticCamera()
        rate = camera.sensor.photon_rate_for_fraction(1.0, 0.01)
        control = SyntheticLamp(camera, rate_e_per_s=rate)
        control.on()
        return camera, control

    try:
        from qsensors.core.device import open_sensor
    except ImportError as exc:  # pragma: no cover - depends on host install
        raise typer.BadParameter(
            "qsensors is not installed, so only the 'synthetic' driver is "
            "available. Real cameras need the separate qsensors driver package "
            "installed into this environment (see README, 'Real cameras')"
        ) from exc

    camera = stack.enter_context(
        open_sensor(driver=driver, sensor_type="camera", serial=serial)
    )
    if lamp.startswith("file:"):
        base = Path(lamp.split(":", 1)[1])
        control = FileLamp(base.with_suffix(".request"), base.with_suffix(".ack"))
    elif lamp == "prompt":
        control = PromptLamp()
    else:
        control = NullLamp()
    return camera, control


if __name__ == "__main__":  # pragma: no cover
    app()
