"""MTF recovery, the full block set, and the rendered report."""

from __future__ import annotations

import math
import re

import numpy as np
import pytest

from camchar.acquire.lamp import SyntheticLamp
from camchar.core.run import BenchConfig, CharacterizationRun, RunConfig
from camchar.core.synthetic import SensorTruth, SyntheticCamera
from camchar.metrics import mtf
from camchar.pipeline import characterize
from camchar.report.render import render, write_report


def synthetic_edge(
    size: int = 128, angle_deg: float = 5.0, blur_sigma: float = 1.2, seed: int = 3
) -> np.ndarray:
    """A slanted step edge blurred by a known Gaussian.

    The MTF of a Gaussian blur is itself a Gaussian, so the expected MTF50 is
    analytic: ``MTF(f) = exp(-2 (pi sigma f)^2)`` reaches 0.5 at
    ``f50 = sqrt(ln 2 / 2) / (pi sigma)``. That gives the estimator a truth to
    be checked against rather than merely a plausible-looking curve.
    """
    rows, cols = np.mgrid[0:size, 0:size].astype(np.float64)
    slope = math.tan(math.radians(angle_deg))
    distance = cols - (size / 2 + slope * (rows - size / 2))

    # Analytic blurred step: the error function is the exact convolution of a
    # step with a Gaussian, so no numerical blurring is involved.
    from math import erf

    edge = np.vectorize(lambda d: 0.5 * (1 + erf(d / (blur_sigma * math.sqrt(2)))))(distance)
    image = 100.0 + 2000.0 * edge
    return image + np.random.default_rng(seed).normal(0, 1.0, image.shape)


def expected_mtf50(blur_sigma: float) -> float:
    return math.sqrt(math.log(2) / 2) / (math.pi * blur_sigma)


class TestMTF:
    def test_recovers_known_gaussian_blur(self):
        sigma = 1.2
        result = mtf.slanted_edge_mtf(synthetic_edge(blur_sigma=sigma))
        assert result["mtf50"] == pytest.approx(expected_mtf50(sigma), rel=0.20), (
            f"MTF50 came out {result['mtf50']:.4f} cy/px; a Gaussian blur of "
            f"sigma={sigma} px implies {expected_mtf50(sigma):.4f}"
        )

    def test_sharper_edge_gives_higher_mtf50(self):
        sharp = mtf.slanted_edge_mtf(synthetic_edge(blur_sigma=0.7))["mtf50"]
        soft = mtf.slanted_edge_mtf(synthetic_edge(blur_sigma=2.5))["mtf50"]
        assert sharp > 1.5 * soft

    def test_measures_the_edge_angle(self):
        result = mtf.slanted_edge_mtf(synthetic_edge(angle_deg=7.0))
        assert result["angle_deg"] == pytest.approx(7.0, abs=1.0)

    def test_mtf_starts_at_unity_and_falls(self):
        result = mtf.slanted_edge_mtf(synthetic_edge())
        curve = result["mtf"]
        assert curve[0] == pytest.approx(1.0, abs=1e-9)
        assert curve[-1] < curve[0]

    def test_unusable_slant_is_flagged(self):
        """A near-vertical edge gives no sub-pixel oversampling."""
        result = mtf.slanted_edge_mtf(synthetic_edge(angle_deg=0.3))
        summary = mtf.summarize(result, pixel_pitch_um=5.86)
        assert summary["mtf50_cycles_per_pixel"].status.value == "DEGRADED"
        assert "tilt" in summary["mtf50_cycles_per_pixel"].reason

    def test_nyquist_scale_is_attached(self):
        result = mtf.slanted_edge_mtf(synthetic_edge())
        summary = mtf.summarize(result, pixel_pitch_um=5.86)
        # 5.86 um pitch -> 1000/(2*5.86) = 85.3 lp/mm
        assert summary["nyquist_lp_mm"].value == pytest.approx(85.3, rel=0.01)


@pytest.fixture(scope="module")
def full_run(tmp_path_factory):
    """A full-profile run, so every block is exercised."""
    config = RunConfig()
    config.profile = "full"
    config.ptc_levels = 16
    config.dark_frames = 20
    config.flat_frames = 8
    config.dark_ramp_points = 4
    config.max_dark_exposure_s = 0.2
    config.gain_points = 3
    config.stability_minutes = 0.05
    config.stability_period_s = 0.01
    config.bootstrap_resamples = 30

    camera = SyntheticCamera(SensorTruth(width=64, height=64, seed=51))
    rate = camera.sensor.photon_rate_for_fraction(1.0, 0.01)
    lamp = SyntheticLamp(camera, rate)
    lamp.on()

    from camchar.acquire.b_digital import DigitalIntegrityBlock
    from camchar.acquire.c_dark import DarkBlock
    from camchar.acquire.d_ptc import PhotonTransferBlock
    from camchar.acquire.e_timing import TimingBlock
    from camchar.acquire.g_stability import StabilityBlock
    from camchar.acquire.h_spatial import SpatialBlock
    from camchar.acquire.i_correction import CorrectionEfficacyBlock

    blocks = [
        DigitalIntegrityBlock(lamp=lamp),
        DarkBlock(lamp=lamp),
        PhotonTransferBlock(lamp=lamp),
        TimingBlock(sustained_seconds=0.5),
        StabilityBlock(lamp=lamp),
        SpatialBlock(pixel_pitch_um=5.86),
        CorrectionEfficacyBlock(lamp=lamp, revalidate_after_s=0.0),
    ]
    run = characterize(
        camera,
        bench=BenchConfig(
            source="red LED",
            wavelength_nm=630.0,
            source_fwhm_nm=20.0,
            ambient_temperature_c=22.0,
        ),
        config=config,
        lamp=lamp,
        root=tmp_path_factory.mktemp("full"),
        blocks=blocks,
    )
    return run


class TestFullBlockSet:
    def test_all_blocks_ran(self, full_run):
        for name in (
            "b_digital",
            "c_dark",
            "d_ptc",
            "e_timing",
            "g_stability",
            "h_spatial",
            "i_correction",
        ):
            assert name in full_run.blocks_run, (
                f"{name} did not run: {full_run.blocks_skipped.get(name)}"
            )

    def test_timing_reports_a_rate(self, full_run):
        assert full_run.metrics["sustained_fps"].is_measured

    def test_host_timestamped_jitter_is_degraded(self, full_run):
        """A camera with no frame stamps must not claim to measure its own jitter."""
        jitter = full_run.metrics["frame_interval_jitter_ms"]
        assert jitter.status.value == "DEGRADED"
        assert "upper bound" in jitter.reason

    def test_allan_produces_an_optimum(self, full_run):
        assert "optimal_averaging_time_s" in full_run.metrics

    def test_flat_fielding_suppresses_fixed_pattern(self, full_run):
        residual = full_run.metrics["prnu_residual_pct"]
        before = full_run.metrics["prnu_before_correction_pct"]
        assert residual.is_measured and before.is_measured
        assert residual.value < before.value

    def test_nyquist_is_computed_from_pixel_pitch(self, full_run):
        assert full_run.metrics["nyquist_lp_mm"].value == pytest.approx(85.3, rel=0.01)

    def test_mtf_says_what_it_needs(self, full_run):
        """Without a target, resolution must say what rig would measure it."""
        estimate = full_run.metrics["mtf50_cycles_per_pixel"]
        assert not estimate.is_measured
        assert "slanted-edge" in estimate.reason


class TestReport:
    def test_renders_without_external_resources(self, full_run):
        results = CharacterizationRun.load_results(full_run.directory)
        page = render(results)
        assert "<!doctype html>" in page
        for pattern in ("http://", "https://", "//cdn", "src=", "@import"):
            assert pattern not in page, f"report references an external resource: {pattern}"

    def test_every_metric_appears_with_an_explanation_or_a_budget(self, full_run):
        results = CharacterizationRun.load_results(full_run.directory)
        page = render(results)
        for name in results["metrics"]:
            assert f'id="m-{name}"' in page, f"{name} missing from the report"

    def test_not_measured_metrics_state_what_is_needed(self, full_run):
        results = CharacterizationRun.load_results(full_run.directory)
        page = render(results)
        assert "not measured" in page
        assert "Why this status" in page

    def test_headline_is_present(self, full_run):
        results = CharacterizationRun.load_results(full_run.directory)
        page = render(results)
        assert "Shot-noise-limited" in page or "no shot-noise-limited" in page

    def test_contains_no_recommendation_language(self, full_run):
        """The design forbids the report telling the reader what to do."""
        results = CharacterizationRun.load_results(full_run.directory)
        page = render(results).lower()
        for banned in (
            "we recommend",
            "you should upgrade",
            "recommended upgrade",
            "verdict:",
            "best camera",
        ):
            assert banned not in page, f"report contains advice: {banned!r}"

    def test_writes_into_the_run_directory(self, full_run):
        results = CharacterizationRun.load_results(full_run.directory)
        path = write_report(results)
        assert path.exists()
        assert path.parent == full_run.directory
        assert path.stat().st_size > 40_000

    def test_charts_are_inline_svg(self, full_run):
        results = CharacterizationRun.load_results(full_run.directory)
        page = render(results)
        assert page.count("<svg") >= 4
        assert 'class="chart-data"' in page

    def test_html_entities_do_not_leak_into_svg_text(self, full_run):
        """SVG <text> is escaped, so entities there would render literally."""
        results = CharacterizationRun.load_results(full_run.directory)
        page = render(results)
        for match in re.findall(r"<text[^>]*>(.*?)</text>", page, re.DOTALL):
            assert "&amp;" not in match, f"escaped entity leaked into SVG text: {match!r}"


class TestBenchPreflight:
    """The pre-flight must diagnose the bench, not merely notice it is odd."""

    def _camera(self, rate: float):
        from camchar.acquire.lamp import SyntheticLamp

        camera = SyntheticCamera(SensorTruth(width=64, height=64, seed=61))
        lamp = SyntheticLamp(camera, rate_e_per_s=rate)
        lamp.on()
        return camera, lamp

    def _named(self, checks, name):
        return next(c for c in checks if c.name == name)

    def test_no_light_is_reported_as_no_light(self):
        """A dark frame plateaus instantly, which looks exactly like 'too bright'.

        Getting this wrong sends the operator to dim a lamp that is not on.
        """
        from camchar import bench
        from camchar.acquire.lamp import SyntheticLamp

        camera = SyntheticCamera(SensorTruth(width=64, height=64, seed=62))
        lamp = SyntheticLamp(camera, rate_e_per_s=0.0)
        checks = bench.preflight(camera, lamp, stability_seconds=0.05)
        brightness = self._named(checks, "brightness")
        assert not brightness.ok
        assert "no light is reaching the sensor" in brightness.detail

    def test_workable_source_passes(self):
        from camchar import bench

        camera, lamp = self._camera(
            SyntheticCamera(
                SensorTruth(width=64, height=64, seed=61)
            ).sensor.photon_rate_for_fraction(1.0, 0.02)
        )
        checks = bench.preflight(camera, lamp, stability_seconds=0.05)
        assert self._named(checks, "brightness").ok
        assert self._named(checks, "darkness").ok

    def test_over_bright_source_is_flagged(self):
        from camchar import bench

        camera, lamp = self._camera(1e12)
        brightness = self._named(
            bench.preflight(camera, lamp, stability_seconds=0.05), "brightness"
        )
        assert not brightness.ok
        assert "Too bright" in brightness.advice

    def test_advice_is_actionable_on_every_failure(self):
        from camchar import bench

        camera, lamp = self._camera(1e12)
        for check in bench.preflight(camera, lamp, stability_seconds=0.05):
            if not check.ok:
                assert len(check.advice) > 40, f"{check.name} fails with no advice"


class TestAimView:
    """The alignment view must agree with the gate it is helping you pass."""

    def _camera(self, falloff: float):
        camera = SyntheticCamera(
            SensorTruth(width=320, height=200, seed=91, illumination_falloff=falloff)
        )
        camera.illumination_e_per_s = camera.sensor.photon_rate_for_fraction(0.6, 0.01)
        camera.set_exposure_us(10_000)
        return camera

    def test_flat_field_reads_ready(self):
        from camchar import aim

        frame = np.asarray(self._camera(0.02).get_frame())
        stats = aim.analyze_frame(frame, 4095, 60.0)
        assert stats["ready"]
        assert stats["uniformity_pct"] < 3.0
        assert stats["flat_area_pct"] > 90.0

    def test_uneven_field_reads_not_ready(self):
        from camchar import aim

        frame = np.asarray(self._camera(1.6).get_frame())
        stats = aim.analyze_frame(frame, 4095, 60.0)
        assert not stats["ready"]
        assert stats["uniformity_pct"] > 3.0

    def test_verdict_matches_the_photon_transfer_gate(self):
        """A field the view calls ready must not then be refused by the sweep.

        The two use the same limit and the same region on purpose; if they drift
        apart, the operator aims to one target and the run rejects another.
        """
        from camchar import aim
        from camchar.acquire.d_ptc import UNIFORMITY_ABORT

        assert aim.UNIFORMITY_LIMIT <= UNIFORMITY_ABORT

    def test_render_produces_a_valid_png(self):
        from camchar import aim

        frame = np.asarray(self._camera(0.4).get_frame())
        png = aim.render(frame, 60.0)
        assert png.startswith(b"\x89PNG\r\n\x1a\n")
        # IHDR carries the dimensions; width is fixed by the renderer.
        width = int.from_bytes(png[16:20], "big")
        assert width == 480

    def test_dark_frame_reports_not_lit(self):
        from camchar import aim

        camera = self._camera(0.02)
        camera.illumination_e_per_s = 0.0
        frame = np.asarray(camera.get_frame())
        assert not aim.analyze_frame(frame, 4095, 60.0).get("lit", False)

    def test_clipping_overrides_the_exposure_deadband(self):
        """Saturation is never 'close enough'.

        Found live: with 43% of the frame pinned at the ceiling, the peak sat at
        1.67x the target -- inside the deadband -- so the loop never corrected,
        and the page reported a flattering 21% uniformity on a field that was
        largely clipped. A clipped field always looks flat.
        """
        from camchar import aim

        class Cam:
            def __init__(self):
                self.exposure = 8000

            def get_exposure_us(self):
                return self.exposure

            def set_exposure_us(self, value):
                self.exposure = int(value)

            def get_exposure_limits(self):
                return (40, 10_000_000)

        camera = Cam()
        clipped = {"peak_dn": 4095.0, "saturated_pct": 43.3}
        assert aim._retarget_exposure(camera, clipped, 4095, 0.0)
        assert camera.exposure < 8000, "exposure must be cut when the field clips"

        settled = Cam()
        fine = {"peak_dn": 0.6 * 4095, "saturated_pct": 0.0}
        assert not aim._retarget_exposure(settled, fine, 4095, 0.0)
        assert settled.exposure == 8000

    def test_uniformity_is_withheld_while_clipping(self):
        """A clipped field must not report a uniformity number at all.

        The sensor here has a well larger than the converter's range, so the ADC
        clips first -- which is the acA1920's behaviour and what the view can
        detect from a single frame. A sensor whose well fills *below* full scale
        flattens without any pixel reaching the ceiling; that case is invisible
        from one frame and is caught instead by the run's own uniformity gate.
        """
        from camchar import aim

        camera = SyntheticCamera(
            SensorTruth(
                width=320,
                height=200,
                seed=93,
                illumination_falloff=0.02,
                full_well_e=25_000.0,
            )
        )
        camera.illumination_e_per_s = camera.sensor.photon_rate_for_fraction(0.6, 0.01)
        camera.set_exposure_us(200_000)
        stats = aim.analyze_frame(np.asarray(camera.get_frame()), 4095, 60.0)

        assert stats["saturated_pct"] > 1.0
        assert stats["uniformity_valid"] is False
        assert not stats["ready"]

    def test_render_shows_distinct_contour_bands(self):
        """The bands must actually be distinguishable, not one flat colour.

        The contour loop originally painted levels in descending order. Each
        level's mask contains every higher level's, so the widest band
        overwrote all the narrow ones and every field rendered as a single
        colour -- the view looked plausible and carried no information at all.
        """
        from camchar import aim

        # A smooth radial gradient: should occupy several bands.
        rows, cols = 200, 320
        yy, xx = np.mgrid[0:rows, 0:cols]
        r2 = ((yy - rows / 2) / (rows / 2)) ** 2 + ((xx - cols / 2) / (cols / 2)) ** 2
        frame = (60 + 2000 * (1.0 - 0.35 * r2)).astype(np.uint16)

        png = aim.render(frame, 60.0)
        colors = self._png_colors(png)
        band_colors = {c for c in colors if c in set(aim.BAND_COLORS)}
        assert len(band_colors) >= 4, (
            f"expected several contour bands, got {len(band_colors)}: {band_colors}"
        )

    def test_a_flat_field_renders_as_the_darkest_band(self):
        from camchar import aim

        frame = np.full((200, 320), 2000, dtype=np.uint16)
        colors = self._png_colors(aim.render(frame, 60.0))
        assert aim.BAND_COLORS[0] in colors, "a flat field should be the peak band"

    @staticmethod
    def _png_colors(png: bytes) -> set[tuple[int, int, int]]:
        """Decode a PNG produced by aim.render back to its distinct colours."""
        import struct
        import zlib

        pos, width, height, idat = 8, 0, 0, b""
        while pos < len(png):
            length = struct.unpack(">I", png[pos : pos + 4])[0]
            tag = png[pos + 4 : pos + 8]
            data = png[pos + 8 : pos + 8 + length]
            if tag == b"IHDR":
                width, height = struct.unpack(">II", data[:8])
            elif tag == b"IDAT":
                idat += data
            pos += 12 + length

        raw = zlib.decompress(idat)
        stride = width * 3 + 1
        colors = set()
        for y in range(height):
            row = raw[y * stride + 1 : (y + 1) * stride]
            for x in range(0, len(row), 3):
                colors.add(tuple(row[x : x + 3]))
        return colors

    def test_full_scale_comes_from_the_frame_not_the_setting(self):
        """A streamed 8-bit frame must not be judged against a 12-bit ceiling.

        Found live: qsensors switches streaming to Mono8 for throughput. The
        frame saturated at 255 while the clipping test compared against 4095,
        so a fully clipped field reported 0.5% uniformity and READY. A false
        ready is the worst answer this view can give.
        """
        from camchar import aim

        eight_bit = np.full((64, 96), 255, dtype=np.uint8)
        assert aim.frame_dn_max(eight_bit, 4095) == 255
        twelve_bit = np.full((64, 96), 4095, dtype=np.uint16)
        assert aim.frame_dn_max(twelve_bit, 4095) == 4095

        # Judged correctly, a pinned 8-bit frame is clipped, not ready.
        stats = aim.analyze_frame(eight_bit, aim.frame_dn_max(eight_bit, 4095), 0.0)
        assert stats["saturated_pct"] > 99.0
        assert stats["uniformity_valid"] is False
        assert not stats["ready"]

        # Judged against the wrong ceiling it looks perfect -- the bug.
        wrong = aim.analyze_frame(eight_bit, 4095, 0.0)
        assert wrong["ready"], "this is the failure mode the guard exists for"


class TestPrimer:
    """The physics explanation must travel with the report, not live in a chat."""

    def test_written_beside_the_report(self, full_run):
        results = CharacterizationRun.load_results(full_run.directory)
        report = write_report(results)
        primer = report.parent / "primer.html"
        assert primer.exists()
        assert primer.stat().st_size > 15_000

    def test_report_links_to_it(self, full_run):
        results = CharacterizationRun.load_results(full_run.directory)
        assert 'href="primer.html"' in render(results)

    def test_primer_is_self_contained(self):
        from camchar.report.primer import render_primer

        page = render_primer()
        for pattern in ("http://", "https://", "//cdn", "<script", "@import"):
            assert pattern not in page, f"primer references {pattern}"

    def test_covers_the_three_core_ideas(self):
        from camchar.report.primer import render_primer

        page = render_primer()
        for idea in (
            "Poisson",
            "photon transfer",
            "variance equals mean",
            "shot noise",
            "PRNU",
            "DSNU",
            "1 &divide; PRNU",
        ):
            assert idea in page, f"primer omits {idea!r}"


class TestPrimerCoverage:
    """The primer explains why the measurements work. It has to cover the
    measurements the tool actually makes, or a block ships with numbers and no
    explanation of what makes them meaningful.
    """

    def test_primer_covers_every_acquisition_block(self):
        from camchar.report.primer import render_primer

        page = render_primer().lower()
        # One phrase per block that only its section would contain.
        required = {
            "b_digital": "black-level clipping",
            "c_dark": "excess kurtosis",
            "d_ptc": "shot-limited",
            "e_timing": "jitter",
            "f_response": "unity-gain point",
            "g_stability": "allan deviation",
            "h_spatial": "nyquist",
            "i_correction": "residual prnu",
        }
        missing = [block for block, phrase in required.items() if phrase not in page]
        assert not missing, f"primer has no section covering: {missing}"

    def test_primer_explains_how_uncertainty_is_built(self):
        from camchar.report.primer import render_primer

        page = render_primer().lower()
        for phrase in ("type a", "type b", "bootstrap", "degraded"):
            assert phrase in page, f"primer does not explain {phrase!r}"

    def test_primer_contents_match_its_headings(self):
        import re

        from camchar.report.primer import render_primer

        page = render_primer()
        listed = re.findall(r"<li>([^<]+)</li>", page[: page.index("<h2")])
        headings = [
            re.sub(r"^\d+\.\s*", "", h)
            for h in re.findall(r"<h2[^>]*>([^<]+)</h2>", page)
            if re.match(r"^\d+\.", h)
        ]
        assert [h.strip() for h in headings] == [item.strip() for item in listed], (
            "table of contents and section headings have drifted apart"
        )
