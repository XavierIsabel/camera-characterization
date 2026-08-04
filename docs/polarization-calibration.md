# Separating a polarization camera from its bench

For the Thorlabs CS505MUP1 (Sony IMX250MZR), run
`CS505MUP1-18658-20260803-211330`, 2026-08-03.

A DoFP polarization camera reports a **cross-class spread**: how much the four
micro-polarizer orientations differ in average response. On this run it was
**4.371%**, and that single number is the one that sets polarimetric accuracy.

It is also two different things added together, and only one of them belongs to
the camera:

- **Analyzer transmission mismatch** — the sensor's own. Fixed, and a
  calibration constant you measure once.
- **Polarization in the illumination** — the bench's. Changes whenever the
  diffuser, the source or the geometry moves.

Nothing in a single measurement can tell them apart. Both make the classes read
differently, in exactly the same way.

## Why it matters more than it looks

The Stokes parameters are *differences*:

```
S0 = I0 + I90 = I45 + I135      S1 = I0 - I90      S2 = I45 - I135
DoLP = sqrt(S1^2 + S2^2) / S0   AoLP = atan2(S2, S1) / 2
```

If two orthogonal analyzer channels have effective gains differing by ε, then
unpolarized light produces `S1 ≈ ε·S0` — a **false polarization signal
indistinguishable from a real one**. It is a frozen error, so it survives any
amount of averaging.

On this camera the random error at full well is 0.68% on DoLP, against a ~2.2%
false DoLP from the uncorrected 4.37% mismatch. The systematic already exceeds
a single frame's random error, so **averaging is pointless until it is
corrected**.

## The separating experiment

Rotate the camera about its optical axis and re-measure the per-class means.

- The **camera** term rotates *with* the sensor, so it stays put in class-index
  space.
- The **illumination** term is fixed in the lab frame, so it appears to rotate
  *against* the sensor.

Model, with φ the camera rotation and the sensor-frame class differences
`m1 = (I_A - I_D)/2`, `m2 = (I_B - I_C)/2` normalised to the frame mean:

```
m1(φ) = c1 + s1·cos2φ + s2·sin2φ
m2(φ) = c2 - s1·sin2φ + s2·cos2φ
```

`(c1, c2)` is the camera mismatch, `(s1, s2)` the illumination Stokes vector
normalised to S0. Three orientations give six equations for five unknowns
(the first orientation defines φ = 0, and the third angle need not be known).

**The orthogonal pairs fall out of the data** rather than needing the mosaic
convention: a Stokes signal must satisfy `I0 + I90 = I45 + I135`, so the two
pair-sums are equal and opposite once normalised. Measured: A+D = −1.947% and
B+C = +1.947%, which identifies A/D and B/C without assuming anything.

## Result

| | value | nature |
|---|---|---|
| illumination DoLP | **4.00%** at AoLP +80.9° (lab frame) | the bench |
| camera analyzer mismatch | **1.12%** | the camera |
| quadrature sum | 4.20% vs 4.37% measured | consistent |

**Four fifths of the apparent sensor non-uniformity was the bench.** A diffuser
at oblique incidence partially polarizes, and this one polarized the field by
4%.

Correcting the 1.12% drops the polarimetric systematic floor from ~2.2% to
**~0.6%**, which returns the measurement to where random noise dominates and
averaging works again.

### Random error, for reference

With K = 0.3817 DN/e⁻, read noise 2.00 e⁻, full well 10 687 e⁻, single frame:

```
sigma_AoLP = sqrt(2)·sigma_I / (2·DoLP·S0)      sigma_DoLP ≈ sqrt(2)·sigma_I / S0
sigma_I = sqrt(I + read_noise^2)                 [electrons]
```

| I per pixel | % of well | σ_DoLP | σ_AoLP @ DoLP=1 | @ DoLP=0.1 |
|---|---|---|---|---|
| 107 e⁻ | 1% | 6.97% | 2.00° | 19.96° |
| 2672 e⁻ | 25% | 1.37% | 0.39° | 3.92° |
| 10 687 e⁻ | 100% | 0.68% | 0.196° (3.4 mrad) | 1.96° |

Divide by √N for N averaged frames. **AoLP error scales as 1/DoLP** — weakly
polarized light has no preferred direction to find, which is physics rather
than a limitation of this camera.

**S3 (circular) is not measurable.** Linear analyzers alone cannot reach it; a
quarter-wave retarder would be required. "Stokes vector" here means
(S0, S1, S2, —).

## How solid this is

**What is confirmed.** The third orientation lands on the circle predicted by
the first two — measured radius 3.93% against a predicted 4.00%, agreement to
1.9%. That test uses only the radius, so it is independent of knowing the third
angle, and it is the result worth standing behind.

**What the rough angles cost.** The third rotation was estimated at "about 45°"
and fitted to −23.1°; that does not matter, because the fit solves for it. The
90° *does* matter, because the two-point split relies on the illumination term
flipping sign exactly. Refitting while assuming 90°+δ:

```
delta    camera DoLP   illum DoLP   illum AoLP     rms
 -15°        1.47%        3.91%       +73.8°    0.2698%
  -5°        1.18%        3.95%       +78.5°    0.1174%
   0°        1.12%        4.00%       +80.9°    0.0437%
  +5°        1.15%        4.08%       +83.4°    0.0279%
 +15°        1.43%        4.31%       +88.6°    0.1643%
```

The rms is a genuine well with its floor between 0° and +5°, rising 4–6× by
±15°, so the data says the rotation was accurate to roughly ±5° — and the
answers barely move across that range. **The camera mismatch is the most robust
of the three**, sitting near a minimum. The AoLP is the softest, tracking δ
almost one-for-one, which is expected: an error in how far you rotated maps
directly into where you think the polarization points.

**What would make it airtight.** A fourth orientation, which would
over-determine the problem and let both angles float freely. Or a marked mount
— degrees are enough, arcminutes are not needed. Neither is required for
separating the camera from the bench; both matter for absolute polarimetry
against a lab reference.

## Practical consequences

1. **The 1.12% is yours to keep.** Measure it once per camera, divide it out of
   the class means before computing Stokes parameters.
2. **The 4.00% is not.** Do not put it in a calibration file. Re-measure it, or
   better, remove it: a genuinely depolarizing source, or an integrating
   sphere, would take it toward zero.
3. **Check it whenever the bench moves.** One rotation pair is enough to
   re-split, and it costs two flat measurements.
