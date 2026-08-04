# Reading your camera report — a study plan

For run `Basler_acA1920-40um-22486298-20260803-180134` (2026-08-03, evening) —
the first run on a sealed, properly aimed bench. Two earlier runs are kept and
compared below, because the *changes* between them are the most instructive
thing here.

> **Read this first if you read the earlier version.** That version was written
> against a bench with a light leak and a 3.7% field, and it told you your
> binding constraint was a 2.1% precision floor from PRNU. **That is no longer
> true.** With the aperture capped for the dark blocks and the field aimed to
> 1.7%, PRNU measures **0.496%** and you are shot-noise-limited all the way to
> full well. Session 3 has been rewritten; the physics in it was right, but your
> camera is no longer on the wrong side of it.

The report is laid out for *consulting*. This plan is ordered for *learning* —
each session builds on the last, and every one is anchored to a number your
camera actually produced.

Work through it in a fresh conversation. A paste-ready prompt is at the bottom.

---

## Your numbers, in one place

Keep this open while you read; every session refers back to it.

| quantity | **Aug-03 pm (current)** | Aug-03 am | Aug-02 | status |
|---|---|---|---|---|
| system gain K | **0.11838 DN/e⁻** | 0.11604 | 0.11661 | ok |
| electrons per ADC code (1/K) | 8.448 e⁻/DN | 8.618 | 8.575 | |
| read noise (PTC intercept) | **6.227 e⁻** (0.737 DN) | 6.351 | 6.465 | ok |
| read noise, typical (median pixel) | 0.783 DN | 0.783 | 0.800 | **degraded** |
| read noise, RMS | 0.792 DN | 0.791 | 0.807 | |
| read noise, 99.9th percentile | 1.178 DN | 1.178 | 1.178 | |
| read-noise excess kurtosis | **3.89** | 3.82 | 3.12 | **not Gaussian** |
| noisy pixels | 1283 (0.0557%) | 1263 | 1003 | |
| hot pixels | 190 (0.0082%) | 190 | 387 | |
| dead pixels | **0** | **0** | **0** | never any — see Session 5 |
| full well | **33 520 e⁻** | 34 158 | 33 978 | ok |
| saturation | 3968 DN (96.9% of 4095) | 3964 | 3962 | ok |
| dynamic range | **5383 × = 74.62 dB** | 5379 = 74.61 | 5256 = 74.41 | ok |
| SNR max (shot-limited ideal) | **183.1** | 184.8 | 184.3 | ok |
| FPN SNR ceiling (1/PRNU) | **201.8** | 46.8 | 39.5 | never reached |
| sensitivity threshold | 12.97 e⁻ | 13.22 | 13.45 | ok |
| linearity error | −8.01% / +0.83% | −5.69% / +0.98% | −5.85% / +0.98% | ok — **the headline misleads, see Session 6** |
| **PRNU** (after surface fit) | **0.496%** | 2.135% | 2.530% | ok |
| PRNU (before surface fit) | 0.601% | 2.249% | 2.553% | |
| DSNU | 0.824 e⁻ | 0.845 | 0.853 | **degraded** |
| dark current | **4.28 e⁻/s at 40 °C** | ~~408.8~~ invalid | 7.0 at 52 °C | ok — first valid one |
| sensor temperature | 40.0 °C | 39.8 | 52.0 | |
| read/shot crossover | 38.8 e⁻ | 40.3 | 41.8 | |
| shot/FPN crossover | **40 724 e⁻** (above full well) | 2193 | 1563 | |
| **shot-limited share** | **78.7%** (58.7 dB of 74.6 dB) | 46.5% | 42.3% | |
| fixed pattern: row / column / pixel | 0.027 / 0.014 / 0.145 DN | 0.028 / 0.014 / 0.145 | 0.027 / 0.012 / 0.149 | |
| illumination uniformity | **1.68%** | 3.73% | 4.57% | **inside the 3% limit** |
| uniformity at sweep start | 1.95% | 2.07% | 3.15% | |
| source drift during run | **−0.062%** | −0.87% | −0.90% | |
| reference exposure | 5.91 ms | 0.41 ms | 0.41 ms | |
| Nyquist limit | 85.3 lp/mm | 85.3 | 85.3 | |

> **What changed between these runs, and what did not.** The camera is the same
> camera. Every improvement above came from the bench: capping the aperture for
> the dark blocks, putting a mechanical shutter on the LED instead of
> power-cycling it, and aiming the field to 1.7%.
>
> - **PRNU fell 5×** because illumination structure at pixel-adjacent scales is
>   indistinguishable from PRNU by construction. Session 3.
> - **Dark current is finally a measurement.** The Aug-03 am figure of 408.8 e⁻/s
>   at 39.8 °C was impossible — dark current *falls* as a sensor cools — and was
>   ambient light through an uncapped C-mount, integrated over a 2 s ramp. With
>   the aperture capped it reads **4.28 e⁻/s at 40 °C**. Session 5.
> - **Source drift fell 14×**, from −0.87% to −0.062%, because the LED now stays
>   powered behind a shutter rather than being switched off and on. Every "on"
>   used to start a thermal transient that the sweep then recorded as drift.
> - **Five of seven DEGRADED rows cleared.** Two remain, both real sensor
>   physics rather than bench problems. Session 6.
>
> Values are read from `metrics.json` / `figures.json`. Earlier versions of this
> table recorded excess kurtosis as 2.91 (it was 3.12, now 3.89) and omitted
> dead pixels entirely.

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

**Your numbers:** read/shot crossover at 38.8 e⁻ (= 6.227²), shot/FPN crossover
at 40 724 e⁻ (= 1/0.0049554²). Derive both yourself from the table above — and
notice that the second one is *above your full well of 33 520 e⁻*, which is the
whole subject of Session 3.

---

## Session 3 — The frozen terms, and why averaging has a floor

**Goal:** understand the single most consequential fact about your camera.

PRNU and DSNU are *identical in every frame*. Averaging attacks only what
changes, so a frozen error survives any number of stacked frames. Above the
shot/FPN crossover your SNR stops at **1/PRNU**, no matter how bright the
scene, how long the exposure, or how many frames you stack.

That ceiling is real and the physics is unchanged. What changed is where your
camera sits relative to it.

### The ceiling is now above your head

| | Aug-02 | Aug-03 am | **Aug-03 pm** |
|---|---|---|---|
| PRNU | 2.530% | 2.135% | **0.496%** |
| FPN SNR ceiling = 1/PRNU | 39.5 | 46.8 | **201.8** |
| shot/FPN crossover | 1563 e⁻ | 2193 e⁻ | **40 724 e⁻** |
| full well | 33 978 e⁻ | 34 158 e⁻ | **33 520 e⁻** |

**The crossover is now above full well.** Put the two numbers side by side:

```
shot/FPN crossover   40 724 e⁻     PRNU would take over here
full well            33 520 e⁻     but you saturate here first
```

You run out of well before PRNU ever becomes the dominant noise term. The same
statement in SNR terms:

```
SNR max (shot ideal, at full well)   183.1     what you actually reach
FPN SNR ceiling (1/PRNU)             201.8     the ceiling you never touch
```

**Your camera is shot-noise-limited across its entire usable range.** There is
no PRNU floor on your precision, because you cannot get bright enough to hit
one.

### What that means for photometry

The earlier version of this section said flat-fielding was mandatory and that
2.1% was your binding constraint. On this bench neither holds:

- **Flat-fielding is now optional.** It cannot lift you above the shot-noise
  limit, and the shot-noise limit is what you already have. It remains worth
  doing for *spatial* work — a per-pixel gain map still removes fixed structure
  from an image — but it will not improve photometric precision.
- **Your precision is now set by how many electrons you collect**, which is the
  position every camera wants to be in. Collect μ<sub>e</sub> electrons and your
  precision is 1/√μ<sub>e</sub>, full stop.
- **DSNU (0.824 e⁻) still matters at the faint end.** It is frozen too, so it
  survives averaging, and at low signal it is a larger fraction of what you
  measured. It is small in absolute terms and does not move the crossover, but
  it is the reason a dark-frame subtraction is still worth doing even when
  flat-fielding is not.

### What actually bought this

Nothing about the camera changed. PRNU fell 5× because the *measurement* stopped
being contaminated:

```
illumination uniformity   4.57%  ->  3.73%  ->  1.68%
PRNU                      2.530% ->  2.135% ->  0.496%
```

Illumination structure at pixel-adjacent spatial scales is indistinguishable
from PRNU by construction — both are "this pixel reads higher than that one".
A 4.6% field put roughly 2% of false PRNU into the estimate. This is the single
most important lesson available from these three runs: **most of what looked
like a sensor limitation was a bench limitation**, and it took a corrected
estimator to see it.

**In the report:** the *SNR against signal level* chart. The measured curve now
tracks the dashed physics limit essentially all the way to saturation, and the
flat-fielded curve sits almost on top of it — that near-coincidence *is* the
finding.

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

> Shot-noise-limited from 39 to 33 520 e⁻, which is 59 dB of a 75 dB total range (79%).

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
- **σ_read** — read noise, in electrons RMS. Yours: 6.227 e⁻. Constant: it does
  not care how much light there is.
- **μ_e** — the mean signal, in electrons. The shot-noise term is *literally*
  μ_e, with no coefficient, because for a Poisson process the variance equals
  the mean (Session 1). This is why the ruler works.
- **I_d** — dark current, in e⁻/s. Yours: **4.28** at 40 °C, and this is the
  first run where that number is trustworthy.
- **t** — exposure time, in seconds. Your reference exposure: 409 µs.
- **PRNU** — photo response non-uniformity, a dimensionless *fraction*
  (0.496% = 0.004955). It multiplies μ_e, which is why its term is quadratic.
- **DSNU** — dark signal non-uniformity, in electrons. Yours: 0.824.

### Deriving your two crossovers

A crossover is where two terms are equal. Set them equal and solve.

**Read = shot.** Set σ_read² = μ_e:

μ_e = σ_read² = 6.227² = **38.8 e⁻**  ✓ (report: 38.779)

Note how odd and elegant this is — the crossover *in electrons* is numerically
the read noise *squared*, because shot variance is μ_e itself.

**Shot = PRNU.** Set μ_e = (PRNU·μ_e)². Divide both sides by μ_e:

1 = PRNU²·μ_e  ⟹  μ_e = 1/PRNU² = 1/0.0049554² = **40 724 e⁻**  ✓ (report: 40 724.0)

### Where 79% comes from

The shot-limited band runs from 38.8 e⁻ up to — and this is the new part — not
the crossover, but **full well**, because the crossover is above it. You cannot
operate past saturation, so the band is clipped there:

33 520 / 38.8 = 864×

Converted to decibels — and dB for an amplitude-like ratio is 20·log₁₀(ratio):

20·log₁₀(864) = **58.7 dB**  ✓ (report: 58.734)

The total dynamic range is full well divided by read noise:

20·log₁₀(33 520 / 6.227) = 20·log₁₀(5383) = **74.62 dB**  ✓

Share: 58.73 / 74.62 = **78.7%**  ✓

### Why 79% is high, and what still limits the rest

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
| read noise halved (6.23 → 3.11 e⁻) | **1.88×** | 1 e⁻ |
| PRNU halved (0.50% → 0.25%) | **1.23×** | 33 520 e⁻ |
| full well doubled (34k → 68k e⁻) | **1.000×** | — |
| dark current halved (4.28 → 2.14 e⁻/s) | **1.000×** | — |

Two of the four are **exactly 1.000** — perfectly flat lines. That is not a
rounding artifact, and both have clean explanations you should be able to
reproduce:

**Why "PRNU halved" now buys so little.** On the earlier benches this was worth
1.88×; here it is 1.23×. PRNU is no longer the binding term at any signal level
you can reach, so halving it mostly improves a ceiling you never touch. That
drop from 1.88× to 1.23× is the clearest single number showing the camera moved
out of the FPN-limited regime.

**Why "full well doubled" buys precisely nothing.** At the bright end your SNR
would be set by PRNU rather than by how many electrons you collected:

SNR_FPN = μ_e / (PRNU·μ_e) = 1/PRNU = 1/0.004955 = **201.8**

μ_e *cancels*. The signal appears in the numerator and the denominator and
divides out. So SNR at the bright end is a constant — 201.8 — regardless of well
depth. Doubling the well lets you collect more electrons into the same fixed
percentage error. You buy nothing. This is Session 3's frozen-term argument
arriving as a hard number.

**Why "dark current halved" buys precisely nothing.** At your reference exposure
of 409 µs the accumulated dark charge is

I_d · t = 4.28 e⁻/s × 5.91×10⁻³ s = **0.0253 e⁻**

(the report carries exactly this as `dark_shot_crossover_e` = 0.0028624). Compare
it against the read-noise variance of 40.3 e⁻². It is four orders of magnitude
too small to matter. Dark current would only start to compete when I_d·t ≳
σ_read², i.e.

t ≳ 38.8 / 4.28 ≈ **9.1 seconds**

Cooling this camera is pointless for sub-second work and becomes the dominant
consideration for multi-second exposures. That threshold — 6 s — is the number
to remember, not "dark current is 7 e⁻/s".

### The one number that reframes the report

Your report quotes **SNR max = 183.1** and, separately, **FPN SNR ceiling = 201.8**.
Both are correct and they are not the same thing:

- 183.1 = √33 520 — the shot-noise ideal at full well. What you would get if
  every pixel had identical sensitivity.
- 201.8 = 1/PRNU — the ceiling a single **uncorrected** frame runs into.

**The ideal is now *below* the ceiling.** The gap has inverted: you reach the
shot-noise limit before PRNU ever constrains you. That factor is precisely what flat-fielding
is what flat-fielding would have recovered on the earlier benches. On this one
there is nothing left for it to recover photometrically, which is the whole
result of Session 3.

**In the report:** the *Operating plane* heatmap and the *Counterfactual*
overlays.

---

## Session 5 — The dark side

**Goal:** understand what the camera contributes before any light arrives.

### Your read noise is four numbers, not one

This is the first thing to internalise. The report carries all four deliberately:

| number | value | what it is |
|---|---|---|
| `read_noise_dn` | 0.737 DN | from the photon-transfer intercept; the one converted to 6.227 e⁻ |
| `read_noise_typical_dn` | 0.783 DN | **median** per-pixel temporal σ — "the quiet majority" |
| `read_noise_rms_dn` | 0.791 DN | quadrature mean — "pulled upward by the tail" |
| `read_noise_p999_dn` | 1.178 DN | the 99.9th percentile pixel |

If read noise were a single clean Gaussian population, the median and the RMS
would agree and the 99.9th percentile would sit about 3.3× σ above the mean.
Yours don't behave that way — the 99.9th percentile is **1.51×** the typical
pixel. Some pixels are markedly worse than the headline number admits.

### Excess kurtosis 3.89 — what it means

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

Yours is **3.89**, meaning κ ≈ 6.89 — more than double Gaussian. Your read
noise is emphatically *not* one Gaussian population. It has now measured 3.12,
3.82 and 3.89 across three runs on three different bench setups, which is what
a genuine sensor property looks like: it does not care what you do to the lamp.

> The study plan originally recorded this as 2.91. That was wrong: the three
> runs measured 3.12, 3.82 and 3.89.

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
| row | 0.0273 DN |
| column | 0.0137 DN |
| pixel | 0.1453 DN |
| **total** | **0.1485 DN** |

Check that they combine in quadrature — noise sources add as *variances*, so
you add the squares and take the root:

√(0.0273² + 0.0137² + 0.1453²) = **0.1485 DN** ✓

The per-pixel term's share of the total variance:

0.1453² / 0.1485² = **95.8%**

**What this rules out.** Row and column structure is what a cheap calibration can
fix — a per-column offset table is 1920 numbers and is a standard sensor
correction. Yours would address 0.0137² / 0.1485² ≈ **0.9%** of the variance.
Effectively nothing. The noise is in individual pixels, so only a **full
per-pixel map** — 2.3 million numbers, i.e. real flat-fielding and dark-frame
subtraction — will touch it.

### Dark current, and why the temperature tag is not optional

The raw measurement is a slope: **0.5069 DN/s**. Divide by K to get electrons:

0.5069 DN/s ÷ 0.11838 DN/e⁻ = **4.28 e⁻/s** ✓

Dark current roughly **doubles every 6–8 °C** — it is thermally generated
charge, so it follows an approximately exponential law in temperature. Your
sensor was at **52 °C**, which is hot (it is an uncooled camera in a warm-up
state). A reading of 7.0 e⁻/s at 52 °C would be perhaps 1.5–2 e⁻/s at 30 °C.

That factor is why a dark-current number without a temperature is meaningless —
it is not a property of the camera, it is a property of the camera *at a
temperature*. This is exactly the bug that section 9a of the design doc
describes: camchar was calling the wrong temperature method and silently
dropping the tag, and every synthetic test passed anyway.

### The defect geometry — and the defects that were never there

The count is the least interesting thing about a defect population; the geometry
matters more. But the first question is whether the population is real at all,
and here it was not.

| class | Aug-02 | Aug-03 am | Aug-03 pm |
|---|---|---|---|
| hot | 387 (0.017%) | 190 | **190** (0.008%) |
| noisy | 1003 (0.044%) | 1263 | **1283** (0.056%) |
| dead — as first reported | 1468, largest cluster 214 px | 1054, cluster 140 px | 0 |
| **dead — corrected** | **0** | **0** | **0** |

Hot and noisy pixels are **isolated and scattered**, which is what individual
silicon defects look like: randomly distributed, a couple of pixels at most in
any group, and stable across runs. That stability is what a genuine sensor
property looks like — it does not care what you do to the lamp.

**The dead pixels were not dead.** The count went 1468 → 1054 → 0 as the optical
path was rearranged, which already ruled out silicon: a fixed defect cannot
move. Tracing the specific pixels settled it — the ones flagged on Aug-02
measured **100.1%** and **99.8%** of median response in the two later runs.

The distribution is the clincher:

```
Aug-02 "dead" population, as a fraction of median response:
  min 0.297 | median 0.428 | 95th 0.493 | max 0.500

count below each threshold:      Aug-02   Aug-03 am   Aug-03 pm
  0.50  (the old rule)             1469        1054           0
  0.30                                4          12           0
  0.20                                0           0           0
```

**Nothing in any run responds below 29.7% of median.** A dead pixel — broken
photodiode, blocked microlens — returns close to nothing. The flagged population
piles up against the 0.50 cut, which is the signature of an arbitrary threshold
slicing the tail of a continuous distribution rather than finding a separate
population of broken pixels.

What pushed that tail across the line was **dust shadows and illumination
structure**. A pixel returning half the light of its neighbours is working
perfectly; it is in a shadow. The threshold is now 0.2, and all three runs
report zero, which is the truth about this sensor.

Why the geometry still matters, for when a defect *is* real: a scattered dead
pixel is trivially repaired by interpolating from its neighbours, which are all
good. A 200-pixel connected region has interior pixels with **no** good
neighbours, so interpolation invents data there rather than recovering it. Mask
those, do not repair them.

### A quiet finding you should not miss

From the report's headroom block:

> **read noise in codes — 0.737 DN.** "Should exceed about 1 DN. Below that the
> ADC cannot resolve the noise, and measured read noise becomes a lower bound."

Your read noise is **below its own validity threshold**. The converter's step
size (8.448 e⁻ per code) is coarser than the noise it is trying to measure, so
the distribution is being rounded flat. **6.227 e⁻ is a lower bound, not a
measurement.** The true value could be lower; it is unlikely to be higher.

The fix is mechanical: raise the analog gain until read noise spans more than
one code, then measure. Block F (`K` vs gain, unity-gain point) is exactly the
machinery for this, and it is in the full profile you have not yet run.

**In the report:** *Dark behaviour*, and the *Fixed-pattern noise by spatial
frequency* chart.

---

## Session 6 — Uncertainty, and why two rows say DEGRADED

**Goal:** be able to defend or attack any number in the report.

### Five of the seven cleared

On the earlier benches, seven rows carried the DEGRADED chip. On this one, two
do:

| row | Aug-02 | Aug-03 am | **Aug-03 pm** | why |
|---|---|---|---|---|
| full well | degraded | degraded | **ok** | illumination now 1.68% |
| saturation | degraded | degraded | **ok** | same |
| dynamic range | degraded | degraded | **ok** | same |
| total range (dB) | degraded | degraded | **ok** | same |
| SNR max | degraded | degraded | **ok** | same |
| read noise, typical | degraded | degraded | **degraded** | excess kurtosis 3.89 |
| DSNU | degraded | degraded | **degraded** | ±2%, inherits K |

The five that cleared all shared one cause, and the report stated it identically
on each:

> illumination varies by 9.6% across the analysis region, above the 3% this
> measurement assumes. The brightest pixels saturate first, so the variance
> turns over early and this figure is biased LOW.

Note the report said **LOW**, not "±something". That is deliberate and it is the
right call: a known one-sided bias is not an uncertainty. Widening the error bar
would imply the true value might be *higher*, which it could not be. State the
direction instead — and then, when the bench is fixed, the flag simply goes away
rather than the number quietly shifting inside a bar that was always too wide.

**The two that remain are not bench problems and will not clear:**

- **read noise, typical** — excess kurtosis 3.89 means the per-pixel noise is
  not one Gaussian population. A median hides an RTS subpopulation, so the row
  is flagged to send you to the 99.9th percentile alongside it. This is a
  property of the silicon; it measured 3.12, 3.82 and 3.89 across three
  completely different bench setups.
- **DSNU** — flagged at ±2%, which it inherits from K, since it is an
  electron-denominated quantity and K divides into it.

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

- **μ_sat** — the saturation level (3968 DN, or 33 520 e⁻).
- **σ_read** — read noise (0.737 DN, or 6.227 e⁻).
- **K** — system gain, 0.11838 DN/e⁻.

**K cancels exactly.** Dynamic range never needed K at all — it is a ratio of
two DN measurements.

Now the numbers. Individually:

- full well: ±643 / 33 520 = **±1.92%**
- read noise: ±0.129 / 6.227 = **±2.07%**

If these were independent, the ratio's uncertainty would be

√(1.92² + 2.07²) = **±2.82%**

The report instead gives ±42.12 / 5383 = **±0.78%** — about **3.6 times
smaller**. That entire factor is K cancelling. And in decibels:

20·log₁₀(1.0078) = **0.068 dB** ✓

Two numbers each known to ±2% yielding a ratio known to ±0.75% looks impossible
until you notice they share their dominant error term.

### Your full well is the ADC's limit, not the well's

Full well of 33 520 e⁻ is roughly double the IMX249 datasheet figure, which
should make you suspicious. Check it:

- ADC range: 4095 codes × 8.448 e⁻/DN = **34 593 e⁻**
- Measured saturation: 3968 DN × 8.448 e⁻/DN = **33 520 e⁻** = full well ✓

The sweep saturated at 96.8% of the available codes. **You measured where the
converter ran out of numbers, not where the pixel ran out of capacity.** The
electron well may well be deeper; at this gain setting you cannot see past the
ADC to find out.

This is a real result, not an error — it tells you that at this gain you are
*converter-limited*, and that lowering the gain would trade read-noise
resolution for access to the rest of the well. Block F maps that trade-off.

### The illumination story — resolved, and worth keeping

This section has been rewritten twice, and both rewrites are part of the lesson.

**First framing (wrong):** the report said the field degraded from 2.07% to
6.66% during a six-minute sweep. It had not. Every uniformity estimator divided
peak-to-peak by a mean that still contained the ~126 DN black-level pedestal —
a constant carrying no lamp structure, so it inflated the denominator only. The
gate measured at the shortest exposure and the reported figure near saturation,
so the *same* field read flatter at the faint end. Dark-subtracted, it was flat
to 0.4 percentage points across the whole sweep.

**Second framing (right, but on a bad bench):** with the estimator corrected,
the field re-derived to 3.73%, still above the 3% the method assumes. PRNU at
2.135% remained an upper bound.

**Now:** with the aperture capped for the dark blocks and the field aimed on a
trustworthy readout, all three numbers agree and all three are inside the limit:

| | Aug-02 | Aug-03 am | **Aug-03 pm** |
|---|---|---|---|
| aim view, before the run | — | — | **1.71%** |
| gate at sweep start | 3.15% | 2.07% | **1.95%** |
| reported (brightest rung) | 4.57% | 3.73% | **1.68%** |

Those three now agree because they are **the same estimator**. Previously they
were three different implementations that disagreed by more than the 3% limit
they were all compared against — so a field could be aimed to "2.5%",
pre-flighted as fine, and gated at something else entirely.

The agreement also answers a question that could not be answered this morning:
**capping and uncapping the C-mount did not disturb the diffuser.** The field
was aimed at 1.71% with the cap off, capped for blocks B and C, uncapped, and
gated at 1.95%. That makes cap-for-the-dark-blocks a safe standard procedure,
and it is the only way to get an honest dark ramp.

### What this did to PRNU

| | Aug-02 | Aug-03 am | **Aug-03 pm** |
|---|---|---|---|
| illumination uniformity | 4.57% | 3.73% | **1.68%** |
| PRNU before surface fit | 2.553% | 2.249% | **0.601%** |
| PRNU after surface fit | 2.530% | 2.135% | **0.496%** |
| removed by the fit | 0.023 pp | 0.114 pp | **0.106 pp** |

**PRNU fell 5× and the camera did not change.** Illumination structure at
pixel-adjacent spatial scales is indistinguishable from PRNU by construction —
both are "this pixel reads higher than its neighbour" — so a 4.6% field wrote
roughly 2% of false PRNU into the estimate.

This is the most useful thing in the whole study plan: **most of what looked
like a sensor limitation was a bench limitation.** The first report implied a
2.5% precision floor that would make flat-fielding mandatory for photometry.
It was an artifact of the measurement, and it took a corrected estimator plus a
sealed bench to see that.

One caution against over-reading it in the other direction. The surface fit now
removes 0.106 pp of 0.601 pp — about 18%, against under 1% on the earlier runs.
That is expected: a genuinely flat field leaves less smooth structure for a fit
to find. But it does mean the reported 0.496% is a *corrected* number on a small
quantity, so treat it as "under about 0.6%" rather than as three significant
figures.

### Linearity — investigated, and it is not where it looked

Everything else improved; linearity went from −5.69% to **−8.01%**. Investigating
it changed the interpretation completely, and the first version of this section
had it backwards.

**Exposure quantization is not the cause.** Requested equals accepted to 0.000%
across all 24 rungs, so the camera is honouring the sweep exactly.

**The faint end is the linear part.** Local slope between consecutive rungs:

```
  6% of saturation   0.306122 DN/µs    +0.00%   (reference)
 12%                 0.308088          +0.64%
 23%                 0.307452          +0.43%
 35%                 0.307481          +0.44%   <- flat to here
 46%                 0.303524          -0.85%
 57%                 0.298839          -2.38%
 68%                 0.293705          -4.06%
 91%                 0.289493          -5.43%
```

Flat to ±0.8% from 6% to 35% of saturation, then falling steadily. Fit a line to
the faint points alone and the intercept is **−0.31 DN** — through the origin,
which is exactly what a well-behaved sensor does.

**The compression is at the bright end**, and it is smooth:

```
residual to a straight line   6.33%
residual to a quadratic       0.45%
```

Your response is a curve, not a line with an anomaly. That is soft-knee
compression as the well fills — ordinary sensor behaviour, and the reason the
variance turnover that locates full well sits where the response is already
4–5% compressed.

**So why does the report say −8.01% at the faint end?** Because it fits a single
straight line across a curved response. The line is pulled by the bright points,
so it over-predicts at the faint end, and the largest *relative* residual lands
on the smallest signal — 19 DN of misfit on a 237 DN reading is 8%. The number
is real arithmetic about a badly chosen model, not a defect at 6% of saturation.

### The report now says this directly

Three new rows decompose the headline, and across your three runs they say
something the headline actively hides:

| | Aug-02 | Aug-03 am | **Aug-03 pm** |
|---|---|---|---|
| linearity error (headline) | −5.85% | −5.69% | **−8.01%** |
| response compression | 5.85% | 5.68% | **4.71%** |
| irregularity after a quadratic | 0.38% | 0.47% | **0.73%** |
| linear to 1% up to | 53% | 55% | **51%** of saturation |

**The headline says the newest run is 40% worse. The physics says it is the
least compressed of the three.** Compression fell from 5.85% to 4.71%, the
residual after a smooth fit stayed under 1% in every run, and the range over
which a straight line holds to 1% is the same ~53% throughout.

Your sensor's linearity did not change. The −8.01% is the wider exposure span
(374× rather than 12.5×) pushing the faintest assessed rung further down, where
the same absolute misfit is a larger relative one.

Read the three together:

- **compression** is the knee itself, and does not depend on where a line was
  fitted — the honest description of the curve.
- **irregularity after a quadratic** separates what a calibration can fix from
  what it cannot. Under 1% here means one second-order correction handles your
  whole range.
- **linear to 1%** is the actionable one: below ~51% of saturation, linearity
  costs you nothing at all.

**What to do with it:**

- **Below ~35% of full scale you are linear to ±0.8%.** That is excellent, and
  it is where the earlier version of this section wrongly told you to be
  careful.
- **Above ~50%, expect progressive compression** reaching about 5% near
  saturation.
- **A single quadratic correction takes the whole range to 0.45%.** That is a
  real, cheap calibration if you need the top of the range.

The general lesson is the one the whole report is built on: a headline that
quotes the worst deviation from an assumed model tells you about the model as
much as the camera. The decomposition is where the physics is.

## Session 7 — What to do next

The three items that dominated the earlier version — fix the uniformity readout,
fix the light leak, settle PRNU — are **done**. What follows is what is actually
left, ordered by how much it changes what you can claim.

**1. Re-measure read noise at higher gain.** Now the largest known error in the
report. Read noise is 0.737 DN, below the one-code threshold at which the
measurement stops being valid, so **6.227 e⁻ is a lower bound, not a
measurement**. It has read 0.737 DN on every run because it is a property of the
sensor and the gain setting, not of the bench. Raising the analog gain until the
noise spans more than one code turns it into a real number — and since K's
uncertainty is 86% of read noise's error budget, this improves several things at
once. Needs **block F**, which the quick profile skips.

**2. Understand the faint-end linearity.** −8.01% is one rung at 6% of
saturation while everything above 23% is within ±0.9%. Worth an hour: it decides
whether you can do photometry below ~15% of full scale, and your dimmer lamp
means you now sweep a range where it shows.

**3. Run the full profile.** Two things it adds are load-bearing for photometry
and cannot be guessed from anything you have measured:
   - **Allan deviation** (block G) — the optimal averaging time. Beyond it,
     averaging longer makes results *worse*, and nothing else in the report
     hints at where that point is. Now that you are shot-noise-limited to full
     well, this is your remaining precision lever.
   - **Block F** — K versus gain, the unity-gain point, the dynamic-range cost
     per dB. Item 1 needs it.

   Budget ~2.5 h, dominated by the 90-minute warm-up. Your bench is now stable
   enough to be worth that time, which it was not this morning.

**4. Nothing to do — the dead pixels are settled.** They were never dead. The
threshold was 0.5× median, which calls a pixel in a dust shadow broken; the
pixels flagged on the first run measure 99.8% of median on the third, and
nothing in any run responds below 29.7%. The threshold is now 0.2 and all three
runs re-derive to zero. **Your sensor has no dead pixels.**

**5. Then the green and blue LEDs.** This is now genuinely worth doing, and it
was not this morning. PRNU is wavelength-dependent because absorption depth in
silicon runs ~0.1–0.3 µm at 450 nm against ~3 µm at 630 nm: blue PRNU is
dominated by surface effects — AR coating, microlens quality — and red by bulk
effects and inter-pixel diffusion. Measuring both separates two failure modes a
single wavelength confounds, and tells you whether one flat-field correction
transfers across your working bands.

   With PRNU at 0.5% you now have the precision to *see* a wavelength
   difference. At 2.5% it would have been buried in bench artifacts. Each LED
   needs its own aiming pass, since they will not share a spatial profile.

**6. An integrating sphere is now optional.** It was climbing the list this
morning when the field looked like a fixed 10% geometry problem. A diffuser
reaching 1.68% has answered that: the sphere would buy margin and convenience,
not a result you cannot otherwise get.

**7. MTF, if spatial imaging matters.** Needs a printed slanted-edge target; the
estimator is implemented and tested. Independent of everything above, and
irrelevant to photometry.

### The thing worth remembering from all of this

Between the first run and this one, **no camera property changed**. PRNU fell
5×, dark current fell 95×, source drift fell 14×, and five DEGRADED flags
cleared — entirely from capping an aperture, shuttering a lamp instead of
switching it, and fixing an estimator that divided by the wrong denominator.

The first report was not wrong about the camera. It was accurately reporting a
bench. Distinguishing those two is most of what characterization *is*.

---

## Paste this into a fresh conversation

> I have a camera characterization report at
> `~/projects/qlondike/qlabo/characterize/runs/Basler_acA1920-40um-22486298-20260803-180134/report.html`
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
