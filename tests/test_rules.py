"""Rules engine tests.

No video, no ffmpeg, no database. The engine is a pure function over a
FeatureSet, and these tests are what that claim is worth.
"""

from __future__ import annotations

from ccq.models import (
    ExtractionWarning,
    FeatureSet,
    MediaInfo,
    PacingSignal,
    ScenesSignal,
    Shot,
    Signals,
)
from ccq.rules import engine
from ccq.rules.catalog import R5_SHOT_VARIETY


def make_features(
    shot_lengths: list[float], warnings: list[ExtractionWarning] | None = None
) -> FeatureSet:
    shots = []
    cursor = 0.0
    for index, length in enumerate(shot_lengths):
        shots.append(
            Shot(
                index=index,
                start_sec=cursor,
                end_sec=cursor + length,
                duration_sec=length,
                confidence=1.0 if index == 0 else 0.9,
            )
        )
        cursor += length

    import numpy as np

    lengths = np.array(shot_lengths, dtype=float)
    cv = float(lengths.std() / lengths.mean()) if len(lengths) > 1 else 0.0

    return FeatureSet(
        feature_set_version="0.1.0",
        extractor_versions={"scene_detector": "1.0.0"},
        media=MediaInfo(
            duration_sec=cursor,
            width=1080,
            height=1920,
            aspect_ratio="9:16",
            fps=30.0,
            frames_sampled=int(cursor * 8),
            sampling="fixed_fps@8",
        ),
        signals=Signals(
            scenes=ScenesSignal(count=len(shots), boundaries=shots),
            pacing=PacingSignal(
                cuts_per_second=(len(shots) - 1) / cursor if cursor else 0.0,
                mean_shot_sec=float(lengths.mean()),
                median_shot_sec=float(np.median(lengths)),
                p90_shot_sec=float(np.percentile(lengths, 90)),
                shot_length_cv=cv,
                longest_shot=None,
            ),
        ),
        extraction_warnings=warnings or [],
    )


def only_result(features: FeatureSet):
    results = engine.evaluate(features)
    assert len(results) == 1
    return results[0]


def test_varied_shot_lengths_pass():
    result = only_result(make_features([1.0, 3.5, 1.2, 4.0]))
    assert result.rule_id == "pacing.shot_variety"
    assert result.status == "pass"
    assert result.observed["shot_length_cv"] >= 0.35


def test_uniform_shot_lengths_warn():
    result = only_result(make_features([2.0, 2.0, 2.0, 2.0]))
    assert result.status == "warn"
    assert result.observed["shot_length_cv"] == 0.0


def test_warn_is_the_worst_this_rule_can_return():
    """R5 is team_opinion tier and must never fail a creative - see the rule set
    rationale. A threshold edit that turns this into a fail is a product change,
    not a tuning change."""
    for lengths in ([2.0, 2.0, 2.0, 2.0], [1.0, 3.5, 1.2, 4.0], [0.5, 0.5, 0.5]):
        assert only_result(make_features(lengths)).status != "fail"


def test_too_few_shots_is_not_evaluated_not_pass():
    result = only_result(make_features([5.0]))
    assert result.status == "not_evaluated"
    assert "below" in result.not_evaluated_reason or "meaningful" in result.not_evaluated_reason
    assert result.observed["shot_count"] == 1


def test_two_shots_still_below_gate():
    assert only_result(make_features([1.0, 4.0])).status == "not_evaluated"


def test_degraded_upstream_stage_blocks_evaluation():
    """The whole point of the gate: a rule must not pass on data it cannot
    trust. Same shot lengths as the passing case, but the scenes stage warned."""
    clean = only_result(make_features([1.0, 3.5, 1.2, 4.0]))
    assert clean.status == "pass"

    degraded = only_result(
        make_features(
            [1.0, 3.5, 1.2, 4.0],
            warnings=[
                ExtractionWarning(
                    stage="scenes", code="insufficient_frames", message="3 frames"
                )
            ],
        )
    )
    assert degraded.status == "not_evaluated"
    assert "scenes:insufficient_frames" in degraded.not_evaluated_reason


def test_unrelated_stage_warning_does_not_block():
    degraded = only_result(
        make_features(
            [1.0, 3.5, 1.2, 4.0],
            warnings=[
                ExtractionWarning(stage="ocr", code="low_confidence", message="x")
            ],
        )
    )
    assert degraded.status == "pass"


def test_result_publishes_its_thresholds_and_reads():
    result = only_result(make_features([1.0, 3.5, 1.2, 4.0]))
    assert result.thresholds == R5_SHOT_VARIETY.thresholds
    assert result.reads == list(R5_SHOT_VARIETY.reads)
    assert result.evidence_tier == "team_opinion"


def test_evaluation_is_deterministic():
    features = make_features([1.0, 3.5, 1.2, 4.0])
    first = [r.model_dump() for r in engine.evaluate(features)]
    second = [r.model_dump() for r in engine.evaluate(features)]
    assert first == second


def test_summary_counts_by_tier():
    results = engine.evaluate(make_features([2.0, 2.0, 2.0, 2.0]))
    summary = engine.summarize(results)
    assert summary.counts == {"pass": 0, "fail": 0, "warn": 1, "not_evaluated": 0}
    assert summary.by_evidence_tier["team_opinion"]["warn"] == 1
    # Nothing in this build is validated against outcome data.
    assert sum(summary.by_evidence_tier["platform_research"].values()) == 0


def test_no_composite_score_field():
    """Design 3.1/3.4: the report must not emit a single number that reads as a
    model output."""
    summary = engine.summarize(engine.evaluate(make_features([2.0, 2.0, 2.0])))
    dumped = summary.model_dump()
    assert set(dumped) == {"counts", "by_evidence_tier"}
