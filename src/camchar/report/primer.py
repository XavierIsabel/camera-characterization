"""The physics primer that ships beside every report.

The report tells you what your camera does. This tells you *why the
measurement works* -- which is a different question, and the one people
actually get stuck on. It is written for someone who has never characterized a
camera: intuition first, formalism second, every symbol named.

It is generated into each run directory alongside ``report.html`` so the two
travel together. A report that outlives the person who ran it is only useful if
the reasoning travels with it.
"""

from __future__ import annotations

from pathlib import Path

from camchar.report.styles import PAGE_CSS

EXTRA_CSS = """
.primer { max-width: 780px; }
.primer h2 { margin-top: 44px; padding-top: 18px; border-top: 1px solid var(--border); }
.primer p, .primer li { font-size: 15px; line-height: 1.65; }
.primer ul, .primer ol { max-width: 70ch; }
.analogy { background: var(--surface-1); border: 1px solid var(--border);
  border-left: 3px solid var(--series-1); border-radius: 8px; padding: 16px 20px;
  margin: 18px 0; }
.analogy h4 { color: var(--series-1); margin-bottom: 8px; }
.key { background: color-mix(in srgb, var(--series-1) 10%, transparent);
  border-radius: 8px; padding: 14px 18px; margin: 18px 0; font-size: 15.5px; }
.eq { background: var(--surface-1); border: 1px solid var(--border);
  border-radius: 8px; padding: 14px 18px; margin: 16px 0; overflow-x: auto;
  font-size: 16px; text-align: center; font-variant-numeric: tabular-nums; }
.eq .note { display: block; font-size: 12.5px; color: var(--muted);
  margin-top: 8px; text-align: left; }
dl.symbols { display: grid; grid-template-columns: auto 1fr; gap: 6px 16px;
  font-size: 14px; margin: 14px 0; }
dl.symbols dt { font-weight: 620; font-variant-numeric: tabular-nums; }
dl.symbols dd { margin: 0; color: var(--text-secondary); }
.wrong { border-left-color: var(--critical); }
.wrong h4 { color: var(--critical); }
.toc { background: var(--surface-1); border: 1px solid var(--border);
  border-radius: 10px; padding: 16px 22px; margin: 24px 0; }
.toc ol { margin: 8px 0 0; }
.backlink { display: inline-block; margin-bottom: 8px; font-size: 13px; }
"""

BODY = """
<a class="backlink" href="report.html">&larr; back to the report</a>
<p class="eyebrow">Camera characterization</p>
<h1>Why these measurements work</h1>
<p class="section-intro">
  The report tells you what your camera does. This explains why the measurement
  is possible at all &mdash; the physics underneath every number in it. No prior
  knowledge assumed; every symbol is named where it first appears.
</p>

<div class="toc"><strong>Contents</strong>
<ol>
  <li>Measuring electrons without a calibrated lamp</li>
  <li>The five noise sources, and how each one grows</li>
  <li>The frozen terms, and where averaging hits a wall</li>
  <li>Before any of it counts: is the digital chain honest?</li>
  <li>The dark frame: what the camera contributes with no light</li>
  <li>Where you sit against the limit, and what would move you</li>
  <li>Time: quantization, jitter, and how long to average</li>
  <li>The gain knob, and what binning really does</li>
  <li>Space: sampling, resolution, and what a correction is worth</li>
  <li>What every number carries: uncertainty</li>
</ol>
</div>

<h2>1. Measuring electrons without a calibrated lamp</h2>

<div class="analogy">
<h4>Rain on paving tiles</h4>
<p>Leave a grid of identical tiles out in steady rain. On average each catches
the same number of drops &mdash; say 100. Count them and you get 94, 107, 98,
112, 91. Nothing is wrong with the tiles or the rain. Drops arrive
<em>independently and at random</em>, and randomness has spread.</p>
<p>Leave them out ten times longer, averaging 10&thinsp;000 drops. The scatter
grows in absolute terms but <em>shrinks</em> relative to the total &mdash; and
there is an exact law behind it.</p>
</div>

<p>For events arriving independently at a constant average rate &mdash; rain on
tiles, clicks on a Geiger counter, <strong>photons on a pixel</strong> &mdash;
the counts follow a <strong>Poisson distribution</strong>, which has one
remarkable property:</p>

<div class="eq">&sigma;<sup>2</sup><sub>e</sub> = &mu;<sub>e</sub>
<span class="note">variance equals mean, for counts of independently arriving events</span></div>

<dl class="symbols">
  <dt>&mu;<sub>e</sub></dt><dd>average number of photoelectrons a pixel collects in one exposure</dd>
  <dt>&sigma;<sup>2</sup><sub>e</sub></dt><dd>variance of that count &mdash; the average of (actual &minus; average)<sup>2</sup></dd>
  <dt>subscript e</dt><dd>&ldquo;measured in electrons&rdquo;</dd>
</dl>

<p>Since standard deviation is the square root of variance, this also says
<strong>&sigma;<sub>e</sub> = &radic;&mu;<sub>e</sub></strong>. Collect 10&thinsp;000
electrons and the typical wobble is 100 &mdash; one percent. Collect 100 and it
is 10 &mdash; ten percent. That is why bright images look clean and dim ones look
grainy, and it has nothing to do with the camera. This is <strong>shot
noise</strong>, a property of light itself, and no camera can avoid it.</p>

<h3>The problem: cameras do not report electrons</h3>

<p>A photon frees an electron in silicon; the pixel accumulates electrons; at
readout the charge is amplified and digitized into a whole number &mdash; a
<strong>count</strong>, or DN. An unknown conversion factor sits in between:</p>

<div class="eq">DN = K &middot; (electrons) + offset
<span class="note">K is the system gain, in DN per electron &mdash; the exchange rate.
The offset is a deliberate pedestal so noise is not clipped at zero.</span></div>

<p>Without K, &ldquo;read noise = 0.75 DN&rdquo; is a statement about one
camera&rsquo;s internal units, comparable to nothing. With K it becomes 6.5
electrons &mdash; a physical quantity. The obvious way to find K is to shine a
<em>known</em> number of photons at the sensor, which needs a calibrated
photodiode traceable to a standards lab.</p>

<h3>The trick: light&rsquo;s randomness is already a ruler</h3>

<div class="analogy">
<h4>Counting money by weight</h4>
<p>A bag of coins weighs 500&thinsp;g. How many coins? You cannot say &mdash; it
could be 100 coins of 5&thinsp;g or 50 of 10&thinsp;g. <strong>Weight alone
cannot reveal the size of one coin.</strong></p>
<p>But weigh <em>many</em> bags, each filled by scooping blindly. They vary:
500, 486, 511, 495&thinsp;g. Bags of few heavy coins vary a lot &mdash; one coin
more or less is 10&thinsp;g. Bags of many light coins vary less. Same average
weight, different scatter.</p>
<p>If a bag holds on average N coins of weight w, then the average weight is
N&middot;w and the variance is N&middot;w<sup>2</sup>. Divide one by the other:
<strong>variance &divide; mean = w</strong>. The number of coins &mdash; the thing
you never knew &mdash; cancels out.</p>
</div>

<p>Now push the Poisson law through the conversion. The mean scales linearly
with K; the variance scales with K<sup>2</sup>, because variance is built from
<em>squared</em> deviations:</p>

<div class="eq">&mu;<sub>DN</sub> = K &middot; &mu;<sub>e</sub>
&nbsp;&nbsp;&nbsp;&nbsp;
&sigma;<sup>2</sup><sub>DN</sub> = K<sup>2</sup> &middot; &sigma;<sup>2</sup><sub>e</sub>
= K<sup>2</sup> &middot; &mu;<sub>e</sub></div>

<div class="eq">&sigma;<sup>2</sup><sub>DN</sub> &divide; &mu;<sub>DN</sub>
= K<sup>2</sup>&mu;<sub>e</sub> &divide; K&mu;<sub>e</sub> = <strong>K</strong></div>

<div class="key">
<strong>&mu;<sub>e</sub> cancels.</strong> The unknown &mdash; how many electrons
there actually were &mdash; divides itself out. Plot measured variance against
measured mean, in whatever arbitrary units the camera gives you, and
<strong>the slope of that line is the system gain</strong>. No calibrated source
required. Poisson statistics did the calibration.
</div>

<p>That plot is the <strong>photon transfer curve</strong>.</p>

<h3>Three details that make it valid</h3>

<p><strong>Both axes are lit minus dark.</strong> Subtracting the dark mean
removes the pedestal and dark current. Subtracting the dark variance removes
read noise, which contributes a constant variance whether or not light arrives
and would otherwise bias the slope. And each point&rsquo;s variance comes from
the <em>difference of two frames at the same setting</em>, which cancels fixed
pattern exactly &mdash; it is identical in both frames.</p>

<p><strong>The fit stops at 70% of saturation.</strong> The derivation assumed
the pixel responds linearly. Near a full well that fails: charge spills, the
response compresses, the variance turns over. Points above the ceiling are shown
but excluded.</p>

<p><strong>It is not circular reasoning.</strong> Mean and variance are
different questions about the same data &mdash; <em>how much</em> signal, and
<em>how lumpy</em> it is. Neither is computable from the other. The link between
them is a physical fact about light, imposed from outside the data. And the
method makes a prediction that could fail: the plot must be a straight line
through the origin. Nonlinearity, a flickering lamp, or correlated frames would
bend it. A circular argument cannot fail; this one can.</p>

<h3>Why K is upstream of nearly everything</h3>

<p>Every electron-denominated figure is something divided by K &mdash; read
noise, full well, DSNU, dark current. So K&rsquo;s uncertainty propagates into
all of them, which is why the read-noise error budget is usually dominated by K
rather than by the dark frames. Taking more dark frames would not help; measuring
K better would.</p>

<p>Dynamic range is the exception:</p>

<div class="eq">DR = full well &divide; read noise
= (&mu;<sub>sat</sub>/K) &divide; (&sigma;<sub>DN</sub>/K)
= &mu;<sub>sat</sub> &divide; &sigma;<sub>DN</sub></div>

<p><strong>K cancels.</strong> Dynamic range never depended on it, which is why
it can be quoted far more precisely than full well. This is also why the tool
bootstraps the whole derivation rather than propagating each formula separately:
resampling reproduces cancellations like this automatically, without anyone
having to notice they exist.</p>

<h2>2. The five noise sources, and how each one grows</h2>

<div class="analogy">
<h4>Weighing sand into a bucket</h4>
<ol>
<li><strong>The scale jitters</strong> by &plusmn;0.1&thinsp;g whether the bucket
is empty or full &rarr; <strong>read noise</strong>. Constant.</li>
<li><strong>Sand comes in grains</strong>, so &ldquo;the same&rdquo; pour gives
slightly different counts &rarr; <strong>shot noise</strong>. Grows as
&radic;amount.</li>
<li><strong>Sand leaks in from the ceiling</strong>, slowly, all the time
&rarr; <strong>dark current</strong>. Grows with <em>time</em>, not with how
much you poured.</li>
<li><strong>Buckets are not identical</strong> &mdash; one is 1% larger. Off by
10&thinsp;g at 1000&thinsp;g, but 0.1&thinsp;g at 10&thinsp;g &rarr;
<strong>PRNU</strong>. Grows <em>in proportion</em> to the amount.</li>
<li><strong>Each bucket starts with a little sand already in it</strong>,
different per bucket but always the same for a given one &rarr;
<strong>DSNU</strong>. Constant.</li>
</ol>
</div>

<div class="eq">
&sigma;<sup>2</sup><sub>total</sub> =
&sigma;<sup>2</sup><sub>read</sub> + &mu;<sub>e</sub> + I<sub>d</sub>t +
(PRNU &middot; &mu;<sub>e</sub>)<sup>2</sup> + DSNU<sup>2</sup>
</div>

<dl class="symbols">
  <dt>&sigma;<sub>read</sub></dt><dd>read noise, electrons</dd>
  <dt>&mu;<sub>e</sub></dt><dd>signal in electrons &mdash; appearing bare because for Poisson, variance equals mean</dd>
  <dt>I<sub>d</sub></dt><dd>dark current, electrons per second</dd>
  <dt>t</dt><dd>exposure time, seconds</dd>
  <dt>PRNU</dt><dd>pixel-to-pixel sensitivity spread, as a fraction</dd>
  <dt>DSNU</dt><dd>pixel-to-pixel offset spread, electrons</dd>
</dl>

<p><strong>Why variances add and not the noises themselves.</strong> Independent
random errors partly cancel &mdash; sometimes one is high while another is low.
They combine like the sides of a right triangle: 3 and 4 make 5, not 7.
Variances add; you take the square root at the end. This is also why
<strong>the largest term dominates so completely</strong>: 10 and 3 combine to
10.4, not 13.</p>

<h3>The only table that matters</h3>

<table>
<thead><tr><th>term</th><th>grows with</th><th>at 10&times; more light</th><th>at 10&times; longer exposure</th></tr></thead>
<tbody>
<tr><td>read noise</td><td>nothing</td><td>unchanged</td><td>unchanged</td></tr>
<tr><td>shot noise</td><td>&radic;signal</td><td>&times;3.2</td><td>&times;3.2</td></tr>
<tr><td>dark current</td><td>time</td><td>unchanged</td><td>&times;3.2</td></tr>
<tr><td>PRNU</td><td>signal</td><td><strong>&times;10</strong></td><td>&times;10</td></tr>
<tr><td>DSNU</td><td>nothing</td><td>unchanged</td><td>unchanged</td></tr>
</tbody>
</table>

<p>Read down the &ldquo;10&times; more light&rdquo; column. Signal rose tenfold.
Read noise and DSNU did not move, so they matter less. Shot noise grew, but only
3.2&times;, so it also matters less relative to signal. PRNU grew by the full
10&times;, so it matters <em>exactly as much as before, forever</em>. That column
is why more light helps at the faint end and stops helping at the bright end.</p>

<h3>Crossovers &mdash; one line of algebra each</h3>

<p><strong>Where read noise stops dominating.</strong> Set
&sigma;<sup>2</sup><sub>read</sub> = &mu;<sub>e</sub>, so
<strong>&mu;<sub>e</sub> = &sigma;<sup>2</sup><sub>read</sub></strong>. Below it,
the electronics are the problem; above it, light&rsquo;s own randomness is.</p>

<p><strong>Where PRNU takes over from shot noise.</strong> Set &mu;<sub>e</sub> =
(PRNU&middot;&mu;<sub>e</sub>)<sup>2</sup>. One &mu;<sub>e</sub> cancels, leaving
<strong>&mu;<sub>e</sub> = 1/PRNU<sup>2</sup></strong>.</p>

<p><strong>Dark current</strong> is the only term containing t, so it is a limit
on <em>exposure time</em>, not on scene brightness. Multiply
I<sub>d</sub>&middot;t and compare against your signal.</p>

<p>The report&rsquo;s crossover values are exactly these two formulas applied to
your measured numbers &mdash; you can check them with a calculator.</p>

<h3>Reading the noise-budget chart</h3>

<p>It shows, at every signal level, what fraction of total <em>variance</em> each
term owns. The widest band where you work is your problem; no arithmetic needed.
It stacks variance rather than RMS because variances are what add &mdash;
stacking RMS values would draw a total larger than the truth and make every band
look more important than it is.</p>

<h2>3. The frozen terms, and where averaging hits a wall</h2>

<div class="key">
The test that matters: <strong>does it change between frames, or is it identical
in every frame?</strong>
<br><br>
<strong>Changes</strong> &mdash; read noise, shot noise, dark shot noise. Average
N frames, divide by &radic;N.
<br>
<strong>Identical</strong> &mdash; <strong>PRNU and DSNU</strong>. Average a
million frames; they do not move.
</div>

<div class="analogy wrong">
<h4>The common mistake</h4>
<p>&ldquo;Read noise comes from the camera rather than the light, so it must be
fixed.&rdquo; It is not. Read noise is electronic jitter at readout &mdash;
freshly random in every frame, and it averages down like anything else random.
The dividing line is not camera-versus-light. It is
<em>changes-between-frames</em> versus <em>identical-every-frame</em>.</p>
<p>Similarly, dark current and DSNU both live in the dark but behave oppositely:
dark current generates electrons that arrive randomly, so it brings shot noise
that <em>does</em> average down; DSNU is the fixed offset <em>pattern</em>, and
never averages at all.</p>
</div>

<h3>Why there is a ceiling</h3>

<p>At the bright end PRNU dominates, so total noise is essentially
PRNU&middot;&mu;<sub>e</sub>, and:</p>

<div class="eq">SNR = &mu;<sub>e</sub> &divide; (PRNU &middot; &mu;<sub>e</sub>)
= <strong>1 &divide; PRNU</strong></div>

<p><strong>&mu;<sub>e</sub> cancels.</strong> The signal vanishes from the
answer. SNR normally improves with signal &mdash; that is the point of
collecting light. Here it stops depending on signal at all, because the error
grows in exact proportion to the thing being measured. A 1% PRNU caps SNR at
100; a 2.5% PRNU caps it at 40. More light will not move it. Neither will more
averaging, because the pattern is frozen.</p>

<h3>When it bites, and when it does not</h3>

<p>PRNU is a <em>spatial</em> error, not a temporal one. A pixel that is 1.8%
too sensitive is <em>always</em> 1.8% too sensitive &mdash; a fixed per-pixel
scale error rather than noise in the usual sense.</p>

<p>It hurts when you <strong>compare different pixels</strong>: measuring field
uniformity, imaging a sample where structure and pixel pattern get confused, or
tracking a target that moves across the sensor.</p>

<p>It largely <strong>cancels in a ratio taken on the same pixels</strong>:
transmission as I<sub>sample</sub>/I<sub>reference</sub>, or any before/after
comparison with fixed geometry. The offending pixel is high in both numerator and
denominator. <strong>PRNU is therefore far less damaging to ratio photometry than
the raw ceiling suggests</strong> &mdash; provided the sample does not shift the
illumination pattern.</p>

<h3>Frozen means removable</h3>

<p>Random noise can never be removed, only averaged. Frozen error can be measured
once and taken out.</p>

<ul>
<li><strong>DSNU is additive</strong> &mdash; a fixed offset per pixel. So you
<strong>subtract a dark frame</strong>: many frames with no light, averaged, then
subtracted.</li>
<li><strong>PRNU is multiplicative</strong> &mdash; a fixed gain error per pixel.
So you <strong>divide by a flat field</strong>: uniform illumination, averaged,
normalised to its mean.</li>
</ul>

<p><strong>Corrections are imperfect, and the imperfection is what limits you.</strong>
A flat field is itself measured and carries its own noise, so dividing by a noisy
map injects noise into every frame &mdash; hence flats built from many averaged
frames. What survives is the <strong>residual</strong>, which is the number that
actually matters. It is measured by building the correction from one set of
frames and applying it to an <em>independent</em> set; correcting frames with a
map derived from themselves divides out their temporal noise too and reports a
residual no real measurement could reproduce. Corrections also have a shelf life,
drifting as the sensor warms and the lamp ages.</p>

<h3>Reading the SNR chart</h3>

<ul>
<li><strong>Dashed line</strong> &mdash; the physics limit, &radic;&mu;<sub>e</sub>.
No camera can sit above it.</li>
<li><strong>Solid measured curve</strong> &mdash; below the limit at the faint end
(read noise), meeting it in the middle (shot-limited), then flattening at the
right. That flattening <em>is</em> the ceiling.</li>
<li><strong>Flat-fielded curve</strong> &mdash; keeps climbing where the measured
one flattens.</li>
</ul>

<div class="key">
The gap between the first two is what the hardware costs you. The gap between the
second and third is what correction recovers. Everything the report implies about
upgrades is visible in those two gaps.
</div>

<h2>4. Before any of it counts: is the digital chain honest?</h2>

<p>Everything in sections 1 to 3 assumes one thing: that the number the camera
hands you is a faithful, linear representation of the charge in the pixel. If
that assumption fails, every downstream figure is still computable, still
plausible, and wrong. This is why the integrity checks are a <strong>hard
gate</strong> &mdash; a failure stops the run rather than adding a footnote.</p>

<div class="analogy">
<h4>Weighing on a broken scale</h4>
<p>You can measure a hundred objects on a scale with a stuck needle, compute
means and standard deviations, and produce a beautiful table. Every number will
be arithmetically correct and none will be about the objects. Nothing downstream
can detect it, because the data look entirely reasonable.</p>
</div>

<h3>Bit alignment</h3>

<p>A 12-bit sensor delivers its values inside a 16-bit container, and there are
two conventions for where the bits sit: <strong>right-justified</strong> (values
run 0&ndash;4095) or <strong>left-justified</strong> (the same values shifted up
four places, running 0&ndash;65520 in steps of 16). Read one as the other and
every measurement is off by a factor of 16 &mdash; which is a perfectly plausible
gain, so nothing looks wrong.</p>

<p>The check counts how many bits actually vary. A dark frame at low gain
legitimately occupies a small part of the range, so few active bits is not
automatically a fault; what matters is whether the <em>occupied</em> bits sit
where the declared depth says they should.</p>

<h3>Black-level clipping &mdash; the one that fakes a good result</h3>

<p>Read noise is symmetric: individual pixels land above <em>and below</em> the
average. If the pedestal is at or near zero, the below-average half has nowhere
to go &mdash; the sensor cannot report a negative count &mdash; so it piles up at
zero.</p>

<div class="wrong analogy">
<h4>Why this is worse than an obvious failure</h4>
<p>A clipped distribution is <em>narrower</em> than the real one, so measured
read noise comes out <strong>low</strong>. Low read noise looks like a good
camera. On the reference sensor as delivered, the black level was 0.0, 100% of
dark pixels read exactly 0, and apparent read noise was <strong>0.003
counts</strong> &mdash; a superb figure, and pure fiction.</p>
</div>

<p>Three things are checked together, because the mean alone cannot reveal it:
what fraction of pixels sit exactly at the floor, how many standard deviations
of headroom the mean has, and the <strong>skew</strong> of the distribution.
Clipping makes a symmetric distribution asymmetric, and that asymmetry is the
fingerprint. The fix is mechanical &mdash; raise the pedestal until the noise
has room &mdash; so the pipeline applies it and restores the original setting
afterwards.</p>

<h3>Missing ADC codes</h3>

<p>A healthy converter, swept across its range, visits every code. Codes that
are never visited indicate differential non-linearity: the converter's steps are
not all the same size, so some values are unreachable and the response has
invisible stairsteps in it.</p>

<p>The trap is that <em>gap-counting cannot tell you why a code is missing</em>.
A code is unvisited either because the converter cannot produce it, or because
the ramp never went there. With no lamp, a &ldquo;ramp&rdquo; of dark frames
plus a few hundred hot pixels stretches its span across thousands of codes while
visiting almost none of them, and a naive check reports a broken converter on
perfectly good hardware. So the check first asks <em>where the bulk of the
samples sits</em>: if 99% of them occupy a small part of the claimed span, the
span was set by outliers rather than by a sweep, and the honest answer is
<strong>NOT ASSESSED</strong> rather than a verdict.</p>

<h3>Test-pattern fidelity</h3>

<p>Most sensors can generate a fixed synthetic image internally, downstream of
the pixels but upstream of everything else. Capture it twice: if the two frames
are <strong>bit-identical across every pixel</strong>, the transport, the
unpacking and the driver are not altering data in flight. It cannot tell you
anything about the sensor &mdash; it never reaches the sensor &mdash; but it
isolates a whole class of faults so they cannot be confused with sensor
behaviour later.</p>

<h2>5. The dark frame: what the camera contributes with no light</h2>

<p>Cap the lens and take a frame. It is not blank, and everything in it is the
camera talking about itself. Three distinct things live there, and they are
separated by <em>how they behave</em>, not by how they look.</p>

<div class="eq">what a dark frame contains =
pedestal + dark current&middot;t + DSNU + read noise
<span class="note">a constant, a term growing with exposure, a fixed per-pixel
pattern, and a fresh random draw each frame</span></div>

<h3>Read noise is a distribution, not a number</h3>

<p>Read noise is the electronic noise of the readout chain: amplifier, and the
converter. It does not depend on exposure or on light. Quoting it as a single
&sigma; assumes every pixel draws from the same Gaussian &mdash; and on real
sensors, some do not.</p>

<p>The shape is measured by <strong>excess kurtosis</strong>. Kurtosis is the
fourth standardized moment:</p>

<div class="eq">&kappa; = E[(x &minus; &mu;)<sup>4</sup>] &divide; &sigma;<sup>4</sup>
<span class="note">the fourth power weights far-from-average values enormously,
so this statistic is dominated by the tails</span></div>

<dl class="symbols">
  <dt>E[&middot;]</dt><dd>the expected value &mdash; the average &mdash; of what is inside</dd>
  <dt>x</dt><dd>one pixel&rsquo;s noise value</dd>
  <dt>&mu;</dt><dd>the mean of x</dd>
  <dt>&sigma;</dt><dd>the standard deviation of x</dd>
  <dt>&kappa;</dt><dd>kurtosis. A perfect Gaussian has &kappa; = 3 exactly</dd>
</dl>

<p>Because that 3 is inconvenient, what gets reported is <strong>excess
kurtosis</strong> = &kappa; &minus; 3, which is <strong>0</strong> for a
Gaussian. A value well above 0 means heavy tails: a minority of pixels much
noisier than the bulk.</p>

<div class="analogy">
<h4>Random telegraph signal</h4>
<p>The usual cause. A defect in a pixel traps and releases a single charge
carrier, so the pixel&rsquo;s offset flips between two or three discrete levels
frame to frame. Such a pixel is not noisy in the smooth Gaussian sense &mdash; it
<em>switches</em>. A population of mostly quiet pixels plus a minority of
flippers produces exactly this signature: a normal-looking core with heavy
tails.</p>
</div>

<p>This is why several read-noise numbers are reported rather than one: the
<strong>median</strong> (the quiet majority), the <strong>RMS</strong> (pulled
upward by the tail), and the <strong>99.9th percentile</strong> (what the worst
pixels actually do). If they disagree, the disagreement is the finding.</p>

<h3>Fixed-pattern noise splits by spatial structure</h3>

<p>DSNU &mdash; the fixed pattern in the dark &mdash; is not one thing. It
decomposes into three components by <em>shape</em>, which add in quadrature
because independent noise sources add as variances:</p>

<div class="eq">FPN<sub>total</sub><sup>2</sup> = FPN<sub>row</sub><sup>2</sup>
+ FPN<sub>column</sub><sup>2</sup> + FPN<sub>pixel</sub><sup>2</sup></div>

<ul>
<li><strong>Row</strong> &mdash; whole rows offset together. Usually the readout
timing or a shared reference per row.</li>
<li><strong>Column</strong> &mdash; whole columns offset together. Most CMOS
sensors have one amplifier per column, so column-to-column amplifier variation
lands here.</li>
<li><strong>Pixel</strong> &mdash; each pixel independently offset.</li>
</ul>

<div class="key">
The split tells you <strong>what a correction can buy</strong>. Column structure
is cheap to fix &mdash; one number per column, a few thousand values. Per-pixel
structure needs a full map, one number per pixel, millions of values. If the
pixel term dominates the total variance, a column calibration is not worth
building; if the column term dominates, it is nearly free.
</div>

<h3>Dark current, and why a temperature is not optional</h3>

<p>Silicon generates charge thermally, with no light involved at all. That
charge accumulates for as long as the shutter is open, so it grows
<strong>linearly with exposure time</strong> &mdash; which is what distinguishes
it from read noise, and how it is measured: take darks at a series of exposures
and fit the slope.</p>

<p>Dark current roughly <strong>doubles every 6 to 8&nbsp;&deg;C</strong>. A
figure quoted without a temperature is not a property of the camera; it is a
property of the camera on the day. Two numbers matter downstream:</p>

<ul>
<li>The <strong>dark signal</strong> I<sub>d</sub>&middot;t, which is an offset
and can be subtracted.</li>
<li>Its <strong>shot noise</strong>, &radic;(I<sub>d</sub>&middot;t), which is
random and cannot. Dark charge arrives by the same Poisson process as light, so
it carries the same &radic;N wobble &mdash; and subtracting the average dark does
nothing to that.</li>
</ul>

<p>The practical question is when it starts to matter, and that has a clean
answer: dark shot noise overtakes read noise when I<sub>d</sub>&middot;t exceeds
&sigma;<sub>read</sub><sup>2</sup>, i.e. at an exposure of
<strong>t = &sigma;<sub>read</sub><sup>2</sup> &divide; I<sub>d</sub></strong>.
Below that, cooling the sensor buys nothing whatsoever. Above it, cooling
becomes the dominant consideration.</p>

<div class="wrong analogy">
<h4>A leak is indistinguishable from dark current</h4>
<p>Stray light reaching a covered sensor is a constant flux accumulating with
exposure time &mdash; <em>mathematically identical</em> to dark current. No
estimator can separate them after the fact. This is not hypothetical: a run on
the reference bench reported 409&nbsp;e&minus;/s at 39.8&nbsp;&deg;C against
7.0&nbsp;e&minus;/s at 52&nbsp;&deg;C from the day before. Dark current
<em>falls</em> as a sensor cools, so the figure was impossible; the cause was
ambient light through an uncapped aperture during a 2-second exposure. The only
defence is making the leak small and checking that it is, at the exposures the
dark frames actually use.</p>
</div>

<h3>Defective pixels: read the geometry, not the count</h3>

<p>Pixels get classified as <strong>hot</strong> (abnormally high dark signal),
<strong>noisy</strong> (abnormally high temporal variance) or <strong>dead</strong>
(no response). The count is the least interesting thing about them. What matters
is whether they are <em>isolated or clustered</em>:</p>

<ul>
<li><strong>Scattered singles</strong> are ordinary silicon defects, randomly
distributed. A single bad pixel is trivially repaired by interpolating from its
neighbours, which are all good.</li>
<li><strong>A contiguous blob</strong> is not a defect population &mdash; it is a
blemish. Debris on the cover glass, or a localized fabrication fault. Interior
pixels of a large cluster have <em>no</em> good neighbours, so interpolation
invents data there rather than recovering it. These should be masked, not
repaired.</li>
</ul>

<p>The distinction is testable: debris moves if you clean the glass, a sensor
defect does not.</p>

<h2>6. Where you sit against the limit, and what would move you</h2>

<p>Section 2 gave the five noise terms and how each scales. Put them together
across the whole brightness range and a map appears, with three territories.</p>

<div class="analogy">
<h4>A dial from one electron to full well</h4>
<p>Turn a dial that sets scene brightness. At every setting, <em>one</em> noise
term is larger than all the others, and which one it is changes as you turn.</p>
<ul>
<li><strong>Dark end</strong> &mdash; read noise wins. More light helps
enormously.</li>
<li><strong>Middle</strong> &mdash; shot noise wins. <strong>This is the physics
limit</strong>: no camera ever built does better here, because the graininess is
in the light itself.</li>
<li><strong>Bright end</strong> &mdash; PRNU wins. More light does
<em>nothing</em>, because the error is a fixed percentage.</li>
</ul>
</div>

<p>The boundaries are where two terms are equal, and each is one line of
algebra. Setting read equal to shot, &sigma;<sub>read</sub><sup>2</sup> =
&mu;<sub>e</sub>:</p>

<div class="eq">&mu;<sub>e</sub> = &sigma;<sub>read</sub><sup>2</sup>
<span class="note">the crossover in electrons is numerically the read noise
squared, because shot variance is &mu;<sub>e</sub> itself</span></div>

<p>Setting shot equal to PRNU, &mu;<sub>e</sub> = (PRNU&middot;&mu;<sub>e</sub>)<sup>2</sup>,
and dividing both sides by &mu;<sub>e</sub>:</p>

<div class="eq">&mu;<sub>e</sub> = 1 &divide; PRNU<sup>2</sup></div>

<p>The shot-limited band runs between them, so its width as a ratio is:</p>

<div class="eq">span = 1 &divide; (PRNU<sup>2</sup> &middot; &sigma;<sub>read</sub><sup>2</sup>)</div>

<div class="key">
Read that expression. <strong>Only two quantities appear</strong>, both squared,
and symmetrically. Halving either one quadruples the shot-limited span. Full
well is not in it. Dark current is not in it. That is the complete answer to
&ldquo;what would widen the range where my camera is at the physics limit&rdquo;.
</div>

<p>Ranges are quoted in decibels, which for an amplitude-like ratio is
<strong>20&middot;log<sub>10</sub>(ratio)</strong>. The report gives the
shot-limited span as a fraction of the total dynamic range &mdash; what
proportion of your camera&rsquo;s usable range is limited by physics rather than
by hardware.</p>

<h3>Counterfactuals, and what a flat line means</h3>

<p>For each hypothetical improvement, the report computes the maximum SNR gain
it would deliver and <em>at what signal level</em> that maximum occurs. Some
curves come out perfectly flat, and a flat line is the most informative result
on the chart.</p>

<p><strong>Why doubling full well can buy exactly nothing.</strong> At the bright
end, SNR is not set by how many electrons you collected:</p>

<div class="eq">SNR<sub>FPN</sub> = &mu;<sub>e</sub> &divide; (PRNU &middot; &mu;<sub>e</sub>)
= 1 &divide; PRNU</div>

<p>The signal cancels &mdash; it is in the numerator and the denominator. SNR at
the bright end is a constant set only by PRNU, so a deeper well lets you collect
more electrons into the same fixed percentage error. This is section 3&rsquo;s
ceiling arriving as a hard number.</p>

<p><strong>Why halving dark current can buy exactly nothing.</strong> At short
exposures the accumulated dark charge I<sub>d</sub>&middot;t is orders of
magnitude below the read-noise variance. Halving something negligible leaves it
negligible. The threshold from section 5 &mdash; t = &sigma;<sub>read</sub><sup>2</sup>
&divide; I<sub>d</sub> &mdash; is what decides whether cooling is worth
anything, and it is a property of <em>your exposures</em>, not of the camera.</p>

<div class="key">
This is the whole design of the report in one chart. It never says
&ldquo;upgrade this&rdquo;. It shows which curve moves at the signal level
<em>you</em> work at, and lets you draw the conclusion &mdash; which you can then
check, and disagree with.
</div>

<h2>7. Time: quantization, jitter, and how long to average</h2>

<h3>The exposure you asked for is not the exposure you got</h3>

<p>Cameras quantize exposure to an internal timebase and clamp it to their
limits. Ask for 1000&nbsp;&micro;s and you may get 998 or 1024. This sounds
trivial and is not: dark current is fitted as a <em>slope against exposure</em>,
and linearity is signal against exposure. Using the requested value rather than
the accepted one puts a systematic error directly into both fits.</p>

<p>The rule throughout is that the value is <strong>read back from the
device</strong> after setting it, so a recorded frame&rsquo;s exposure is what
the camera actually did rather than what it was asked for.</p>

<h3>Frame rate, jitter, and dropped frames</h3>

<p>Three separate questions that get conflated:</p>

<ul>
<li><strong>Sustained frame rate</strong> &mdash; what the camera delivers
continuously, which is not the burst rate on the datasheet.</li>
<li><strong>Interval jitter</strong> &mdash; the spread in the time between
consecutive frames. Matters whenever a frame is timestamped against an external
event.</li>
<li><strong>Dropped frames</strong> &mdash; frames the camera produced that never
arrived, usually a transport or host problem. A dropped frame is worse than a
slow one: an unnoticed gap in a time series silently corrupts anything computed
across it.</li>
</ul>

<h3>Allan deviation: the optimal averaging time</h3>

<p>Everyone knows averaging reduces noise. Fewer people know it stops working,
and that averaging <em>past</em> the optimum makes results actively worse.</p>

<div class="analogy">
<h4>Two competing effects</h4>
<p>Average N frames and the random noise falls as 1&thinsp;/&thinsp;&radic;N
&mdash; good. But collecting N frames takes time, and over that time the sensor
warms and the lamp ages, so the thing you are measuring <em>drifts</em>. Drift
grows with the averaging window while noise shrinks. Somewhere the two curves
cross, and that crossing is the best you will ever do.</p>
</div>

<p>The <strong>Allan deviation</strong> makes the crossing visible. Plotted
against averaging time &tau; on log axes:</p>

<ul>
<li>White noise falls with slope <strong>&minus;&frac12;</strong> (the
1&thinsp;/&thinsp;&radic;N law).</li>
<li>Drift rises with slope <strong>+1</strong>.</li>
<li>The <strong>minimum</strong> is &tau;<sub>optimal</sub>: the averaging time
that gives the best precision this system can reach.</li>
</ul>

<div class="key">
For photometry this is the single most actionable number in a full run. It says
how long to integrate, and it says that integrating longer is not a
conservative choice &mdash; it is a worse one. It also cannot be guessed from
any other measurement, which is why it needs its own block and its own patient
90 minutes.
</div>

<h2>8. The gain knob, and what binning really does</h2>

<h3>Analog gain does not create photons</h3>

<p>Raising analog gain multiplies the signal <em>and</em> the read noise
together, before the converter. It cannot improve the shot-noise-limited part of
the range at all, because it scales signal and its noise identically.</p>

<p>What it can do is move both <em>relative to the converter</em>. That matters
in one specific circumstance: when read noise is smaller than one ADC code. Then
the converter is coarser than the noise it is measuring, the distribution gets
rounded flat, and measured read noise becomes a <strong>lower bound</strong>
rather than a measurement. Raising gain until the noise spans more than one code
converts it back into a real measurement.</p>

<div class="eq">electrons per code = 1 &divide; K
<span class="note">below 1, the converter resolves individual electrons and
quantization is irrelevant; far above 1, it is discarding information</span></div>

<p>The <strong>unity-gain point</strong> is the setting where K = 1, one electron
per count. It is a useful landmark: below it you are spending converter
resolution on sub-electron detail that does not exist; far above it the converter
is throwing away distinctions the sensor could make.</p>

<h3>What gain costs</h3>

<p>Gain fills the converter sooner, so full well <em>in counts</em> drops. Since
dynamic range is full well divided by read noise, and gain multiplies both, the
trade is close to one-for-one: <strong>roughly one dB of dynamic range per dB of
gain</strong>. The report measures the actual cost rather than assuming it,
because on real sensors the read noise does not scale perfectly with gain
&mdash; and where it does not, there is a genuinely free improvement to be
had.</p>

<h3>Binning: sum or average, and it matters which</h3>

<p>Binning combines adjacent pixels into one. There are two ways, and cameras do
not always tell you which:</p>

<ul>
<li><strong>Sum</strong> &mdash; charge is added. Signal goes up by N, shot noise
by &radic;N, so SNR improves by &radic;N. If the summing happens on-chip
<em>before</em> readout, the read noise is paid once instead of N times, which is
a genuine gain no post-processing can reproduce. The cost is that full well is
reached N times sooner.</li>
<li><strong>Average</strong> &mdash; values are divided by N after summing.
Signal stays put, read noise falls by &radic;N, full well is unchanged.</li>
</ul>

<p>These give different numbers for the same physical operation, so a
characterization that assumes the wrong one misreports gain and full well
together. The report checks which the camera actually does rather than trusting
the mode name.</p>

<h2>9. Space: sampling, resolution, and what a correction is worth</h2>

<h3>Nyquist: the hard limit set by pixel pitch</h3>

<p>A pixel array samples the image at discrete points, and sampling theory sets
an absolute ceiling on what can be represented: you need at least two samples per
cycle of a pattern. With pixels spaced p apart:</p>

<div class="eq">f<sub>Nyquist</sub> = 1 &divide; (2p)
<span class="note">in line pairs per millimetre, if p is in millimetres</span></div>

<p>This is a property of the <em>array geometry alone</em>. No lens, no
processing and no amount of light changes it.</p>

<div class="wrong analogy">
<h4>Aliasing: detail above Nyquist does not disappear</h4>
<p>It <em>folds back</em> and reappears as a lower frequency that was never
there. A fine grating can image as a coarse one; a striped shirt can moir&eacute;.
This is not a loss of information but the fabrication of false information, which
is worse, and it cannot be undone afterwards.</p>
</div>

<h3>MTF: how contrast survives</h3>

<p>Nyquist says what is representable in principle. <strong>Modulation transfer
function</strong> says how much contrast actually survives at each spatial
frequency &mdash; the combined effect of the lens, the pixel aperture, charge
diffusion between pixels, and any processing. It falls from 1 at zero frequency
towards 0 at high frequency, and <strong>MTF50</strong> &mdash; where contrast
has halved &mdash; is the usual single-number summary.</p>

<p>It is measured from a slanted edge: photographing a sharp edge tilted a few
degrees lets the pixel grid sample the edge at many sub-pixel offsets, which
reconstructs the response far more finely than the pixel pitch alone would
allow.</p>

<h3>Field uniformity is not PRNU</h3>

<p>Both look like &ldquo;the image is brighter here than there&rdquo;, and they
are completely different things:</p>

<ul>
<li><strong>Field uniformity</strong> is smooth, large-scale, and mostly
<em>your bench</em> &mdash; the lamp, the diffuser, the geometry. Change the
illumination and it changes.</li>
<li><strong>PRNU</strong> is per-pixel, random from one pixel to the next, and a
property of the <em>sensor</em>. It does not change when you move the lamp.</li>
</ul>

<p>They are separated by spatial scale: blur the frame heavily and pixel-to-pixel
variation averages away while lamp structure survives. That is exactly how
uniformity is measured &mdash; and why the measurement must have the dark frame
subtracted first, since the pedestal is a constant that carries no illumination
structure and would otherwise dilute the ratio.</p>

<h3>What a correction is actually worth</h3>

<p>Section 3 established that frozen error is removable in principle. This block
measures how much comes off in practice, and the method matters more than the
number.</p>

<div class="wrong analogy">
<h4>The self-correction trap</h4>
<p>Build a flat field from a set of frames and apply it to <em>those same
frames</em>, and you divide out their temporal noise along with the fixed
pattern. The residual looks superb and no real measurement will ever reproduce
it. The correction must be built from one set and validated on an
<strong>independent</strong> set.</p>
</div>

<p>Two numbers come out. The <strong>residual PRNU</strong> &mdash; what survives
correction &mdash; is the one that sets your real precision floor, since it
replaces raw PRNU in the ceiling of section 3. And the <strong>shelf life</strong>:
a correction is a snapshot of a sensor at a temperature with a lamp, and all
three drift. Re-measuring the residual after some time has passed says how often
the calibration must be repeated, which is an operational fact no datasheet
contains.</p>

<h2>10. What every number carries: uncertainty</h2>

<p>A measurement without an uncertainty is not a measurement. Every figure in
the report carries a <strong>standard uncertainty at k = 1</strong> &mdash;
roughly, the range within which the true value sits about 68% of the time.</p>

<h3>Two kinds, and only one of them shrinks</h3>

<ul>
<li><strong>Type A</strong> &mdash; evaluated from the scatter of the data
itself. More frames shrink it.</li>
<li><strong>Type B</strong> &mdash; evaluated by other means: quantization,
measured lamp drift, temperature, finite pixel count. <em>More frames do not
help.</em></li>
</ul>

<p>They are kept as named terms rather than merged into one number, because the
distinction is the actionable part: it tells you whether collecting more data
would improve a figure or waste your afternoon.</p>

<h3>Why the whole derivation is bootstrapped</h3>

<p>The textbook approach propagates uncertainty formula by formula using partial
derivatives. It fails here for a specific reason: <strong>K divides into nearly
every electron-denominated quantity, and cancels in some of them.</strong>
Formula-by-formula propagation treats each step as independent and so counts
K&rsquo;s uncertainty twice where it should vanish entirely.</p>

<p>Instead the raw frames are resampled and <em>the entire derivation is re-run</em>,
many times, and the spread of the answers is the uncertainty. Any cancellation
happens automatically, because the same resampled K flows through every step of
each replicate exactly as it does in the real computation. Correlations come out
for free instead of having to be modelled.</p>

<div class="analogy">
<h4>The cancellation is worth seeing</h4>
<p>Dynamic range is full well divided by read noise. Both were obtained by
dividing a count measurement by K &mdash; so in the ratio,
<strong>K cancels exactly</strong> and dynamic range never needed it. Two
quantities each known to about &plusmn;2% can therefore give a ratio known to
better than &plusmn;1%, which looks impossible until you notice they share their
dominant error term.</p>
</div>

<h3>The error budget is an instruction</h3>

<p>Every metric expands into a <em>ranked</em> list of what its uncertainty is
made of. This is the most useful part of the report and the least eye-catching.
When read noise&rsquo;s budget shows that most of it comes from K rather than
from the dark frames, that is a direct instruction: taking more dark frames will
not improve it, and improving K will.</p>

<h3>Why some rows say DEGRADED instead of widening a bar</h3>

<p>A DEGRADED row is not a bigger error bar. It means a stated assumption of the
measurement was not met, and the resulting error is <strong>one-sided</strong>
&mdash; it has a known direction.</p>

<p>If illumination is less uniform than the method assumes, the brightest part of
the field saturates while the rest is still responding, so the variance turns
over early and full well reads <em>low</em>. Widening a symmetric error bar would
imply the true value might be higher, which it cannot be. Stating the direction
is both more honest and more useful.</p>

<div class="key">
The pattern throughout: <strong>say what is wrong and which way it pushes,
rather than inflating a number until it is technically defensible.</strong> An
uncertainty that hides a known bias is worse than no uncertainty, because it
looks rigorous.
</div>

<h2>Where to go next</h2>

<p>These ten sections are the physics and the method. Reading <em>your own
numbers</em> against them &mdash; your operating plane, your counterfactuals,
your dark-side findings, and why particular rows on your report are flagged
&mdash; is covered in <code>docs/reading-the-report.md</code> in the project,
which works through one run session by session with the values that run
produced.</p>

<p class="muted">Generated with the report. Both files are self-contained and
need no network.</p>
"""


def render_primer() -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Why these measurements work - camchar primer</title>
<style>{PAGE_CSS}{EXTRA_CSS}</style>
</head>
<body><main class="viz-root primer">{BODY}</main></body>
</html>"""


def write_primer(directory: Path | str) -> Path:
    """Write ``primer.html`` beside a run's report."""
    target = Path(directory) / "primer.html"
    target.write_text(render_primer(), encoding="utf-8")
    return target
