#!/usr/bin/env python
"""Re-run the current ruleset over already-extracted features.

This script is the test of whether the design 6.3 split between the feature
store and the report store is real. It imports nothing from ccq.extract and
never touches a video file. If a future change makes rescoring require ffmpeg,
this script breaks, and that break is the signal.

Usage:
    python scripts/rescore.py <creative_id> [<creative_id> ...]
    python scripts/rescore.py --all
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import select

from ccq.storage import db, features as feature_store, reports as report_store
from ccq.worker.pipeline import build_report


def rescore(creative_id: str) -> str | None:
    with db.session() as sess:
        creative = sess.get(db.Creative, creative_id)
        if creative is None:
            print(f"{creative_id}: unknown creative", file=sys.stderr)
            return None
        job = sess.execute(
            select(db.Job)
            .where(db.Job.creative_id == creative_id, db.Job.feature_set_id.isnot(None))
            .order_by(db.Job.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        metadata = {
            "advertiser_id": creative.advertiser_id,
            "vertical": creative.vertical,
            "campaign_id": creative.campaign_id,
        }

    if job is None:
        print(f"{creative_id}: no extracted features, nothing to rescore", file=sys.stderr)
        return None

    features = feature_store.get(job.feature_set_id)
    report = build_report(creative_id, features, job.feature_set_id, metadata)
    report_store.put(report)
    print(
        f"{creative_id}: report {report.report_id} "
        f"ruleset={report.ruleset_version} features={job.feature_set_id[:19]}... "
        f"counts={report.summary.counts}"
    )
    return report.report_id


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("creative_ids", nargs="*")
    parser.add_argument("--all", action="store_true", help="rescore every creative")
    args = parser.parse_args()

    db.init_db()

    if args.all:
        with db.session() as sess:
            ids = list(sess.execute(select(db.Creative.id)).scalars())
    else:
        ids = args.creative_ids

    if not ids:
        parser.error("pass at least one creative_id, or --all")

    for creative_id in ids:
        rescore(creative_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
