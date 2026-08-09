"""Worker process: claim a job, run the pipeline, record the outcome.

Run with:  python -m ccq.worker.runner

A separate process from the API on purpose. Design 6.1 rejects holding an HTTP
connection open for the length of a CV pipeline, and running the pipeline in a
FastAPI background task would keep that coupling while only hiding it - a
restart of the API would lose in-flight work.
"""

from __future__ import annotations

import logging
import signal
import sys
import time

from ccq import config
from ccq.storage import db
from ccq.worker import pipeline

log = logging.getLogger("ccq.worker")

_shutdown = False


def _handle_signal(signum, _frame):
    global _shutdown
    log.info("signal %s received; finishing current job then exiting", signum)
    _shutdown = True


def run_one(job_id: str) -> None:
    with db.session() as sess:
        job = sess.get(db.Job, job_id)
        creative = sess.get(db.Creative, job.creative_id)
        attempts = job.attempts

    try:
        output = pipeline.process(creative)
    except pipeline.StageError as exc:
        _fail(job_id, attempts, exc.stage, exc.code, exc.message)
        log.error("job %s failed at stage %s: %s", job_id, exc.stage, exc.message)
        return
    except Exception as exc:  # noqa: BLE001 - worker must not die on one job
        _fail(job_id, attempts, "unknown", "unhandled_exception", repr(exc))
        log.exception("job %s failed unexpectedly", job_id)
        return

    with db.session() as sess:
        job = sess.get(db.Job, job_id)
        job.status = "completed"
        job.stage = None
        job.feature_set_id = output.feature_set_id
        job.report_id = output.report_id
        job.finished_at = db.utcnow()
        sess.commit()
    log.info("job %s completed report=%s", job_id, output.report_id)


def _fail(job_id: str, attempts: int, stage: str, code: str, message: str) -> None:
    """Requeue while attempts remain, otherwise mark failed.

    Retrying the whole video is the blunt version of design 7's per-stage retry.
    It is honest at this scale: with no stage-level checkpointing, resuming
    mid-pipeline would mean re-deriving state we did not persist.
    """
    with db.session() as sess:
        job = sess.get(db.Job, job_id)
        job.stage = stage
        job.error_code = code
        job.error_message = message[:1000]
        if attempts < config.WORKER_MAX_ATTEMPTS:
            job.status = "queued"
        else:
            job.status = "failed"
            job.finished_at = db.utcnow()
        sess.commit()


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    config.ensure_dirs()
    db.init_db()
    log.info("worker started; polling every %.1fs", config.WORKER_POLL_SEC)

    while not _shutdown:
        job_id = db.claim_job()
        if job_id is None:
            time.sleep(config.WORKER_POLL_SEC)
            continue
        log.info("claimed job %s", job_id)
        run_one(job_id)

    log.info("worker stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
