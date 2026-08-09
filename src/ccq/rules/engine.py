"""Rules engine: a pure function from FeatureSet to rule results.

No I/O, no clock, no randomness. The worker calls this; so does
scripts/rescore.py, which is the point of keeping features and reports in
separate stores.
"""

from __future__ import annotations

from ccq.models import FeatureSet, RuleResult, Summary
from ccq.rules.catalog import CATALOG, RuleSpec

_STATUSES = ("pass", "fail", "warn", "not_evaluated")
_TIERS = ("platform_research", "industry_consensus", "team_opinion")


def _gate(features: FeatureSet, spec: RuleSpec) -> str | None:
    """Return a not_evaluated reason if any stage this rule reads was degraded.

    This is the mechanism that stops a rule from silently passing on missing
    data. An OCR stage that returns nothing because it crashed and one that
    returns nothing because the ad has no text are the same empty list; only the
    warning distinguishes them.
    """
    blocking = [
        w for w in features.extraction_warnings if w.stage in spec.depends_on_stages
    ]
    if not blocking:
        return None
    codes = ", ".join(f"{w.stage}:{w.code}" for w in blocking)
    return f"upstream extraction degraded ({codes})"


def evaluate(features: FeatureSet, metadata: dict | None = None) -> list[RuleResult]:
    metadata = metadata or {}
    results: list[RuleResult] = []

    for spec in CATALOG:
        gated = _gate(features, spec)
        if gated is not None:
            results.append(
                RuleResult(
                    rule_id=spec.rule_id,
                    rule_version=spec.rule_version,
                    status="not_evaluated",
                    evidence_tier=spec.evidence_tier,
                    title=spec.title,
                    rationale=spec.rationale,
                    detail="Not evaluated.",
                    observed={},
                    thresholds=dict(spec.thresholds),
                    reads=list(spec.reads),
                    not_evaluated_reason=gated,
                )
            )
            continue

        outcome = spec.evaluate(features, metadata, spec.thresholds)
        results.append(
            RuleResult(
                rule_id=spec.rule_id,
                rule_version=spec.rule_version,
                status=outcome.status,
                evidence_tier=spec.evidence_tier,
                title=spec.title,
                rationale=spec.rationale,
                detail=outcome.detail,
                observed=outcome.observed,
                thresholds=dict(spec.thresholds),
                reads=list(spec.reads),
                not_evaluated_reason=outcome.not_evaluated_reason,
            )
        )

    return results


def summarize(results: list[RuleResult]) -> Summary:
    counts = {status: 0 for status in _STATUSES}
    by_tier = {tier: {status: 0 for status in _STATUSES} for tier in _TIERS}
    for result in results:
        counts[result.status] += 1
        by_tier[result.evidence_tier][result.status] += 1
    return Summary(counts=counts, by_evidence_tier=by_tier)
