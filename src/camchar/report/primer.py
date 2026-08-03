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

<h2>Where to go next</h2>

<p>These three sections are the physics. Reading your own numbers against them
&mdash; the operating plane, the counterfactuals, the dark-side findings, and why
particular rows are flagged &mdash; is covered in
<code>docs/reading-the-report.md</code> in the project, which continues from here
with sessions 4 to 7 and a prompt for working through them.</p>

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
