# Reading your camera report — a study plan

For run `Basler_acA1920-40um-22486298-20260803-154239` (2026-08-03).
Supersedes the 2026-08-02 run; both are kept and compared below.

The report is laid out for *consulting*. This plan is ordered for *learning* —
each session builds on the last, and every one is anchored to a number your
camera actually produced.

Work through it in a fresh conversation. A paste-ready prompt is at the bottom.

---

## Your numbers, in one place

Keep this open while you read; every session refers back to it.

| quantity | 2026-08-03 (current) | 2026-08-02 (previous) | status |
|---|---|---|---|
| system gain K | **0.11604 DN/e⁻** | 0.11661 | ok |
| electrons per ADC code (1/K) | 8.618 e⁻/DN | 8.575 | |
| read noise (PTC intercept) | **6.351 e⁻** (0.737 DN) | 6.465 (0.754) | ok |
| read noise, typical (median pixel) | 0.783 DN | 0.800 | **degraded** |
| read noise, RMS | 0.791 DN | 0.807 | |
| read noise, 99.9th percentile | 1.178 DN | 1.178 | |
| read-noise excess kurtosis | **3.82** | 3.12 | **not Gaussian** |
| noisy pixels | 1263 (0.0548%) | 1003 (0.0435%) | |
| hot pixels | 190 (0.0082%) | 387 (0.0168%) | |
| dead pixels | 1054 (0.0457%), largest cluster **140 px** | 1468, cluster 214 | |
| full well | **34 158 e⁻** | 33 978 | **degraded** |
| saturation | 3964 DN (96.8% of 4095 codes) | 3962 | **degraded** |
| dynamic range | **5379 × = 74.61 dB** | 5256 = 74.41 dB | **degraded** |
| SNR max (shot-limited ideal) | 184.8 | 184.3 | **degraded** |
| FPN SNR ceiling (what you get) | **46.8** | 39.5 | |
| sensitivity threshold | 13.22 e⁻ | 13.45 | ok |
| linearity error | −5.69% / +0.83% | −5.85% / +0.98% | ok |
| PRNU (after surface fit) | **2.135%** | 2.530% | ok |
| PRNU (before surface fit) | 2.249% | 2.553% | |
| DSNU | 0.845 e⁻ | 0.853 | **degraded** |
| dark current | ~~408.8 e⁻/s at 39.8 °C~~ | 7.0 e⁻/s at 52 °C | **INVALID — see below** |
| sensor temperature | 39.8 °C | 52.0 °C | |
| read/shot crossover | 40.3 e⁻ | 41.8 | |
| shot/FPN crossover | **2193 e⁻** | 1563 | |
| shot-limited share | **46.5%** (34.7 dB of 74.6 dB) | 42.3% (31.5 of 74.4) | |
| fixed pattern: row / column / pixel | 0.028 / 0.014 / 0.145 DN | 0.027 / 0.012 / 0.149 | |
| illumination uniformity (re-derived) | **3.73%** | 4.57% | **still above the 3% limit** |
| illumination uniformity (as first reported) | ~~6.66%~~ | ~~9.63%~~ | superseded — see Session 6 |
| source drift during run | −0.87% | −0.90% | |
| Nyquist limit | 85.3 lp/mm | 85.3 | |

> **Two things in this table are not what they appear.**
>
> **Dark current is invalid.** 408.8 e⁻/s at 39.8 °C against 7.0 e⁻/s at 52 °C is
> physically impossible — dark current *falls* as a sensor cools. The dark offset
> is unchanged (126.11 → 126.12 DN), and the excess appears only at long exposure
> (94.9 DN accumulated over the 2 s ramp point). That is a **constant light flux
> leaking in**, which is mathematically identical to dark current and therefore
> invisible to the estimator. Cause: the source was switched off rather than the
> C-mount aperture being capped, leaving the aperture open to ambient room light.
> Discard `dark_current_e_per_s` and `dark_signal_slope_dn_per_s` from this run.
> Everything measured at short exposure is unaffected — the photon-transfer sweep
> ran at 40–499 µs, where the leak contributes under 0.03 DN, *and* every rung had
> a matched dark at the same exposure, so the leak subtracts out.
>
> **The reported illumination uniformity understates the field.** See Session 6.
>
> **Corrections to an earlier version of this table.** Excess kurtosis was recorded
> as 2.91; it was 3.12 in the previous run and is 3.82 now. Dead pixels were
> missing entirely and matter (Session 5). Seven rows carry the DEGRADED chip, not
> three (Session 6). All values are read from `metrics.json` / `figures.json`.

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
saturation; why K = 0.11604 means one electron moves the output by about an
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

**Your numbers:** read/shot crossover at 40.3 e⁻ (= 6.35²), shot/FPN crossover
at 2193 e⁻ (= 1/0.02135²). Derive both yourself from the table above.

---

## Session 3 — The frozen terms, and why averaging has a floor

**Goal:** understand the single most consequential fact about your camera.

PRNU and DSNU are *identical in every frame*. Averaging attacks only what
changes. So above the FPN crossover your SNR stops at **1/PRNU ≈ 46.8** — no
matter how bright the scene, how long the exposure, or how many frames you
stack.

For photometry that is a **2.1% floor on precision** — and because the field is
still far from flat (Session 6), the true floor is probably lower still. That is
your binding constraint, not read noise.

**In the report:** the *SNR against signal level* chart — the measured curve,
the dashed physics limit, and the flat-fielded curve. The gap between the first
two is what the hardware costs you; the third is what correction recovers.

**Ask about:** why flat-fielding is the only escape; why DSNU (0.845 e⁻) matters
even at faint signals once you average; what residual PRNU after correction
would need to be for your application.

---

## Session 4 — Where you are, and where you are not, at the physics limit

**Goal:** read the regime map fluently.

### The intuition first

Imagine a dial that sets how bright your scene is, running from 1 electron per
pixel up to a full well of ~34 000. At every setting of that dial, *one* of the
five noise terms is bigger than all the others. Turn the dial slowly and you
pass through three territories:

- **Dark end** — so little light that the camera's own electronics dominate.
  Read noise wins. More light helps enormously.
- **Middle** — the light's own randomness dominates. Shot noise wins. **This is
  the physics limit**: no camera ever built does better here, because the
  graininess is in the light itself, not in the sensor.
- **Bright end** — so much light that shot noise has been beaten down, and what
  is left is that your pixels don't all have the same sensitivity. PRNU wins.
  More light does *nothing*, because the error is a fixed *percentage*.

The regime map is a picture of which territory you are in, for every combination
of exposure time and scene brightness. Your report names six regimes:
`read`, `shot`, `dark`, `photo_fpn`, `dark_fpn`, `saturated`.

The headline sentence is the whole session in one line:

> Shot-noise-limited from 40 to 2193 e⁻, which is 35 dB of a 75 dB total range (47%).

### Now the formalism

Same equation as Session 2:

σ_total² = σ_read² + μ_e + I_d·t + (PRNU·μ_e)² + DSNU²

```latex
\sigma_{\text{total}}^{2}
  = \underbrace{\sigma_{\text{read}}^{2}}_{\text{constant}}
  + \underbrace{\mu_e}_{\text{shot, linear}}
  + \underbrace{I_d\,t}_{\text{dark, linear in }t}
  + \underbrace{(\mathrm{PRNU}\cdot\mu_e)^{2}}_{\text{quadratic}}
  + \underbrace{\mathrm{DSNU}^{2}}_{\text{constant}}
```

Every symbol:

- **σ_total²** — the *variance* of one pixel's value over repeated frames,
  in electrons squared (e⁻²). Variance is the square of standard deviation.
- **σ_read** — read noise, in electrons RMS. Yours: 6.351 e⁻. Constant: it does
  not care how much light there is.
- **μ_e** — the mean signal, in electrons. The shot-noise term is *literally*
  μ_e, with no coefficient, because for a Poisson process the variance equals
  the mean (Session 1). This is why the ruler works.
- **I_d** — dark current, in e⁻/s. Nominally 7.0 from the 2026-08-02 run; the
  2026-08-03 figure is invalid (light leak — see the table note).
- **t** — exposure time, in seconds. Your reference exposure: 409 µs.
- **PRNU** — photo response non-uniformity, a dimensionless *fraction*
  (2.135% = 0.02135). It multiplies μ_e, which is why its term is quadratic.
- **DSNU** — dark signal non-uniformity, in electrons. Yours: 0.845.

### Deriving your two crossovers

A crossover is where two terms are equal. Set them equal and solve.

**Read = shot.** Set σ_read² = μ_e:

μ_e = σ_read² = 6.351² = **40.3 e⁻**  ✓ (report: 40.331)

Note how odd and elegant this is — the crossover *in electrons* is numerically
the read noise *squared*, because shot variance is μ_e itself.

**Shot = PRNU.** Set μ_e = (PRNU·μ_e)². Divide both sides by μ_e:

1 = PRNU²·μ_e  ⟹  μ_e = 1/PRNU² = 1/0.021354² = **2193 e⁻**  ✓ (report: 2193.1)

### Where 42% comes from

The shot-limited band runs from 40.3 to 2193 e⁻, a ratio of

2193 / 40.3 = 54.4×

Converted to decibels — and dB for an amplitude-like ratio is 20·log₁₀(ratio):

20·log₁₀(54.4) = **34.7 dB**  ✓ (report: 34.708)

The total dynamic range is full well divided by read noise:

20·log₁₀(34 158 / 6.351) = 20·log₁₀(5379) = **74.61 dB**  ✓

Share: 34.71 / 74.61 = **46.5%**  ✓

### Why 47% is low, and what would widen it

Combine the two crossovers into the span itself:

span (as a ratio) = (1/PRNU²) ÷ σ_read² = 1 / (PRNU² · σ_read²)

```latex
\text{span} = \frac{1}{\mathrm{PRNU}^{2}\,\sigma_{\text{read}}^{2}}
```

Read it: **both** knobs enter *squared*, and symmetrically. Halving either one
multiplies the span by 4 — which is +12 dB of shot-limited range. Nothing else
in the equation appears at all. Full well is not in this expression. Neither is
dark current.

That is the answer to "what would have to change": only read noise or PRNU can
widen the band, and they have equal leverage on it.

### The counterfactuals — and two flat lines

Your report computes, for each hypothetical improvement, the **maximum SNR gain**
it would buy and **at what signal level** that maximum occurs:

| variant | max SNR gain | occurs at |
|---|---|---|
| read noise halved (6.35 → 3.18 e⁻) | **1.89×** | 1 e⁻ |
| PRNU halved (2.14% → 1.07%) | **1.88×** | 34 158 e⁻ |
| full well doubled (34k → 68k e⁻) | **1.000×** | — |
| dark current halved (7.0 → 3.5 e⁻/s) | **1.000×** | — |

Two of the four are **exactly 1.000** — perfectly flat lines. That is not a
rounding artifact, and both have clean explanations you should be able to
reproduce:

**Why "full well doubled" buys precisely nothing.** At the bright end your SNR
is not set by how many electrons you collected. It is set by PRNU:

SNR_FPN = μ_e / (PRNU·μ_e) = 1/PRNU = 1/0.02135 = **46.8**

μ_e *cancels*. The signal appears in the numerator and the denominator and
divides out. So SNR at the bright end is a constant — 46.8 — regardless of well
depth. Doubling the well lets you collect more electrons into the same fixed
percentage error. You buy nothing. This is Session 3's frozen-term argument
arriving as a hard number.

**Why "dark current halved" buys precisely nothing.** At your reference exposure
of 409 µs the accumulated dark charge is

I_d · t = 7.0 e⁻/s × 409×10⁻⁶ s = **0.00286 e⁻**

(the report carries exactly this as `dark_shot_crossover_e` = 0.0028624). Compare
it against the read-noise variance of 40.3 e⁻². It is four orders of magnitude
too small to matter. Dark current would only start to compete when I_d·t ≳
σ_read², i.e.

t ≳ 40.3 / 7.0 ≈ **5.8 seconds**

Cooling this camera is pointless for sub-second work and becomes the dominant
consideration for multi-second exposures. That threshold — 6 s — is the number
to remember, not "dark current is 7 e⁻/s".

### The one number that reframes the report

Your report quotes **SNR max = 184.8** and, separately, **FPN SNR ceiling = 46.8**.
Both are correct and they are not the same thing:

- 184.8 = √34 158 — the shot-noise ideal at full well. What you would get if
  every pixel had identical sensitivity.
- 46.8 = 1/PRNU — what a single **uncorrected** frame actually delivers.

The gap is a factor of **3.95×**. That factor is precisely what flat-fielding
stands to recover, and it is the strongest argument in the whole report for
doing it. Session 6 explains why the 2.14% behind it is not yet trustworthy.

**In the report:** the *Operating plane* heatmap and the *Counterfactual*
overlays.

---

## Session 5 — The dark side

**Goal:** understand what the camera contributes before any light arrives.

### Your read noise is four numbers, not one

This is the first thing to internalise. The report carries all four deliberately:

| number | value | what it is |
|---|---|---|
| `read_noise_dn` | 0.737 DN | from the photon-transfer intercept; the one converted to 6.351 e⁻ |
| `read_noise_typical_dn` | 0.783 DN | **median** per-pixel temporal σ — "the quiet majority" |
| `read_noise_rms_dn` | 0.791 DN | quadrature mean — "pulled upward by the tail" |
| `read_noise_p999_dn` | 1.178 DN | the 99.9th percentile pixel |

If read noise were a single clean Gaussian population, the median and the RMS
would agree and the 99.9th percentile would sit about 3.3× σ above the mean.
Yours don't behave that way — the 99.9th percentile is **1.51×** the typical
pixel. Some pixels are markedly worse than the headline number admits.

### Excess kurtosis 3.82 — what it means

Kurtosis measures how heavy a distribution's *tails* are. Formally it is the
fourth standardized moment:

```latex
\kappa = \frac{E\left[(x-\mu)^{4}\right]}{\sigma^{4}}
```

- **E[·]** — the expected value (the average) of what is inside.
- **x** — one pixel's noise value.
- **μ** — the mean of x.
- **σ** — the standard deviation of x.
- Raising to the **fourth** power is the trick: it weights far-from-mean values
  enormously, so the statistic is dominated by the tails.

For a perfect Gaussian, κ = 3 exactly. Because that 3 is inconvenient, people
subtract it and report **excess kurtosis** = κ − 3, which is **0** for a Gaussian.

Yours is **3.82** in the 2026-08-03 run (3.12 in the previous one), meaning
κ ≈ 6.82 — more than double Gaussian. Your read noise is emphatically *not* one
Gaussian population, and the tail got heavier as the sensor ran cooler.

> The study plan originally recorded this as 2.91. That was wrong: it was 3.12
> on 2026-08-02 and is 3.82 on 2026-08-03. The physical conclusion is unchanged
> and, if anything, slightly stronger.

**The usual cause is random telegraph signal (RTS).** A small number of pixels
contain a defect that traps and releases a single charge carrier, switching the
pixel's offset between two or three discrete levels frame to frame. Such a pixel
isn't noisy in the smooth Gaussian sense — it *flips*. A population of mostly
quiet pixels plus a minority of flippers produces exactly this signature: a
normal-looking core with heavy tails.

This is why the report flags `read_noise_typical_dn` as DEGRADED rather than
quietly printing one σ. A single number would be a lie of composition.

### Fixed pattern noise is almost entirely per-pixel

Your three spatial components, and the total:

| component | value |
|---|---|
| row | 0.0280 DN |
| column | 0.0138 DN |
| pixel | 0.1455 DN |
| **total** | **0.1488 DN** |

Check that they combine in quadrature — noise sources add as *variances*, so
you add the squares and take the root:

√(0.0280² + 0.0138² + 0.1455²) = **0.1488 DN** ✓

The per-pixel term's share of the total variance:

0.1455² / 0.1488² = **95.6%**

**What this rules out.** Row and column structure is what a cheap calibration can
fix — a per-column offset table is 1920 numbers and is a standard sensor
correction. Yours would address 0.0138² / 0.1488² ≈ **0.9%** of the variance.
Effectively nothing. The noise is in individual pixels, so only a **full
per-pixel map** — 2.3 million numbers, i.e. real flat-fielding and dark-frame
subtraction — will touch it.

### Dark current, and why the temperature tag is not optional

The raw measurement is a slope: **0.8161 DN/s**. Divide by K to get electrons:

0.8161 DN/s ÷ 0.11661 DN/e⁻ = **7.00 e⁻/s** ✓

Dark current roughly **doubles every 6–8 °C** — it is thermally generated
charge, so it follows an approximately exponential law in temperature. Your
sensor was at **52 °C**, which is hot (it is an uncooled camera in a warm-up
state). A reading of 7.0 e⁻/s at 52 °C would be perhaps 1.5–2 e⁻/s at 30 °C.

That factor is why a dark-current number without a temperature is meaningless —
it is not a property of the camera, it is a property of the camera *at a
temperature*. This is exactly the bug that section 9a of the design doc
describes: camchar was calling the wrong temperature method and silently
dropping the tag, and every synthetic test passed anyway.

### The defect geometry — read the clustering, not just the count

The study plan omitted this entirely, and it is the most visually consequential
thing in your dark data:

| class | count | fraction | isolated | clustered | largest cluster |
|---|---|---|---|---|---|
| hot | 387 | 0.0168% | 385 | 2 | 2 px |
| noisy | 1003 | 0.0435% | 465 | 538 | 2 px |
| **dead** | **1468** | **0.0637%** | **2** | **1466** | **214 px** |

Hot and noisy pixels are **isolated and scattered** — that is what individual
silicon defects look like, randomly distributed across the array. Unremarkable
for a sensor of this class.

Dead pixels are the opposite: **1466 of 1468 are clustered**, and the largest
single cluster is **214 contiguous pixels**. That is not a statistical
population of defects — that is a *blemish*. A 214-pixel connected region is
most likely debris on the sensor or cover glass, or a localized fabrication
defect.

Why it matters practically: a scattered dead pixel is trivially repaired by
interpolating from its neighbours. A 214-pixel cluster has interior pixels with
**no** good neighbours, so interpolation invents data there. For photometry,
know where it is and exclude it. For imaging, it will be visible.

Worth checking whether it moves if you clean the cover glass — that would settle
debris versus sensor defect in about five minutes.

### A quiet finding you should not miss

From the report's headroom block:

> **read noise in codes — 0.737 DN.** "Should exceed about 1 DN. Below that the
> ADC cannot resolve the noise, and measured read noise becomes a lower bound."

Your read noise is **below its own validity threshold**. The converter's step
size (8.618 e⁻ per code) is coarser than the noise it is trying to measure, so
the distribution is being rounded flat. **6.351 e⁻ is a lower bound, not a
measurement.** The true value could be lower; it is unlikely to be higher.

The fix is mechanical: raise the analog gain until read noise spans more than
one code, then measure. Block F (`K` vs gain, unity-gain point) is exactly the
machinery for this, and it is in the full profile you have not yet run.

**In the report:** *Dark behaviour*, and the *Fixed-pattern noise by spatial
frequency* chart.

---

## Session 6 — Uncertainty, and why seven rows say DEGRADED

**Goal:** be able to defend or attack any number in the report.

### It is seven rows, not three, from three distinct causes

| row | value | cause |
|---|---|---|
| full well capacity | 34 158 e⁻ | **A** — illumination |
| saturation | 3964 DN | **A** |
| dynamic range | 5379 × | **A** |
| total range (dB) | 74.61 dB | **A** |
| SNR max | 184.8 | **A** |
| read noise, typical | 0.783 DN | **B** — non-Gaussian |
| DSNU | 0.845 e⁻ | **C** |

**Cause A** (five rows, one sentence, repeated verbatim on each):

> illumination varies by 6.7% across the analysis region, above the 3% this
> measurement assumes. The brightest pixels saturate first, so the variance
> turns over early and this figure is biased LOW.

Note the report says **LOW**, not "±something". That is deliberate and it is the
right call: a known one-sided bias is not an uncertainty. Widening the error bar
would imply the true value might be *higher*, which it cannot be. State the
direction instead.

**Cause B** is Session 5's kurtosis: the median hides an RTS subpopulation.

**Cause C**, DSNU, is degraded at ±2% — the same ±2% as full well, and for the
same underlying reason: it is an electron-denominated quantity and inherits K's
uncertainty.

### Why bootstrap the whole derivation instead of propagating each formula

The classical approach takes each formula and propagates uncertainties through
it with partial derivatives. It fails here for a specific reason: **K divides
into nearly every electron-denominated quantity, and cancels in some of them.**

Formula-by-formula propagation treats each step's uncertainty as independent, so
it would add K's uncertainty in twice where it should cancel out entirely.

Bootstrapping instead resamples the raw frames and re-runs *the entire
derivation* — 111 times in your run — and looks at the spread of the answers.
Any cancellation happens automatically, because the same resampled K flows
through every step of each replicate, exactly as it does in the real
computation. You get correlations for free instead of having to model them.

### The best worked example: read noise

Your read-noise error budget:

| contribution | share of variance |
|---|---|
| system gain K | **86%** |
| read noise in DN | 14% |

Read this as an instruction. Six sevenths of what you don't know about
your read noise comes from not knowing K well enough. **Taking more dark frames
would not measurably improve it** — that would only shrink the 11%. To improve
read noise you must improve K, which means a better photon-transfer sweep, which
means a flatter field. Everything routes back to the lamp.

### Why dynamic range is ±0.07 dB when full well is ±2%

This is the sharpest illustration of the cancellation, and it is worth doing
the arithmetic yourself.

Dynamic range is full well divided by read noise, both in electrons. But each
of those was *itself* obtained by dividing a DN measurement by K:

```latex
\mathrm{DR}
= \frac{\mu_{\text{sat}}^{(e)}}{\sigma_{\text{read}}^{(e)}}
= \frac{\mu_{\text{sat}}^{(\mathrm{DN})} / K}{\sigma_{\text{read}}^{(\mathrm{DN})} / K}
= \frac{\mu_{\text{sat}}^{(\mathrm{DN})}}{\sigma_{\text{read}}^{(\mathrm{DN})}}
```

- **μ_sat** — the saturation level (3964 DN, or 34 158 e⁻).
- **σ_read** — read noise (0.737 DN, or 6.351 e⁻).
- **K** — system gain, 0.11604 DN/e⁻.

**K cancels exactly.** Dynamic range never needed K at all — it is a ratio of
two DN measurements.

Now the numbers. Individually:

- full well: ±636 / 34 158 = **±1.86%**
- read noise: ±0.128 / 6.351 = **±2.02%**

If these were independent, the ratio's uncertainty would be

√(1.86² + 2.02²) = **±2.74%**

The report instead gives ±42.18 / 5379 = **±0.78%** — about **three and a half
times smaller**. That entire factor is K cancelling. And in decibels:

20·log₁₀(1.0078) = **0.068 dB** ≈ the reported ±0.07 dB ✓

Two numbers each known to ±2% yielding a ratio known to ±0.75% looks impossible
until you notice they share their dominant error term.

### Your full well is the ADC's limit, not the well's

Full well of 34 158 e⁻ is roughly double the IMX249 datasheet figure, which
should make you suspicious. Check it:

- ADC range: 4095 codes × 8.618 e⁻/DN = **35 291 e⁻**
- Measured saturation: 3964 DN × 8.618 e⁻/DN = **34 158 e⁻** = full well ✓

The sweep saturated at 96.8% of the available codes. **You measured where the
converter ran out of numbers, not where the pixel ran out of capacity.** The
electron well may well be deeper; at this gain setting you cannot see past the
ADC to find out.

This is a real result, not an error — it tells you that at this gain you are
*converter-limited*, and that lowering the gain would trade read-noise
resolution for access to the rest of the well. Block F maps that trade-off.

### The illumination story — the field does not drift, and the gate under-reports

This section was rewritten on 2026-08-03 after checking the raw frames. The
earlier version repeated the report's own framing — that the field degraded
during the sweep — and that framing is **wrong**.

Your run reports two uniformity numbers that look like the same measurement at
two times:

| number | 2026-08-03 | 2026-08-02 |
|---|---|---|
| `field_uniformity_at_sweep_start_pct` | 2.07% | 3.15% |
| `illumination_uniformity_pct` (brightest rung) | 6.66% | 9.63% |
| **after re-derivation with the corrected estimator** | **3.73%** | **4.57%** |

Read naively that says the field got ~3× worse during a six-minute sweep, in
both runs. It did not. Recompute uniformity directly from the stored frames,
subtracting each rung's matched dark, and the field is **flat**:

```
                          first rung → last rung      spread
2026-08-03, 12x12 blur      2.10%  →  2.47%          0.4 pp
2026-08-03, 30x30 blur     10.47%  → 10.64%          0.2 pp
2026-08-02, 30x30 blur     11.74%  → 11.36%          0.4 pp
```

**Your illumination is stable to a few tenths of a percentage point over the
whole sweep.** There is no drift to chase, in either run.

**Where the artifact comes from.** The gate at `d_ptc.py:158` does this:

```python
self.set_exposure(camera, max(low, 100))   # shortest exposure
frames = self.grab(camera, 4, settle_frames=2)
mean_frame = np.mean(frames, axis=0)       # RAW -- pedestal not subtracted
spread = (peak - floor) / mean(blurred)
```

It measures a **raw frame at the shortest exposure**. At 40 µs the mean is
503 DN of which ~126 DN is black-level pedestal — a constant that inflates the
denominator and shrinks the ratio. As the sweep brightens, the pedestal becomes
a smaller share and the *same physical field* appears to worsen. You can watch
it happen in the raw numbers: 1.565% → 2.376% across the sweep, with the
dark-subtracted field unchanged at 2.10% → 2.47%.

So the two numbers are not comparable: one is raw at minimum exposure, the other
is measured near saturation. The difference between them is pedestal dilution,
not physics.

**The more serious problem: absolute scale.** How non-uniform the field *is*
depends strongly on how hard you blur:

```
same frames, dark-subtracted:   12x12 blur -> 2.47%     30x30 blur -> 10.6%
```

Neither is contaminated by PRNU — 2% PRNU averaged over a 1024-pixel block is
0.06% — so this is real lamp structure that the coarse 12×12 grid (80×50-pixel
blocks) averages away. Some of the gap is also that peak-to-peak is an
extreme-value statistic that grows simply from having more blocks to sample, so
10.6% should not be treated as "the true value" either.

What *is* solid: **the field is materially worse than the 2.485% the aim view
reported while aiming.** The aim view and the sweep gate share this weakness.

**What this does to PRNU.** PRNU improved 2.530% → 2.135% between runs, and the
field genuinely improved alongside it (11.56% → 9.79% at matched blur). But the
measurement was never made on a 3% field, so:

- PRNU 2.135% remains an **upper bound**, not a measurement.
- Any extrapolation to "true" PRNU anchored on the *reported* uniformity figures
  is anchored on bad x-values and should be discarded.
- The surface fit still removes almost nothing (2.249% → 2.135%, 0.11 pp), which
  says the residual structure is not a smooth gradient — consistent with a
  diffuser texture or an off-axis source rather than simple vignetting.

**Both runs have since been re-derived** with the corrected estimators
(`camchar replay`), so the reports in the run directories now carry the numbers
below rather than the ones this section was written to explain:

| | 2026-08-02 | 2026-08-03 |
|---|---|---|
| illumination uniformity, as acquired | 9.63% | 6.66% |
| illumination uniformity, re-derived | **4.57%** | **3.73%** |

Both remain above the 3% the measurement assumes, so all seven DEGRADED rows
are still correct in both runs. The re-derivation changed no other metric on
the 2026-08-03 run; on the 2026-08-02 run it additionally *gained* the
missing-ADC-codes metrics, because that check has since moved from block B
(where it saw only dark frames, 13 distinct codes) to block D (where it sees
the photon-transfer sweep, 3919 codes). Retroactively acquiring a check the
run could not perform at the time is the clearest illustration of why raw
frames are kept.

Settling PRNU needs a genuinely flatter field **and** a uniformity readout you
can trust. The readout is now fixed; the field is not.

### Linearity

Linearity error runs **−5.85% / +0.98%** — large and strikingly asymmetric.
Measured source drift over the sweep was **−0.90%**, which accounts for perhaps
a sixth of the negative excursion. The remainder is unexplained by drift alone,
and the early-saturation mechanism from the 9.6% non-uniformity is the obvious
candidate: the bright part of the field turns over while the rest is still
responding, which bends the top of the curve downward.

---

## Session 7 — What to do next

With the above understood, these are your decisions rather than anyone's advice.
Ordered by how much they change what you can claim.

**1. Fix the uniformity readout before running anything else.** This is now
first, because every other illumination decision depends on a number that is
currently wrong. Three concrete defects, all in Session 6:

- The sweep-start gate measures a **raw** frame (pedestal included) at the
  **shortest** exposure, which dilutes the ratio and under-reports. It should
  subtract a matched dark.
- The gate and the final `illumination_uniformity_pct` are computed differently,
  so comparing them manufactures a "drift" that does not exist.
- The 12×12 block grid averages over 80×50-pixel blocks and misses real
  structure. A finer grid on the same frames gives 10.6% where the coarse grid
  gives 2.47%.

Until this is fixed, `camchar aim` will keep reporting ~2.5% for a field that is
nearer 10%, and you will keep aiming to a target you have already met on paper.

**2. Fix the dark-frame light leak.** Dark current came back at 408.8 e⁻/s while
the sensor was *colder* — ambient light entering the open C-mount during the 2 s
dark ramp. The fix that does not disturb your aiming: keep the LED **powered
continuously** and block it with an **opaque card upstream of the diffuser**,
plus a black cloth over the assembly and the room lights off. Never cap the
C-mount itself while the diffuser lives there. `scripts/leak_test.py` measures
the residual leak in about 30 seconds; you want the slope under 0.12 DN/s.

Note that `camchar check`'s darkness test will **not** catch this — it grabs
frames at whatever exposure the camera is already at, so a leak that only shows
at 2 s is invisible to it. That is worth fixing too.

**3. Then re-run and settle PRNU.** With 1 and 2 done, this becomes a real
measurement rather than an upper bound. PRNU is currently 2.135% and falling as
the field improves; the FPN SNR ceiling tracks it directly (39.5 → 46.8 between
the last two runs). That ceiling is what decides whether flat-fielding is
mandatory for your photometry.

**4. Re-measure read noise at higher gain.** Read noise of 0.737 DN is below the
1 DN threshold at which the measurement stops being valid; 6.351 e⁻ is a lower
bound. Raising the analog gain until the noise spans more than one code converts
it into an actual measurement. This also feeds back into everything else, since
K's uncertainty is 86% of read noise's error budget.

**5. Run the full profile.** Two things the quick profile skips are load-bearing
for photometry: the **Allan deviation** (the optimal averaging time — beyond it,
drift makes longer averaging actively worse) and **block F** (K versus gain, the
unity-gain point, the dynamic-range cost per dB), which is what item 4 and the
ADC-limit finding both need. Budget ~2.5 h, dominated by the 90-minute warm-up.

**6. Look at the dead-pixel cluster.** 1054 dead pixels, largest cluster 140 px
(was 1468 / 214 px last run — it *moved*, which already suggests debris rather
than a sensor defect). Clean the cover glass and re-run block C to confirm.

**7. Then decide on the integrating sphere.** Deliberately last, and the case is
now stronger than it was: the field is ~10% rather than the ~2.5% the tool
reported, and it is stable, so this is a fixed geometry problem rather than a
drift problem. If a corrected uniformity readout confirms ~10%, the diffuser is
not delivering a flat field and the sphere stops being an upgrade and becomes
the fix.

**8. MTF, if spatial imaging matters.** Needs only a printed slanted-edge target;
the estimator is implemented and tested. Independent of everything above, and
irrelevant to photometry.

---

## Paste this into a fresh conversation

> I have a camera characterization report at
> `~/projects/qlondike/qlabo/characterize/runs/Basler_acA1920-40um-22486298-20260803-154239/report.html`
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
