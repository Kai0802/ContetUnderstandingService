"""Report store: append-only JSON documents plus a DB index.

Design 6.3: a new rule or model version produces a new report record, not an
overwrite. Writing a report id that already exists is a bug, not an update, so
it raises rather than clobbering.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from ccq import config
from ccq.models import Report
from ccq.storage import db


def _path_for(creative_id: str, report_id: str) -> Path:
    return config.REPORT_DIR / creative_id / f"{report_id}.json"


def put(report: Report) -> str:
    path = _path_for(report.creative_id, report.report_id)
    if path.exists():
        raise FileExistsError(f"report {report.report_id} already written")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report.model_dump_json(indent=2))

    with db.session() as sess:
        sess.add(
            db.ReportIndex(
                report_id=report.report_id,
                creative_id=report.creative_id,
                feature_set_id=report.pipeline.feature_set_id,
                report_version=report.report_version,
                ruleset_version=report.ruleset_version,
            )
        )
        sess.commit()
    return report.report_id


def get(creative_id: str, report_id: str) -> Report:
    return Report.model_validate_json(_path_for(creative_id, report_id).read_text())


def latest_for_creative(creative_id: str) -> Report | None:
    with db.session() as sess:
        row = sess.execute(
            select(db.ReportIndex)
            .where(db.ReportIndex.creative_id == creative_id)
            .order_by(db.ReportIndex.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
    if row is None:
        return None
    return get(creative_id, row.report_id)


def history_for_creative(creative_id: str) -> list[db.ReportIndex]:
    with db.session() as sess:
        return list(
            sess.execute(
                select(db.ReportIndex)
                .where(db.ReportIndex.creative_id == creative_id)
                .order_by(db.ReportIndex.created_at.desc())
            ).scalars()
        )
