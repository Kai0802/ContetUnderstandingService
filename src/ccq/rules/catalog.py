"""The rule catalog.

A rule is data (id, tier, rationale, thresholds, declared feature reads) plus a
predicate over a FeatureSet. Thresholds live on the spec and are copied into
every result so the report publishes the constants it judged you against.

Only R5 is implemented in this build. R1-R4 from the approved rule set need
OCR (R2, R3), motion energy (R1, R4), or both, and are not in the catalog until
their extractors exist.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ccq.models import EvidenceTier, FeatureSet, RuleStatus


@dataclass(frozen=True)
class RuleOutcome:
    status: RuleStatus
    detail: str
    observed: dict = field(default_factory=dict)
    not_evaluated_reason: str | None = None


@dataclass(frozen=True)
class RuleSpec:
    rule_id: str
    rule_version: str
    evidence_tier: EvidenceTier
    title: str
    rationale: str
    reads: tuple[str, ...]
    depends_on_stages: tuple[str, ...]
    thresholds: dict
    evaluate: Callable[[FeatureSet, dict, dict], RuleOutcome]


def _eval_shot_variety(
    features: FeatureSet, metadata: dict, thresholds: dict
) -> RuleOutcome:
    shot_count = features.signals.scenes.count
    min_shots = thresholds["min_shots"]
    cv = features.signals.pacing.shot_length_cv

    if shot_count < min_shots:
        return RuleOutcome(
            status="not_evaluated",
            detail=f"{shot_count} shot(s) detected.",
            observed={"shot_count": shot_count},
            not_evaluated_reason=(
                f"shot-length variation is not meaningful below {min_shots} shots"
            ),
        )

    observed = {"shot_length_cv": round(cv, 4), "shot_count": shot_count}
    floor = thresholds["min_shot_length_cv"]
    if cv >= floor:
        return RuleOutcome(
            status="pass",
            detail=(
                f"Shot lengths vary across {shot_count} shots "
                f"(coefficient of variation {cv:.2f}, floor {floor:.2f})."
            ),
            observed=observed,
        )
    return RuleOutcome(
        status="warn",
        detail=(
            f"Shot lengths are near-uniform across {shot_count} shots "
            f"(coefficient of variation {cv:.2f}, below floor {floor:.2f})."
        ),
        observed=observed,
    )


R5_SHOT_VARIETY = RuleSpec(
    rule_id="pacing.shot_variety",
    rule_version="1.0.0",
    evidence_tier="team_opinion",
    title="Shot lengths vary rather than being uniform",
    rationale=(
        "Uniform shot lengths read as monotonous and predictable, reducing reason "
        "to keep watching; falsified if shot-length variance shows no relationship "
        "to completion within a vertical."
    ),
    reads=("signals.pacing.shot_length_cv", "signals.scenes.count"),
    depends_on_stages=("scenes",),
    thresholds={"min_shot_length_cv": 0.35, "min_shots": 3},
    evaluate=_eval_shot_variety,
)


# Iteration order is part of the contract: the same feature set and ruleset
# version must always produce a byte-identical rules array.
CATALOG: tuple[RuleSpec, ...] = (R5_SHOT_VARIETY,)
