# camchar — camera characterization

Measure a camera's limits, show the decomposition, and leave the conclusion to you.

The report never says "upgrade this". It breaks every number into the terms that
produced it, so the bottleneck is visible and the inference is yours.

```bash
uv sync --extra dev                       # analysis + tests, no hardware needed
uv sync --extra hardware                  # adds qsensors for real cameras

uv run camchar aim   --driver basler                     # live view for aiming the light
uv run camchar check --driver basler                     # pre-flight the bench
uv run camchar run --driver synthetic --profile quick    # end to end, no hardware
uv run camchar run --driver basler --pixel-pitch-um 5.86 # the real thing
uv run camchar report runs/<run-id>       # redraw the report from stored metrics
uv run camchar replay runs/<run-id>       # re-derive metrics from stored raw frames
uv run camchar compare runs/<a> runs/<b>  # two runs, or two cameras
uv run pytest -q                          # 158 tests, no hardware required
```

Design and rationale live in the private `qlabo` repo at
`docs/superpowers/specs/2026-08-02-camera-characterization-design.md`.

Measured runs are in `runs/`, each with a self-contained `report.html` and
`primer.html`. Raw frames are not committed (~5 GB); `manifest.json` records
exactly which frames produced each result.

## What it measures

| Block | Needs | Produces |
|---|---|---|
| B digital integrity | camera only | bit alignment, missing ADC codes, black-level clipping, test-pattern fidelity. **A hard gate** — fails stop the run |
| C dark | lens capped | dark offset, read noise, RTS/tail detection, dark current, DSNU, row/column/pixel FPN split, hot & noisy pixel geometry |
| D photon transfer | switchable lamp | system gain K, read noise in e⁻, full well, dynamic range, SNR, sensitivity threshold, linearity, PRNU |
| E timing | camera only | exposure quantization, sustained frame rate, interval jitter, dropped frames |
| F control response | switchable lamp | K vs gain, **unity-gain point**, dynamic-range cost per dB, binning sum-vs-average |
| G stability | camera only | warm-up drift, **Allan deviation → optimal averaging time**, temperature correlation |
| H spatial | flat field (+ edge target for MTF) | field uniformity, Nyquist limit, dead-pixel geometry, MTF50 |
| I correction | switchable lamp | SNR with/without flat-fielding, residual PRNU, **how long a correction stays valid** |

Anything a camera or bench cannot support renders as `NOT MEASURED` with the rig
required — never a silently absent metric.

## Three design rules

**Show the decomposition, never the conclusion.** A stacked noise-budget plot
where one band is visibly thickest does the job a recommendation box would,
except you can check it and disagree.

**Talks to `CameraBase`, not to a vendor.** Drives any `qsensors` camera and
probes what is measurable. Capability flags are *verified by reading*, not
trusted, and the simulator implements the same method names real drivers do —
a simulator with its own accessor names once hid a probe bug through every test.

**Pixel classes, not pixels.** All spatial statistics are computed *within* a
pixel class. On a DoFP polarization sensor the micro-polarizer mosaic is a 5–10%
structure and PRNU is ~1%; computing across classes measures the mosaic and calls
it PRNU. Mono is one class, so the same code path serves both.

## Uncertainty

Standard uncertainty at k=1 everywhere. Obtained by **bootstrapping the whole
derivation** rather than propagating each formula, because K divides into nearly
every electron-referred quantity and cancels in some of them — resampling
reproduces that automatically. Type B terms the bootstrap cannot see
(quantization, *measured* lamp drift, temperature drift, finite pixel count) are
added explicitly and kept as named terms, so every metric expands to a ranked
error budget: *read noise ±1.1%, of which 94% is K* tells you that more dark
frames will not help.

## Testing

The load-bearing test generates frames with **known** K, read noise, DSNU, PRNU
and dark current, then asserts each estimator recovers the truth within its own
stated uncertainty. A tool that claims ±1.6% must land within ±1.6% on data whose
answer we know. The synthetic sensor deliberately shares no code with the
estimators — do not refactor common helpers out of the two sides.

## Bench notes

- **Use a narrowband source** — a red or green LED (FWHM ~20–30 nm). PRNU is
  wavelength-dependent, so the source is recorded with every run.
- **Do not use a HeNe as the flood source.** Its coherence length is ~20–30 cm,
  so it produces ~100% contrast speckle — fatal to a 1% PRNU measurement. An
  LED's coherence length is ~20 µm, which is why it is speckle-free. The HeNe is
  useful as a *focused point source* for PSF/crosstalk work instead.
- **Keep the illumination flat.** Photon-transfer statistics use the central half
  of the frame; above ~3% non-uniformity the bright part saturates first and full
  well reads low, and above 10% the sweep is refused outright because the gain
  fit stops meaning anything. `camchar aim` gives a live contour view for this —
  the eye cannot judge a smooth 3% gradient, so a field that looks even by eye
  can be 40% down at the corners.
- **The easiest flat field is a diffuser at the camera aperture.** Mounted at the
  C-mount opening it sits ~17.5 mm from the sensor, far enough that its own grain
  washes out completely — a bare pixel accepts light over a wide cone, so it
  integrates over a ~20 mm patch of the diffuser. The diffuser must itself be
  evenly lit, so keep the source well back rather than focusing a beam onto one
  spot of it, and blacken the tube interior against inter-reflections. Note in
  the bench record that this floods the sensor over nearly a hemisphere, whereas
  normal use has a defined f-number; pixel angular response differs a little, so
  PRNU measured this way is not identical to PRNU at f/8.

## Known gaps

- Quantum efficiency and absolute responsivity need a calibrated photodiode at
  the sensor plane. Two metrics; everything else is electron-referred and needs
  no radiometric standard.
- MTF needs a printed slanted-edge target. The estimator is implemented and
  tested against a known Gaussian blur; the block reports `NOT MEASURED` until a
  capture is supplied via `--edge-frame`.
- PSF / pixel crosstalk via focused HeNe is designed but not implemented.
