"""The ingestion pipeline's shape, shared by the API (which starts and retries
runs) and the worker (which executes them).

A run is four stages. Each stage is one row in ``jobs`` (``type`` = the stage)
and one Celery task; the document's ``status`` names the stage in progress::

    uploaded → parsing → classifying → extracting → embedding → indexed
                    ╰──────────────┴─────────────┴────────────┴──→ failed

The job row is the source of truth for a stage: a task claims it under a row
lock before doing any work, so a redelivered or duplicated task finds the stage
already running or done and does nothing. That is what makes retries safe.
"""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from researchlens_core.db.models import Document, DocumentStatus, Job, JobStatus, JobType


class Stage(enum.StrEnum):
    PARSE = "parse"
    CLASSIFY = "classify"
    EXTRACT = "extract"
    EMBED = "embed"

    @property
    def job_type(self) -> JobType:
        return JobType(self.value)

    @property
    def document_status(self) -> DocumentStatus:
        return _STAGE_STATUS[self]

    @property
    def task_name(self) -> str:
        return _STAGE_TASK[self]


STAGES: tuple[Stage, ...] = (Stage.PARSE, Stage.CLASSIFY, Stage.EXTRACT, Stage.EMBED)

_STAGE_STATUS = {
    Stage.PARSE: DocumentStatus.PARSING,
    Stage.CLASSIFY: DocumentStatus.CLASSIFYING,
    Stage.EXTRACT: DocumentStatus.EXTRACTING,
    Stage.EMBED: DocumentStatus.EMBEDDING,
}

# The prefixes match TASK_ROUTES: parsing is CPU-bound, the rest will be model
# inference, so they can be scaled on different machines later.
_STAGE_TASK = {
    Stage.PARSE: "researchlens.parse.document",
    Stage.CLASSIFY: "researchlens.ml.classify",
    Stage.EXTRACT: "researchlens.ml.extract",
    Stage.EMBED: "researchlens.ml.embed",
}

TASK_ROUTES: dict[str, dict[str, str]] = {
    "researchlens.parse.*": {"queue": "parse"},
    "researchlens.ml.*": {"queue": "ml"},
}
QUEUES: tuple[str, ...] = ("default", "parse", "ml")


def next_stage(stage: Stage) -> Stage | None:
    index = STAGES.index(stage)
    return STAGES[index + 1] if index + 1 < len(STAGES) else None


def create_stage_jobs(session: Session, document: Document) -> list[Job]:
    """One pending job per stage, created with the document."""
    jobs = [
        Job(
            workspace_id=document.workspace_id,
            document_id=document.id,
            type=stage.job_type,
            status=JobStatus.PENDING,
            progress=0.0,
            attempts=0,
        )
        for stage in STAGES
    ]
    session.add_all(jobs)
    return jobs


def stage_jobs(
    session: Session,
    document_ids: list[uuid.UUID],
    *,
    workspace_id: uuid.UUID | None = None,
) -> dict[uuid.UUID, list[Job]]:
    """Stage jobs for many documents in one query, in pipeline order."""
    if not document_ids:
        return {}
    order = {stage.job_type: index for index, stage in enumerate(STAGES)}
    query = select(Job).where(
        Job.document_id.in_(document_ids),
        Job.type.in_([stage.job_type for stage in STAGES]),
    )
    if workspace_id is not None:
        query = query.where(Job.workspace_id == workspace_id)
    rows = session.scalars(query).all()
    grouped: dict[uuid.UUID, list[Job]] = {doc_id: [] for doc_id in document_ids}
    for job in rows:
        assert job.document_id is not None
        grouped[job.document_id].append(job)
    for jobs in grouped.values():
        jobs.sort(key=lambda job: order[job.type])
    return grouped


def first_unfinished_stage(session: Session, document: Document) -> Stage | None:
    jobs = stage_jobs(session, [document.id])[document.id]
    done = {job.type for job in jobs if job.status is JobStatus.SUCCEEDED}
    return next((stage for stage in STAGES if stage.job_type not in done), None)


def reset_for_retry(session: Session, document: Document) -> Stage | None:
    """Prepare a failed document to run again from the stage that failed.

    Succeeded stages are kept — the rerun resumes rather than restarts. Returns
    the stage to dispatch, or ``None`` if every stage already succeeded.
    """
    jobs = stage_jobs(session, [document.id])[document.id]
    existing = {job.type for job in jobs}
    for stage in STAGES:  # Recreate any stage row that is missing.
        if stage.job_type not in existing:
            session.add(
                Job(
                    workspace_id=document.workspace_id,
                    document_id=document.id,
                    type=stage.job_type,
                    status=JobStatus.PENDING,
                    progress=0.0,
                    attempts=0,
                )
            )
    for job in jobs:
        if job.status is not JobStatus.SUCCEEDED:
            job.status = JobStatus.PENDING
            job.error = None
            job.progress = 0.0
            job.started_at = None
            job.finished_at = None
    session.flush()

    resume_at = first_unfinished_stage(session, document)
    document.error = None
    document.status = DocumentStatus.UPLOADED if resume_at else DocumentStatus.INDEXED
    return resume_at
