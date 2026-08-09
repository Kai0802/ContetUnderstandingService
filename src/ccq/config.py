"""Configuration constants.

Thresholds that a rule reads are NOT here - they live on the rule spec in
rules/catalog.py and are published in the report, so a reader can disagree
with the number. This file holds infrastructure and extractor settings only.
"""

from __future__ import annotations

import os
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]

DATA_DIR = Path(os.environ.get("CCQ_DATA_DIR", _REPO_ROOT / "data"))
BLOB_DIR = DATA_DIR / "blobs"
FEATURE_DIR = DATA_DIR / "features"
REPORT_DIR = DATA_DIR / "reports"
DB_PATH = DATA_DIR / "ccq.db"

# Ingest validation. Design 6.1: the synchronous path validates and enqueues,
# nothing more.
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
MIN_DURATION_SEC = 1.0
MAX_DURATION_SEC = 180.0

# Frame sampling (extract/decode.py). Fixed-rate for now; design 6.2 calls for
# densifying around detected cuts, which is not implemented yet and is only
# worth doing once a per-frame extractor (OCR) exists to consume the extra
# frames.
SAMPLE_FPS = 8.0
SAMPLE_WIDTH = 64
SAMPLE_HEIGHT = 64

# Shot boundary detection (extract/scenes.py).
SCENE_HIST_BINS = 64
SCENE_CUT_THRESHOLD = 0.30
SCENE_MIN_SHOT_SEC = 0.35

# Worker loop.
WORKER_POLL_SEC = 1.0
WORKER_MAX_ATTEMPTS = 3


def ensure_dirs() -> None:
    for path in (DATA_DIR, BLOB_DIR, FEATURE_DIR, REPORT_DIR):
        path.mkdir(parents=True, exist_ok=True)
