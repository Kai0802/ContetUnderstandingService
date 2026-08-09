"""Feature store.

Kept separate from the report store on purpose (design 6.3): extraction is the
expensive stage, scoring is not, so a ruleset change must be rescorable without
touching ffmpeg. scripts/rescore.py is the test of whether that separation is
real - if it ever needs a video file, this design has broken.

Features are content-addressed, so a report naming a feature_set_id names the
exact bytes it was scored against.
"""

from __future__ import annotations

from pathlib import Path

from ccq import config
from ccq.models import FeatureSet


def _path_for(feature_set_id: str) -> Path:
    return config.FEATURE_DIR / f"{feature_set_id.removeprefix('sha256:')}.json"


def put(features: FeatureSet) -> str:
    feature_set_id = features.content_id()
    path = _path_for(feature_set_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(features.model_dump_json(indent=2))
    return feature_set_id


def get(feature_set_id: str) -> FeatureSet:
    return FeatureSet.model_validate_json(_path_for(feature_set_id).read_text())
