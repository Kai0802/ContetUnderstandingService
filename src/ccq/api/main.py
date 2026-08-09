"""FastAPI service (design 6.1).

The synchronous path does exactly three things: validate, store, enqueue. All
extraction happens in the worker process. A 202 with an id is the contract; a
client that wants the report polls GET /v1/creatives/{id}.

Not implemented yet, deliberately: ingest by video_url, and webhook
registration. Both are additive to this contract rather than changes to it.
"""

from __future__ import annotations

import tempfile
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select

from ccq import config
from ccq.api.schemas import CreativeAccepted, CreativeStatus, JobError
from ccq.extract import decode
from ccq.models import Report
from ccq.rules.version import RULESET_VERSION
from ccq.storage import blobs, db, reports as report_store

@asynccontextmanager
async def lifespan(_app: FastAPI):
    config.ensure_dirs()
    db.init_db()
    yield


app = FastAPI(
    title="Creative Quality Understanding Service",
    version="0.1.0",
    description=(
        "Rule-based creative diagnostics for short-form video ads. Reports are "
        "diagnostic, not predictive: no field here estimates how an ad will "
        "perform."
    ),
    lifespan=lifespan,
)


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "ruleset_version": RULESET_VERSION}


def _validate_and_store(upload: UploadFile) -> tuple[str, str, int, float]:
    """Write to temp, validate with ffprobe, promote into the blob store.

    Probing before promoting keeps unreadable uploads out of the content store.
    """
    suffix = Path(upload.filename or "").suffix.lower() or ".mp4"
    ext = suffix.lstrip(".")

    size_bytes = 0
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        temp_path = Path(tmp.name)
        while chunk := upload.file.read(1024 * 1024):
            size_bytes += len(chunk)
            if size_bytes > config.MAX_UPLOAD_BYTES:
                tmp.close()
                temp_path.unlink(missing_ok=True)
                raise HTTPException(
                    status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"upload exceeds {config.MAX_UPLOAD_BYTES} bytes",
                )
            tmp.write(chunk)

    try:
        probed = decode.probe(temp_path)
    except decode.DecodeError as exc:
        temp_path.unlink(missing_ok=True)
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail=f"unreadable video: {exc}"
        ) from exc

    if not (config.MIN_DURATION_SEC <= probed.duration_sec <= config.MAX_DURATION_SEC):
        temp_path.unlink(missing_ok=True)
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=(
                f"duration {probed.duration_sec:.2f}s outside accepted range "
                f"{config.MIN_DURATION_SEC}-{config.MAX_DURATION_SEC}s"
            ),
        )

    content_sha256, _ = blobs.promote(temp_path, ext)
    return content_sha256, ext, size_bytes, probed.duration_sec


@app.post(
    "/v1/creatives",
    response_model=CreativeAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def submit_creative(
    file: UploadFile = File(...),
    advertiser_id: str | None = Form(None),
    vertical: str | None = Form(None),
    campaign_id: str | None = Form(None),
) -> CreativeAccepted:
    content_sha256, ext, size_bytes, duration_sec = _validate_and_store(file)

    with db.session() as sess:
        # Content-addressed dedupe (design 6.5): the same bytes resubmitted
        # return the existing creative rather than paying for extraction twice.
        existing = sess.execute(
            select(db.Creative).where(db.Creative.content_sha256 == content_sha256)
        ).scalar_one_or_none()

        if existing is not None:
            job = sess.execute(
                select(db.Job)
                .where(db.Job.creative_id == existing.id)
                .order_by(db.Job.created_at.desc())
                .limit(1)
            ).scalar_one()
            return CreativeAccepted(
                creative_id=existing.id,
                job_id=job.id,
                status=job.status,
                duplicate_of_existing=True,
            )

        creative_id = str(uuid.uuid4())
        job_id = str(uuid.uuid4())
        sess.add(
            db.Creative(
                id=creative_id,
                content_sha256=content_sha256,
                blob_ext=ext,
                filename=file.filename,
                size_bytes=size_bytes,
                duration_sec=duration_sec,
                advertiser_id=advertiser_id,
                vertical=vertical,
                campaign_id=campaign_id,
            )
        )
        sess.add(db.Job(id=job_id, creative_id=creative_id, status="queued", attempts=0))
        sess.commit()

    return CreativeAccepted(creative_id=creative_id, job_id=job_id, status="queued")


def _latest_job(creative_id: str) -> db.Job:
    with db.session() as sess:
        if sess.get(db.Creative, creative_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="unknown creative_id")
        return sess.execute(
            select(db.Job)
            .where(db.Job.creative_id == creative_id)
            .order_by(db.Job.created_at.desc())
            .limit(1)
        ).scalar_one()


@app.get("/v1/creatives/{creative_id}", response_model=CreativeStatus)
def get_creative(creative_id: str) -> CreativeStatus:
    job = _latest_job(creative_id)

    error = None
    if job.status == "failed":
        error = JobError(
            stage=job.stage,
            code=job.error_code or "unknown",
            message=job.error_message or "",
        )

    report = None
    if job.status == "completed":
        report = report_store.latest_for_creative(creative_id)

    return CreativeStatus(
        creative_id=creative_id,
        status=job.status,
        attempts=job.attempts,
        report=report,
        error=error,
    )


@app.get("/v1/creatives/{creative_id}/report", response_model=Report)
def get_report(creative_id: str) -> Report:
    job = _latest_job(creative_id)
    report = report_store.latest_for_creative(creative_id)
    if report is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"no report available; job status is '{job.status}'",
        )
    return report


@app.get("/v1/creatives/{creative_id}/reports")
def list_reports(creative_id: str) -> dict:
    """Report history. Reports are immutable and a rescore appends, so a
    creative accumulates one report per ruleset version it has been scored
    under - this is the audit trail design 6.3 asks for."""
    _latest_job(creative_id)
    rows = report_store.history_for_creative(creative_id)
    return {
        "creative_id": creative_id,
        "reports": [
            {
                "report_id": row.report_id,
                "ruleset_version": row.ruleset_version,
                "report_version": row.report_version,
                "feature_set_id": row.feature_set_id,
                "created_at": row.created_at,
            }
            for row in rows
        ],
    }
