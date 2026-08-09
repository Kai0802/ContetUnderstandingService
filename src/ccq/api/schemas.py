"""API request/response bodies. Distinct from models.py, which is the stored
report shape - the two version independently."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from ccq.models import Report


class CreativeAccepted(BaseModel):
    creative_id: str
    job_id: str
    status: Literal["queued", "processing", "completed", "failed"]
    duplicate_of_existing: bool = False


class JobError(BaseModel):
    stage: str | None = None
    code: str
    message: str


class CreativeStatus(BaseModel):
    creative_id: str
    status: Literal["queued", "processing", "completed", "failed"]
    attempts: int
    report: Report | None = None
    error: JobError | None = None
