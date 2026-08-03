# Reading your camera report — a study plan

For run `Basler_acA1920-40um-22486298-20260802-211012`.

The report is laid out for *consulting*. This plan is ordered for *learning* —
each session builds on the last, and every one is anchored to a number your
camera actually produced.

Work through it in a fresh conversation. A paste-ready prompt is at the bottom.

---

## Your numbers, in one place

Keep this open while you read; every session refers back to it.

| quantity | value | status |
|---|---|---|
| system gain K | 0.1166 ± 0.0024 DN/e⁻ | ok |
| read noise | 6.47 ± 0.14 e⁻ (0.75 DN) | ok |
| read-noise excess kurtosis | 2.91 | **not Gaussian** |
| noisy pixels | 0.041% | |
| hot pixels | 381 of 2.3 M | |
| full well | 33 980 ± 689 e⁻ | degraded |
| dynamic range | 74.4 ± 0.07 dB | degraded |
| SNR max | 184 | degraded |
| sensitivity threshold | 13.5 e⁻ | ok |
| linearity error | −5.85% / +0.98% | ok |
| PRNU | 2.53% | ok |
| DSNU | 0.85 e⁻ | degraded |
| dark current | 7.0 e⁻/s at 52 °C | ok |
| FPN SNR ceiling | 39.5 | |
| read/shot crossover | 41.8 e⁻ | |
| shot/FPN crossover | 1563 e⁻ | |
| shot-limited share | 42.3% | |
| fixed pattern: row / column / pixel | 0.027 / 0.012 / 0.149 DN | |
| illumination uniformity during run | 9.63% | **the caveat** |
| source drift during run | −0.90% | |
| Nyquist limit | 85.3 lp/mm | |

---

## Session 1 — The one idea everything rests on

**Goal:** understand why a camera can be characterized in *electrons* with no
calibrated light source at all.

Photon arrival is random, so the number landing in a pixel is Poisson, and for
a Poisson process **the variance equals the mean**. Your camera reports counts,
not electrons. Work through what that implies for the ratio of measured
variance to measured mean, and you get the system gain K directly. The light's
own randomness is the ruler.

Then: why is *every* electron-denominated number downstream of K, and why does
K cancel in dynamic range?

**In the report:** the "Photon transfer" chart under *Underlying measurements*,
and the *System gain (K)* metric row.

**Ask about:** why both axes are lit-minus-dark; why the fit stops at 70% of
saturation; why K = 0.1166 means one electron moves the output by about an
eighth of a count.

---

## Session 2 — The five noise terms, and how they scale

**Goal:** be able to predict which noise dominates at any signal level without
looking anything up.

```
σ_total² = σ_read² + μ_e + I_d·t + (PRNU·μ_e)² + DSNU²
```

The key is not the formula but **how each term scales**: constant, linear,
time-dependent, quadratic. That scaling is what decides which knob helps.

**In the report:** the stacked *Noise budget* chart. Note that it stacks
*variance*, not RMS — ask why, it's the difference between an honest chart and
a misleading one.

**Your numbers:** read/shot crossover at 41.8 e⁻ (= 6.47²), shot/FPN crossover
at 1563 e⁻ (= 1/0.0253²). Derive both yourself from the table above.

---

## Session 3 — The frozen terms, and why averaging has a floor

**Goal:** understand the single most consequential fact about your camera.

PRNU and DSNU are *identical in every frame*. Averaging attacks only what
changes. So above the FPN crossover your SNR stops at **1/PRNU ≈ 39.5** — no
matter how bright the scene, how long the exposure, or how many frames you
stack.

For photometry that is a **2.5% floor on precision**. That is your binding
constraint, not read noise.

**In the report:** the *SNR against signal level* chart — the measured curve,
the dashed physics limit, and the flat-fielded curve. The gap between the first
two is what the hardware costs you; the third is what correction recovers.

**Ask about:** why flat-fielding is the only escape; why DSNU (0.85 e⁻) matters
even at faint signals once you average; what residual PRNU after correction
would need to be for your application.

---

## Session 4 — Where you are, and where you are not, at the physics limit

**Goal:** read the regime map fluently.

> Shot-noise-limited from 42 to 1563 e⁻ — 31 dB of a 74 dB range (42%).

Inside that band no camera on earth would do better; you are limited by photon
statistics. Outside it, something in *this* hardware is responsible.

**In the report:** the *Operating plane* heatmap and the *Counterfactual*
overlays. The counterfactuals are the upgrade question answered without anyone
telling you what to buy: look at which dashed curve moves at the signal level
you actually work at. Several will be flat lines.

**Ask about:** why 42% is low; what would have to change to widen it; why "full
well doubled" barely helps you.

---

## Session 5 — The dark side

**Goal:** understand what the camera contributes before any light arrives.

Three things in your data are worth real attention:

- **Excess kurtosis 2.91.** Your read noise is not one Gaussian population.
  There is a subpopulation of pixels flipping between discrete levels —
  random telegraph signal. This is why a single σ is not the whole story, and
  why that row is flagged rather than quietly reporting one number.
- **Fixed pattern is almost entirely per-pixel** (0.149 DN) rather than row
  (0.027) or column (0.012). Ask what that rules out: a column-offset
  calibration would buy you very little here.
- **Dark current 7.0 e⁻/s at 52 °C.** Multiply by your exposure and compare
  against your signal. Also ask why the temperature tag is not optional.

**In the report:** *Dark behaviour*, and the *Fixed-pattern noise by spatial
frequency* chart.

---

## Session 6 — Uncertainty, and why three rows say DEGRADED

**Goal:** be able to defend or attack any number in the report.

Every metric expands to a **ranked error budget**. Read noise is a good example:
its uncertainty is dominated by K, not by the dark frames — which tells you that
taking more dark frames would not improve it.

Then the caveats:

- **Illumination uniformity was 9.63%** during the run, against the 3% the
  measurement assumes. The brightest pixels saturate first, so full well,
  dynamic range and SNR_max read **low** — a one-sided bias, which is why the
  report states a direction rather than widening an error bar.
- **PRNU 2.53% is probably inflated** by the same cause. A second-order surface
  fit removes smooth lamp structure, not 9.6% of it cleanly.
- **Linearity −5.85%** is large and asymmetric. Measured source drift was
  −0.90%, so drift explains perhaps a sixth of it.
- **Full well 34 000 e⁻** is roughly double the IMX249 datasheet figure. With
  K = 0.1166, the ADC's 4095 codes span 35 100 e⁻ — so this is the *converter's*
  limit being found, not the well's. Worth asking what that implies.

**Ask about:** why the tool bootstraps the whole derivation instead of
propagating each formula; why dynamic range is quoted to ±0.07 dB when full
well is only known to ±2%.

---

## Session 7 — What to do next

With the above understood, these become your own decisions rather than advice:

1. Re-run with the field at ≤3% and settle whether PRNU is 2.5% or nearer 1%.
   That single number decides whether flat-fielding is mandatory for your
   photometry.
2. Decide whether an integrating sphere is worth building.
3. Decide whether MTF matters enough to print a slanted-edge target.
4. Run the full profile for the Allan deviation — the optimal averaging time,
   which the quick profile skips and which matters most for photometry.

---

## Paste this into a fresh conversation

> I have a camera characterization report at
> `~/projects/qlondike/qlabo/characterize/runs/Basler_acA1920-40um-22486298-20260802-211012/report.html`
> and a study plan at `~/projects/qlondike/qlabo/characterize/docs/reading-the-report.md`.
>
> Take me through it session by session, starting with Session 1. I want to
> understand the physics, not just the numbers — build from intuition before
> formalism, and explain every symbol in any equation. Stop after each session
> and check I have followed it before moving on.
>
> The camera is a Basler acA1920-40um (Sony IMX249, mono global shutter,
> 1920×1200, 5.86 µm, 12-bit). I use it for photometric measurement and for
> spatial imaging of samples. The design doc for the tool is at
> `docs/superpowers/specs/2026-08-02-camera-characterization-design.md`.
