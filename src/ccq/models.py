"""Wire types: the feature set the extractors produce and the report the
rules engine produces.

Only the signals that are actually extracted appear here. Sections of the
schema proposed in docs/report_schema.md that have no extractor yet
(on_screen_text, hook) are absent rather than present-and-null, so a consumer
cannot mistake "not implemented" for "nothing found".
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

RuleStatus = Literal["pass", "fail", "warn", "not_evaluated"]
EvidenceTier = Literal["platform_research", "industry_consensus", "team_opinion"]


class MediaInfo(BaseModel):
    """Descriptive facts about the file. Not quality signals - these are here
    because the signals below are uninterpretable without them (cuts-per-second
    needs duration, normalized boxes will need dimensions)."""

    duration_sec: float
    width: int
    height: int
    aspect_ratio: str
    fps: float
    frames_sampled: int
    sampling: str


class Shot(BaseModel):
    index: int
    start_sec: float
    end_sec: float
    duration_sec: float
    confidence: float = Field(
        description="Confidence in the cut that STARTED this shot; 1.0 for shot 0, "
        "whose start is the beginning of the video rather than a detection."
    )


class LongestShot(BaseModel):
    index: int
    start_sec: float
    duration_sec: float


class ScenesSignal(BaseModel):
    count: int
    boundaries: list[Shot]


class PacingSignal(BaseModel):
    cuts_per_second: float
    mean_shot_sec: float
    median_shot_sec: float
    p90_shot_sec: float
    shot_length_cv: float
    longest_shot: LongestShot | None


class Signals(BaseModel):
    scenes: ScenesSignal
    pacing: PacingSignal


class ExtractionWarning(BaseModel):
    """A stage completed but produced degraded output. Rules that read a warned
    stage return not_evaluated rather than pass - see rules/engine.py."""

    stage: str
    code: str
    message: str


class FeatureSet(BaseModel):
    """The reusable artifact. Stored separately from reports (design 6.3) so
    that a ruleset change can be rescored without re-running extraction."""

    feature_set_version: str
    extractor_versions: dict[str, str]
    media: MediaInfo
    signals: Signals
    extraction_warnings: list[ExtractionWarning] = []

    def content_id(self) -> str:
        """Content address of this feature set. Identical extraction output
        yields an identical id, which is what makes a report auditable: the
        report names the exact features it scored."""
        canonical = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
        )
        return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


class RuleResult(BaseModel):
    rule_id: str
    rule_version: str
    status: RuleStatus
    evidence_tier: EvidenceTier
    title: str
    rationale: str
    detail: str
    observed: dict = {}
    thresholds: dict = {}
    reads: list[str] = []
    not_evaluated_reason: str | None = None


class PipelineInfo(BaseModel):
    feature_set_id: str
    extractor_versions: dict[str, str]


class Summary(BaseModel):
    """Counts only. There is deliberately no composite score - see design 3.1
    and 3.4. A single number would be read as a model output; this is a rubric."""

    counts: dict[str, int]
    by_evidence_tier: dict[str, dict[str, int]]


class Report(BaseModel):
    report_version: str
    report_type: Literal["rule_based_diagnostic"]
    ruleset_version: str
    creative_id: str
    report_id: str
    generated_at: datetime
    pipeline: PipelineInfo
    media: MediaInfo
    signals: Signals
    rules: list[RuleResult]
    summary: Summary
    extraction_warnings: list[ExtractionWarning] = []
