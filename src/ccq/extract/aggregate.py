"""Turn raw detections into the signals the rules read."""

from __future__ import annotations

import numpy as np

from ccq.models import LongestShot, PacingSignal, ScenesSignal, Shot, Signals

EXTRACTOR_VERSION = "1.0.0"


def compute_pacing(shots: list[Shot], duration_sec: float) -> PacingSignal:
    lengths = np.array([shot.duration_sec for shot in shots], dtype=np.float64)
    mean = float(lengths.mean())

    # Coefficient of variation: std/mean. Scale-free, so a 6-second ad and a
    # 60-second ad are judged on the same number. Undefined for a single shot;
    # R5 gates on shot count before reading it, but return 0.0 rather than nan
    # so the field is always JSON-serializable.
    cv = float(lengths.std() / mean) if len(lengths) > 1 and mean > 0 else 0.0

    longest_index = int(lengths.argmax())
    longest = LongestShot(
        index=shots[longest_index].index,
        start_sec=shots[longest_index].start_sec,
        duration_sec=shots[longest_index].duration_sec,
    )

    cuts = max(0, len(shots) - 1)
    return PacingSignal(
        cuts_per_second=round(cuts / duration_sec, 4) if duration_sec > 0 else 0.0,
        mean_shot_sec=round(mean, 3),
        median_shot_sec=round(float(np.median(lengths)), 3),
        p90_shot_sec=round(float(np.percentile(lengths, 90)), 3),
        shot_length_cv=round(cv, 4),
        longest_shot=longest,
    )


def build_signals(shots: list[Shot], duration_sec: float) -> Signals:
    return Signals(
        scenes=ScenesSignal(count=len(shots), boundaries=shots),
        pacing=compute_pacing(shots, duration_sec),
    )
