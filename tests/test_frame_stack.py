"""FrameStack must agree with plain numpy while never holding a float64 copy of the stack."""

import numpy as np
import pytest

from camchar.metrics import frame_stack
from camchar.metrics.dsnu_prnu import pixel_spread
from camchar.metrics.frame_stack import FrameStack


@pytest.fixture
def raw_stack():
    rng = np.random.default_rng(3)
    # 19 frames: not a multiple of the chunk size, so the last chunk is partial.
    return rng.integers(900, 1100, size=(19, 24, 32), dtype=np.uint16)


def test_mean_matches_numpy(raw_stack):
    expected = raw_stack.astype(np.float64).mean(axis=0)
    np.testing.assert_allclose(FrameStack(raw_stack).mean, expected, rtol=1e-12)


def test_noise_variance_matches_numpy_sample_variance(raw_stack):
    expected = raw_stack.astype(np.float64).var(axis=0, ddof=1)
    np.testing.assert_allclose(FrameStack(raw_stack).noise_variance, expected, rtol=1e-10)


def test_leftover_noise_is_noise_divided_by_frame_count(raw_stack):
    stack = FrameStack(raw_stack)
    np.testing.assert_allclose(stack.leftover_noise, stack.noise_variance / stack.count)


def test_small_noise_survives_a_large_offset():
    # Running sums of squares would lose a variance of ~1 on a level of 60 000.
    rng = np.random.default_rng(5)
    frames = (60_000 + rng.normal(0, 1, size=(50, 8, 8))).astype(np.float64)
    expected = frames.var(axis=0, ddof=1)
    np.testing.assert_allclose(FrameStack(frames).noise_variance, expected, rtol=1e-9)


def test_never_converts_more_than_one_chunk(raw_stack, monkeypatch):
    seen = []
    real_chunks = FrameStack._chunks

    def spy(self):
        for chunk in real_chunks(self):
            seen.append(chunk.shape[0])
            yield chunk

    monkeypatch.setattr(FrameStack, "_chunks", spy)
    stack = FrameStack(raw_stack)
    stack.noise_variance  # noqa: B018 - computing it is the point
    assert max(seen) <= frame_stack.FRAMES_PER_CHUNK
    assert stack.frames.dtype == np.uint16  # the raw data is never replaced


def test_needs_two_frames_for_noise():
    with pytest.raises(ValueError, match="at least 2 frames"):
        FrameStack(np.zeros((1, 4, 4))).noise_variance  # noqa: B018


def test_rejects_a_single_frame_shape():
    with pytest.raises(ValueError, match="frames, rows, cols"):
        FrameStack(np.zeros((4, 4)))


def test_pixel_spread_subtracts_leftover_noise():
    pixels = np.array([98.0, 102.0, 99.0, 101.0])  # sample variance 10/3
    spread = pixel_spread(pixels, mean_level=100.0, leftover_noise=1.0)
    assert spread.fixed_variance == pytest.approx(10 / 3 - 1.0)
    assert spread.fraction == pytest.approx(np.sqrt(10 / 3 - 1.0) / 100.0)


def test_pixel_spread_never_goes_negative_when_noise_explains_everything():
    spread = pixel_spread(np.array([99.0, 101.0]), mean_level=100.0, leftover_noise=50.0)
    assert spread.fraction == 0.0
    assert spread.fixed_variance < 0  # kept, so the report can flag it


def test_pixel_spread_refuses_an_unlit_field():
    assert pixel_spread(np.array([0.0, 0.0]), mean_level=0.0, leftover_noise=0.0) is None
