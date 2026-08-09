"""Pipeline stages (design 6.2), minus the extractors that do not exist yet.

Implemented: decode/sample -> scenes -> aggregate -> rules -> persist.
Absent: OCR, motion energy, hook detection.

Each stage is wrapped so a failure carries the stage name. Design 7 names silent
partial failure in a multi-stage async pipeline as the most likely incident, so
a failure must say which stage, and degraded-but-successful output must leave an
ExtractionWarning that the rules engine can gate on.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path

from ccq import config
from ccq.extract import aggregate, decode, scenes
from ccq.models import (
    ExtractionWarning,
    FeatureSet,
    MediaInfo,
    PipelineInfo,
    Report,
)
from ccq.rules import engine
from ccq.rules.version import (
    FEATURE_SET_VERSION,
    REPORT_VERSION,
    RULESET_VERSION,
)
from ccq.storage import db, features as feature_store, reports as report_store

EXTRACTOR_VERSIONS = {
    "sampler": decode.EXTRACTOR_VERSION,
    "scene_detector": scenes.EXTRACTOR_VERSION,
    "aggregator": aggregate.EXTRACTOR_VERSION,
}


class StageError(RuntimeError):
    def __init__(self, stage: str, code: str, message: str):
        super().__init__(f"[{stage}/{code}] {message}")
        self.stage = stage
        self.code = code
        self.message = message


@dataclass(frozen=True)
class PipelineOutput:
    feature_set_id: str
    report_id: str


def extract(video_path: Path) -> FeatureSet:
    """Run the extractors. Pure with respect to storage - takes a path, returns
    a feature set. The worker persists it; tests call it directly."""
    warnings: list[ExtractionWarning] = []

    try:
        probed = decode.probe(video_path)
    except decode.DecodeError as exc:
        raise StageError("decode", "probe_failed", str(exc)) from exc

    try:
        frames = decode.sample_frames(
            video_path, config.SAMPLE_FPS, config.SAMPLE_WIDTH, config.SAMPLE_HEIGHT
        )
    except decode.DecodeError as exc:
        raise StageError("decode", "sample_failed", str(exc)) from exc

    try:
        distances = scenes.frame_distances(frames, config.SCENE_HIST_BINS)
        shots = scenes.detect_shots(
            distances,
            config.SAMPLE_FPS,
            probed.duration_sec,
            config.SCENE_CUT_THRESHOLD,
            config.SCENE_MIN_SHOT_SEC,
        )
    except Exception as exc:  # noqa: BLE001 - stage boundary
        raise StageError("scenes", "detection_failed", str(exc)) from exc

    # Too few sampled frames to say anything about shot structure. The stage
    # succeeded, so this is a warning rather than a failure - and it is what
    # stops R5 from reading a shot count derived from three frames.
    if frames.shape[0] < config.SAMPLE_FPS:
        warnings.append(
            ExtractionWarning(
                stage="scenes",
                code="insufficient_frames",
                message=(
                    f"{frames.shape[0]} frames sampled at {config.SAMPLE_FPS} fps; "
                    "fewer than one second of samples"
                ),
            )
        )

    signals = aggregate.build_signals(shots, probed.duration_sec)

    return FeatureSet(
        feature_set_version=FEATURE_SET_VERSION,
        extractor_versions=EXTRACTOR_VERSIONS,
        media=MediaInfo(
            duration_sec=round(probed.duration_sec, 3),
            width=probed.width,
            height=probed.height,
            aspect_ratio=decode.aspect_ratio(probed.width, probed.height),
            fps=round(probed.fps, 3),
            frames_sampled=int(frames.shape[0]),
            sampling=f"fixed_fps@{config.SAMPLE_FPS:g}",
        ),
        signals=signals,
        extraction_warnings=warnings,
    )


def build_report(
    creative_id: str, features: FeatureSet, feature_set_id: str, metadata: dict
) -> Report:
    results = engine.evaluate(features, metadata)
    return Report(
        report_version=REPORT_VERSION,
        report_type="rule_based_diagnostic",
        ruleset_version=RULESET_VERSION,
        creative_id=creative_id,
        report_id=str(uuid.uuid4()),
        generated_at=db.utcnow(),
        pipeline=PipelineInfo(
            feature_set_id=feature_set_id,
            extractor_versions=features.extractor_versions,
        ),
        media=features.media,
        signals=features.signals,
        rules=results,
        summary=engine.summarize(results),
        extraction_warnings=features.extraction_warnings,
    )


def process(creative: db.Creative) -> PipelineOutput:
    from ccq.storage import blobs

    video_path = blobs.path_for(creative.content_sha256, creative.blob_ext)
    if not video_path.exists():
        raise StageError("decode", "blob_missing", f"no blob at {video_path}")

    features = extract(video_path)
    feature_set_id = feature_store.put(features)

    metadata = {
        "advertiser_id": creative.advertiser_id,
        "vertical": creative.vertical,
        "campaign_id": creative.campaign_id,
    }
    report = build_report(creative.id, features, feature_set_id, metadata)
    report_store.put(report)

    return PipelineOutput(feature_set_id=feature_set_id, report_id=report.report_id)
