"""Shot boundary detection by colour histogram distance.

Design 7 calls for a histogram-diff or perceptual-hash cut detector and
explicitly says this does not need deep learning. Total-variation distance
between consecutive frame histograms is bounded in [0, 1], which makes the
threshold a readable number rather than a tuned magic constant.

Histograms are per-channel over RGB, averaged. A single luma histogram is
cheaper but blind to cuts between equal-brightness colours; tests/fixtures
carries a clip that exercises exactly that case.

Known limitations, since a histogram detector has real ones:

- Illumination and in-scene content changes read as cuts. Confirmed on a real
  TikTok clip: a classroom projector switching off mid-take scored 0.320 against
  a 0.300 threshold and produced a spurious boundary at 1.75s in a single
  continuous shot. Chromaticity normalisation does not fix it, because the
  projected content changed hue as well as brightness. Structure-based features
  (edge change ratio) or spatially partitioned histograms are the real fix.
- A fast whip pan is indistinguishable from a hard cut.
- A gradual dissolve registers as elevated distance across several frames rather
  than one spike; min_shot_sec collapses that into a single boundary placed at
  the start of the transition rather than its midpoint.

The fixed 0.300 threshold is also poorly calibrated for real footage. On the
synthetic fixtures a true cut scores 0.667 (122% of headroom above threshold);
on the real clip above the only above-threshold event cleared it by 7%, against
a noise floor whose p90 was 0.105. Separation from the noise floor is excellent
(5x median) but the absolute cutoff is not where that separation lives - a
relative threshold derived from each clip's own distance distribution would be
considerably more robust than a global constant.

The per-frame distance array computed here is also the raw material for motion
energy, which R1 and R4 need. That is why the function returns it.
"""

from __future__ import annotations

import math

import numpy as np

from ccq.models import Shot

EXTRACTOR_VERSION = "1.0.0"


def frame_distances(frames: np.ndarray, bins: int) -> np.ndarray:
    """Mean per-channel total-variation distance between consecutive frames.

    Takes an (n, h, w, 3) uint8 stack. Element i is the distance between frame i
    and frame i+1, so the array is one shorter than the stack. Each channel's
    distance is in [0, 1] and they are averaged, so the result is too.
    """
    if bins <= 0 or (bins & (bins - 1)) != 0 or bins > 256:
        raise ValueError("bins must be a power of two <= 256")
    if frames.ndim != 4 or frames.shape[-1] != 3:
        raise ValueError(f"expected an (n, h, w, 3) stack, got {frames.shape}")
    n_frames = frames.shape[0]
    if n_frames < 2:
        return np.zeros(0, dtype=np.float64)

    shift = 8 - int(math.log2(bins))
    quantized = (frames >> shift).reshape(n_frames, -1, 3)

    hist = np.zeros((n_frames, 3, bins), dtype=np.float64)
    for i in range(n_frames):
        for channel in range(3):
            hist[i, channel] = np.bincount(quantized[i, :, channel], minlength=bins)
    hist /= hist.sum(axis=2, keepdims=True)

    per_channel = 0.5 * np.abs(np.diff(hist, axis=0)).sum(axis=2)
    return per_channel.mean(axis=1)


def detect_shots(
    distances: np.ndarray,
    sample_fps: float,
    duration_sec: float,
    threshold: float,
    min_shot_sec: float,
) -> list[Shot]:
    """Convert frame distances into shot boundaries.

    min_shot_sec suppresses double-triggering across a multi-frame transition
    (a crossfade registers as elevated distance on several consecutive frames)
    and discards a cut detected in the final fraction of a second, which would
    otherwise produce a shot too short to be real.
    """
    cuts: list[tuple[float, float]] = []
    last_cut_sec = 0.0

    for i, distance in enumerate(distances):
        # distances[i] sits between sampled frame i and i+1.
        at_sec = (i + 1) / sample_fps
        if distance <= threshold:
            continue
        if at_sec - last_cut_sec < min_shot_sec:
            continue
        if duration_sec - at_sec < min_shot_sec:
            continue
        headroom = max(1e-6, 1.0 - threshold)
        confidence = min(1.0, 0.5 + 0.5 * (distance - threshold) / headroom)
        cuts.append((at_sec, float(confidence)))
        last_cut_sec = at_sec

    starts = [(0.0, 1.0)] + cuts
    shots: list[Shot] = []
    for index, (start_sec, confidence) in enumerate(starts):
        end_sec = starts[index + 1][0] if index + 1 < len(starts) else duration_sec
        shots.append(
            Shot(
                index=index,
                start_sec=round(start_sec, 3),
                end_sec=round(end_sec, 3),
                duration_sec=round(end_sec - start_sec, 3),
                confidence=round(confidence, 3),
            )
        )
    return shots
