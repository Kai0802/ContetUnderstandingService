"""Shot boundary detection tests: synthetic arrays first, then real clips."""

from __future__ import annotations

import numpy as np

from ccq import config
from ccq.extract import decode, scenes
from ccq.worker import pipeline


def solid_frames(n: int, rgb: tuple[int, int, int]) -> np.ndarray:
    frames = np.zeros((n, 8, 8, 3), dtype=np.uint8)
    frames[..., :] = rgb
    return frames


def test_identical_frames_have_zero_distance():
    distances = scenes.frame_distances(solid_frames(5, (100, 100, 100)), 64)
    assert distances.shape == (4,)
    assert np.allclose(distances, 0.0)


def test_full_change_on_every_channel_is_maximal_distance():
    frames = np.concatenate(
        [solid_frames(2, (0, 0, 0)), solid_frames(2, (255, 255, 255))]
    )
    distances = scenes.frame_distances(frames, 64)
    assert distances[1] == 1.0  # disjoint histograms on all three channels
    assert distances[0] == 0.0


def test_equal_luma_colour_change_is_still_detected():
    """Regression: red and ffmpeg's mid green differ by one point of luma, so a
    grayscale histogram scores this cut at ~0 and misses it entirely."""
    frames = np.concatenate([solid_frames(2, (255, 0, 0)), solid_frames(2, (0, 128, 0))])
    distances = scenes.frame_distances(frames, 64)
    assert distances[1] > 0.5


def test_single_frame_yields_no_distances():
    assert scenes.frame_distances(solid_frames(1, (50, 50, 50)), 64).shape == (0,)


def test_rejects_grayscale_stack():
    with __import__("pytest").raises(ValueError):
        scenes.frame_distances(np.zeros((4, 8, 8), dtype=np.uint8), 64)


def test_min_shot_sec_suppresses_double_trigger():
    """A transition spread across consecutive sampled frames must produce one
    cut, not one per frame."""
    distances = np.array([0.0, 0.9, 0.9, 0.9, 0.0, 0.0, 0.0, 0.0])
    shots = scenes.detect_shots(
        distances, sample_fps=8.0, duration_sec=5.0, threshold=0.3, min_shot_sec=0.35
    )
    assert len(shots) == 2


def test_cut_near_end_is_discarded():
    distances = np.zeros(40)
    distances[38] = 0.9  # at 4.875s in a 5s video
    shots = scenes.detect_shots(
        distances, sample_fps=8.0, duration_sec=5.0, threshold=0.3, min_shot_sec=0.35
    )
    assert len(shots) == 1


def test_shots_tile_the_video_without_gaps():
    distances = np.zeros(40)
    distances[8] = 0.9
    distances[24] = 0.9
    shots = scenes.detect_shots(
        distances, sample_fps=8.0, duration_sec=5.0, threshold=0.3, min_shot_sec=0.35
    )
    assert len(shots) == 3
    assert shots[0].start_sec == 0.0
    assert shots[-1].end_sec == 5.0
    for earlier, later in zip(shots, shots[1:]):
        assert earlier.end_sec == later.start_sec


def test_first_shot_confidence_is_not_a_detection():
    distances = np.zeros(24)
    distances[8] = 0.9  # 1.125s into a 3s video
    shots = scenes.detect_shots(
        distances,
        sample_fps=8.0,
        duration_sec=3.0,
        threshold=0.3,
        min_shot_sec=0.35,
    )
    assert len(shots) == 2
    assert shots[0].confidence == 1.0
    assert shots[1].confidence < 1.0


def test_detects_known_cuts_in_varied_clip(fixtures):
    """Ground truth: 4 shots at 1.0 / 3.5 / 1.2 / 4.0 s."""
    features = pipeline.extract(fixtures / "varied_shots.mp4")
    assert features.signals.scenes.count == 4

    expected = [1.0, 3.5, 1.2, 4.0]
    actual = [shot.duration_sec for shot in features.signals.scenes.boundaries]
    tolerance = 2.0 / config.SAMPLE_FPS  # sampling granularity
    for want, got in zip(expected, actual):
        assert abs(want - got) <= tolerance, f"expected ~{want}s, got {got}s"

    assert features.extraction_warnings == []
    assert features.media.aspect_ratio == "9:16"


def test_uniform_clip_has_near_zero_variation(fixtures):
    features = pipeline.extract(fixtures / "uniform_shots.mp4")
    assert features.signals.scenes.count == 4
    assert features.signals.pacing.shot_length_cv < 0.1


def test_single_shot_clip_detects_one_shot(fixtures):
    features = pipeline.extract(fixtures / "single_shot.mp4")
    assert features.signals.scenes.count == 1
    assert features.signals.pacing.cuts_per_second == 0.0


def test_feature_set_id_is_stable_across_runs(fixtures):
    """Content addressing only works if extraction is reproducible."""
    first = pipeline.extract(fixtures / "varied_shots.mp4")
    second = pipeline.extract(fixtures / "varied_shots.mp4")
    assert first.content_id() == second.content_id()


def test_probe_rejects_non_video(tmp_path):
    junk = tmp_path / "not_a_video.mp4"
    junk.write_bytes(b"this is not an mp4")
    try:
        decode.probe(junk)
    except decode.DecodeError:
        return
    raise AssertionError("expected DecodeError")
