"""Job and metadata database (design 6.3), plus the job queue.

The jobs table IS the queue. At the volume this design targets for a single
node - 6.5 says one worker pulling off a queue is plenty at 1-10 videos/day -
a broker would be a service to operate for no throughput gain. The claim is a
single atomic UPDATE ... RETURNING, so multiple workers can run safely against
one SQLite file. Moving to Postgres means changing the URL and adding
SKIP LOCKED; moving to a real broker means replacing claim_job() alone.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    create_engine,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from ccq import config


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Creative(Base):
    __tablename__ = "creatives"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    content_sha256: Mapped[str] = mapped_column(String, index=True, unique=True)
    blob_ext: Mapped[str] = mapped_column(String)
    filename: Mapped[str | None] = mapped_column(String, nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    duration_sec: Mapped[float] = mapped_column()
    advertiser_id: Mapped[str | None] = mapped_column(String, nullable=True)
    vertical: Mapped[str | None] = mapped_column(String, nullable=True)
    campaign_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    creative_id: Mapped[str] = mapped_column(ForeignKey("creatives.id"), index=True)
    status: Mapped[str] = mapped_column(String, index=True)  # queued|processing|completed|failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    stage: Mapped[str | None] = mapped_column(String, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String, nullable=True)
    feature_set_id: Mapped[str | None] = mapped_column(String, nullable=True)
    report_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ReportIndex(Base):
    """Index over the report store. The report bodies live as immutable JSON
    files (design 6.3: a new ruleset produces a new record, never an overwrite);
    this table exists so 'latest report for creative X' is a query rather than a
    directory scan."""

    __tablename__ = "report_index"

    report_id: Mapped[str] = mapped_column(String, primary_key=True)
    creative_id: Mapped[str] = mapped_column(ForeignKey("creatives.id"), index=True)
    feature_set_id: Mapped[str] = mapped_column(String, index=True)
    report_version: Mapped[str] = mapped_column(String)
    ruleset_version: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


_engine = None


def engine():
    global _engine
    if _engine is None:
        config.ensure_dirs()
        _engine = create_engine(f"sqlite:///{config.DB_PATH}", future=True)
    return _engine


def init_db() -> None:
    Base.metadata.create_all(engine())


def session() -> Session:
    return Session(engine(), future=True)


def claim_job() -> str | None:
    """Atomically move the oldest queued job to processing. Returns its id.

    One statement, so two workers cannot claim the same row: SQLite serializes
    the write and the second UPDATE matches nothing.
    """
    stmt = text(
        """
        UPDATE jobs
           SET status = 'processing',
               attempts = attempts + 1,
               started_at = :now
         WHERE id = (
               SELECT id FROM jobs
                WHERE status = 'queued'
                ORDER BY created_at
                LIMIT 1
         )
     RETURNING id
        """
    )
    with session() as sess:
        row = sess.execute(stmt, {"now": utcnow()}).fetchone()
        sess.commit()
        return row[0] if row else None
