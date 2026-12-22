# What can your camera really measure?

`camera-characterization`

![Noise budget from a synthetic run. Each band is one noise source's share of the total, across the camera's whole signal range.](docs/figures/noise-budget.png)

`camchar` measures what limits a scientific camera and shows it as a picture like the one above.
For every brightness level it tells you which noise source is in charge, in electrons, with an uncertainty on every number.
It borrows its methods from the EMVA 1288 standard and needs only a narrowband LED, a diffuser and a lens cap.

The report never says "buy a better camera". It breaks each number into the terms that produced it, so you can see the bottleneck and draw the conclusion yourself.

## Try it in one minute

No camera needed. The built-in synthetic camera runs the same pipeline as a real one.

```bash
git clone https://github.com/XavierIsabel/camera-characterization
cd camera-characterization
uv sync --extra dev
uv run camchar run --driver synthetic --profile quick
```

It writes `runs/<run-id>/report.html` and `primer.html`. Both are single files that open in any browser with no network. The primer explains the physics behind every number in the report.

## What it measures, in plain words

A camera turns light into electrons and electrons into counts. Each step adds its own error.

- **Photon transfer** uses the random arrival of photons as a ruler. Noise variance grows with signal at a slope that gives the camera's gain in counts per electron, with no calibrated lamp.
- **Read noise** is the noise the electronics add to every frame, even in the dark.
- **DSNU** (dark signal non-uniformity) is how much pixels differ from each other with no light.
- **PRNU** (photo response non-uniformity) is how much pixels differ in sensitivity under the same light.
- **Dark current** is the charge that leaks into pixels over time with no light.
- **Linearity, stability and spatial response** check that twice the light gives twice the signal, that the camera holds still over time, and how sharp and even the image is.

<table>
<tr>
<td width="50%"><img src="docs/figures/snr-curve.png" alt="Signal-to-noise against signal. The measured camera follows the shot-noise limit at mid signal and falls below it at both ends."></td>
<td width="50%"><img src="docs/figures/ptc.png" alt="Photon transfer curve. Temporal variance rises with signal until saturation."></td>
</tr>
<tr>
<td>Where the measured curve meets the dashed physics limit, no camera could do better. Where it falls away, the hardware is responsible.</td>
<td>The photon transfer curve. Its slope is the gain, and it turns over where pixels saturate.</td>
</tr>
</table>

The measurements are grouped in blocks. Anything a camera or bench cannot support shows as `NOT MEASURED` with the setup it would need, never as a silently missing number.

| Block | Needs | Produces |
|---|---|---|
| B digital integrity | camera only | bit alignment, missing ADC codes, black-level clipping, test-pattern check. Failures stop the run |
| C dark | lens capped | dark offset, read noise, random telegraph noise, dark current, DSNU, row/column/pixel split, hot and noisy pixels |
| D photon transfer | switchable light | system gain, read noise in electrons, full well, dynamic range, SNR, linearity, PRNU |
| E timing | camera only | exposure steps, sustained frame rate, frame jitter, dropped frames |
| F control response | switchable light | gain against the gain setting, unity-gain point, binning behaviour |
| G stability | camera only | warm-up drift, Allan deviation and the best averaging time, temperature correlation |
| H spatial | flat field, edge target for MTF | field uniformity, dead pixels, MTF50 |
| I correction | switchable light | SNR with and without flat-field correction, and how long a correction stays valid |

## Commands

```bash
uv run camchar run --driver synthetic --profile quick   # simulator, quick profile
uv run camchar report runs/<run-id>       # redraw a report from stored metrics
uv run camchar replay runs/<run-id>       # re-derive metrics from stored raw frames
uv run camchar compare runs/<a> runs/<b>  # two runs, or two cameras
uv run camchar list-runs                  # stored runs
uv run camchar check --driver <name>      # pre-flight a real bench
uv run camchar aim --driver <name>        # live view in a browser for aiming the light
uv run pytest -q                          # 190 tests, no hardware
```

## Real cameras

Real cameras are reached through `qsensors`, a separate driver package that is not public at the moment. Install it into the same environment and pass its driver name to `--driver`. Without it, only the synthetic driver is available.

The tool talks to a small camera interface, not to a vendor SDK. `SyntheticCamera` in `src/camchar/core/synthetic.py` is a complete example of that interface, so another driver can be adapted to it.

## Scope

This was built in 2026 with AI coding agents (Claude Code).

It is tested against a synthetic camera model. The main tests generate frames with known gain, read noise, DSNU, PRNU and dark current, then check that each estimator recovers the truth within its own stated uncertainty. The synthetic sensor shares no code with the estimators on purpose.

It was used on two real cameras on an optical bench in August 2026, a Basler acA1920-40um (mono) and a Thorlabs CS505MUP1 (polarization). Those runs are in `runs/` with their reports and metrics. It borrows EMVA 1288 methods but has not been checked for conformance with the standard.

Known gaps

- Quantum efficiency and absolute responsivity need a calibrated photodiode at the sensor. Everything else is in electrons and needs no radiometric standard.
- MTF needs a printed slanted-edge target. The estimator is tested on a known blur, and the block reports `NOT MEASURED` until a capture is given with `--edge-frame`.
- PSF and pixel crosstalk with a focused laser are designed but not implemented.

## Design

**Show the decomposition, never the conclusion.** A stacked noise budget where one band is thickest does the job of a recommendation, and you can check it and disagree.

**Uncertainty by bootstrap.** Every metric carries a standard uncertainty (k=1). It comes from resampling the whole derivation, because the gain enters nearly every electron-referred number and cancels in some. Terms the bootstrap cannot see (quantization, measured lamp drift, temperature drift, finite pixel count) are added by name. So each metric expands to a ranked error budget, and you can see whether more frames would help.

**Pixel classes, not pixels.** Spatial statistics are computed within a pixel class. On a polarization sensor the micro-polarizer pattern is a 5 to 10% structure and PRNU is about 1%. Mixing the classes would measure the pattern and call it PRNU. A mono sensor is one class, so one code path serves both.

**Capabilities are verified by reading.** The tool probes what each camera can do instead of trusting its feature flags. The simulator uses the same method names as real drivers, so probe bugs show up in tests.

## Bench notes

- Use a narrowband source, such as a red or green LED (20 to 30 nm wide). PRNU depends on wavelength, so the source is recorded with every run.
- Do not flood the sensor with a HeNe laser. Its long coherence length gives full-contrast speckle, which ruins a 1% PRNU measurement. An LED gives none.
- Keep the illumination flat. Above about 3% non-uniformity the bright part saturates first and full well reads low. Above 10% the sweep is refused. `camchar aim` shows a live contour map, because the eye cannot see a smooth 3% gradient.
- The easiest flat field is a diffuser at the camera's C-mount opening, about 17.5 mm from the sensor. Each pixel then averages over a wide patch of the diffuser, so its grain washes out. Light the diffuser evenly from a distance and blacken the tube inside.

## Repository layout

```
src/camchar/
  acquire/   one module per measurement block (B to I), plus light control
  metrics/   estimators for gain, dark, DSNU/PRNU, defects, Allan deviation, MTF, spectra
  model/     camera noise model behind the noise budget and operating map
  core/      run storage, capability probing, pixel classes, bootstrap, synthetic camera
  report/    HTML report, plots and the physics primer
  cli.py     the camchar command
tests/       190 tests, all on synthetic data
runs/        reports and metrics from the real-camera runs (raw frames not included)
docs/        a guided reading of one report, polarization calibration notes, figures
scripts/     bench helpers (light-leak test)
```

`docs/reading-the-report.md` walks through one real report section by section. `docs/polarization-calibration.md` shows how to separate a polarization camera's own mismatch from polarization in the light.

## License

MIT. Copyright (c) 2026 Xavier Isabel. See [LICENSE](LICENSE).
