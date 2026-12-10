"""Executes one pipeline stage for one document, safely under redelivery.

``execute_stage`` is the whole contract, and it knows nothing about Celery:

1. **Claim.** Lock the stage's job row. If the stage already succeeded, report
   ``skipped`` (a duplicate message — the caller still dispatches the next
   stage, whose own claim is equally idempotent). If another task holds it,
   report ``busy``. If the document or job is gone, report ``gone``.
   Otherwise mark it running and move the document's status to the stage.
2. **Run** the stage handler, then mark the job succeeded *in the same
   transaction*, so a stage's effects and its "done" flag commit together.
3. **On error**, record it on the job; either ask the caller to retry with
   backoff, or — out of attempts, or a :class:`PermanentStageError` — fail the
   job and the document.

The Phase 1 handlers are placeholders except ``parse``, which opens the stored
PDF and records its page count. Later phases replace the bodies, not the
machinery.
"""

from __future__ import annotations

import datetime as dt
import enum
import io
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from researchlens_core import Settings, get_logger, get_settings, storage
from researchlens_core.db.models import Document, DocumentStatus, Job, JobStatus
from researchlens_core.db.session import session_scope
from researchlens_core.pdf import InvalidPdfError, inspect_pdf
from researchlens_core.pipeline import Stage, next_stage
from sqlalchemy import select
from sqlalchemy.orm import Session

log = get_logger(__name__)

MAX_ERROR_CHARS = 2000
MAX_BACKOFF_SECONDS = 300.0


class PermanentStageError(Exception):
    """Retrying cannot help (e.g. the PDF is unreadable); fail immediately."""


@dataclass
class StageContext:
    session: Session
    document: Document
    settings: Settings


StageHandler = Callable[[StageContext], dict[str, Any] | None]


# --------------------------------------------------------------------------
# Stage handlers
# --------------------------------------------------------------------------


def _placeholder_pause(ctx: StageContext) -> None:
    if ctx.settings.pipeline_stage_delay_seconds > 0:
        time.sleep(ctx.settings.pipeline_stage_delay_seconds)


def parse_stage(ctx: StageContext) -> dict[str, Any]:
    try:
        data = storage.get_bytes(ctx.document.storage_key)
    except Exception as exc:  # Transient: storage may be briefly unavailable.
        raise RuntimeError(f"could not read the stored file: {exc}") from exc
    try:
        info = inspect_pdf(io.BytesIO(data))
    except InvalidPdfError as exc:
        raise PermanentStageError(str(exc)) from exc
    ctx.document.num_pages = info.num_pages
    if not ctx.document.title and info.title:
        ctx.document.title = info.title
    ctx.document.parsed_at = dt.datetime.now(dt.UTC)
    _placeholder_pause(ctx)
    return {"num_pages": info.num_pages}


def classify_stage(ctx: StageContext) -> dict[str, Any]:
    _placeholder_pause(ctx)
    return {"placeholder": True}


def extract_stage(ctx: StageContext) -> dict[str, Any]:
    _placeholder_pause(ctx)
    return {"placeholder": True}


def embed_stage(ctx: StageContext) -> dict[str, Any]:
    _placeholder_pause(ctx)
    return {"placeholder": True}


STAGE_HANDLERS: dict[Stage, StageHandler] = {
    Stage.PARSE: parse_stage,
    Stage.CLASSIFY: classify_stage,
    Stage.EXTRACT: extract_stage,
    Stage.EMBED: embed_stage,
}


# --------------------------------------------------------------------------
# Claim / execute
# --------------------------------------------------------------------------


class Claim(enum.StrEnum):
    CLAIMED = "claimed"
    DONE = "done"
    BUSY = "busy"
    GONE = "gone"
    BLOCKED = "blocked"


class Outcome(enum.StrEnum):
    SUCCEEDED = "succeeded"
    SKIPPED = "skipped"
    BUSY = "busy"
    GONE = "gone"
    BLOCKED = "blocked"
    RETRYING = "retrying"
    FAILED = "failed"


@dataclass
class StageOutcome:
    outcome: Outcome
    stage: Stage
    next_stage: Stage | None = None
    retry_in: float | None = None
    error: BaseException | None = field(default=None, repr=False)

    def as_dict(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome.value,
            "stage": self.stage.value,
            "next_stage": self.next_stage.value if self.next_stage else None,
        }


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _lock_job(session: Session, document_id: uuid.UUID, stage: Stage) -> Job | None:
    return session.scalar(
        select(Job)
        .where(Job.document_id == document_id, Job.type == stage.job_type)
        .with_for_update()
    )


def claim_stage(
    session: Session,
    document_id: uuid.UUID,
    stage: Stage,
    *,
    task_id: str | None,
    settings: Settings,
) -> Claim:
    job = _lock_job(session, document_id, stage)
    document = session.get(Document, document_id)
    if job is None or document is None:
        return Claim.GONE
    if job.status is JobStatus.SUCCEEDED:
        return Claim.DONE
    if job.status in (JobStatus.FAILED, JobStatus.CANCELLED):
        # Only the retry endpoint revives a failed stage (it resets to pending).
        return Claim.BLOCKED
    if job.status is JobStatus.RUNNING:
        stale = job.started_at is not None and job.started_at < _now() - dt.timedelta(
            seconds=settings.pipeline_stale_after_seconds
        )
        # The same task id means this very message was redelivered: its first
        # delivery died with its worker (acks_late), so the stage is ours.
        redelivered = task_id is not None and job.celery_task_id == task_id
        if not (stale or redelivered):
            return Claim.BUSY

    job.status = JobStatus.RUNNING
    job.attempts += 1
    job.started_at = _now()
    job.finished_at = None
    job.progress = 0.0
    job.celery_task_id = task_id
    document.status = stage.document_status
    document.error = None
    return Claim.CLAIMED


def backoff_seconds(attempt: int, settings: Settings) -> float:
    return float(min(settings.pipeline_retry_backoff_seconds * (2**attempt), MAX_BACKOFF_SECONDS))


def _describe(exc: BaseException) -> str:
    text = str(exc) or type(exc).__name__
    return text[:MAX_ERROR_CHARS]


def execute_stage(
    document_id: uuid.UUID,
    stage: Stage,
    *,
    attempt: int = 0,
    task_id: str | None = None,
    settings: Settings | None = None,
) -> StageOutcome:
    """Run ``stage`` for a document. ``attempt`` counts prior retries (0-based)."""
    settings = settings or get_settings()
    bound = log.bind(document_id=str(document_id), stage=stage.value, attempt=attempt)

    with session_scope() as session:
        claim = claim_stage(session, document_id, stage, task_id=task_id, settings=settings)
    if claim is Claim.DONE:
        bound.info("stage.skipped", reason="already succeeded")
        return StageOutcome(Outcome.SKIPPED, stage, next_stage=next_stage(stage))
    if claim is not Claim.CLAIMED:
        bound.info("stage.not_claimed", reason=claim.value)
        return StageOutcome(Outcome(claim.value), stage)

    bound.info("stage.started")
    started = time.perf_counter()
    try:
        with session_scope() as session:
            document = session.get(Document, document_id)
            if document is None:
                return StageOutcome(Outcome.GONE, stage)
            result = STAGE_HANDLERS[stage](StageContext(session, document, settings))
            job = _lock_job(session, document_id, stage)
            if job is None:
                return StageOutcome(Outcome.GONE, stage)
            job.status = JobStatus.SUCCEEDED
            job.progress = 1.0
            job.finished_at = _now()
            job.error = None
            job.result = result
            following = next_stage(stage)
            if following is None:
                document.status = DocumentStatus.INDEXED
                document.error = None
    except Exception as exc:
        return _record_failure(document_id, stage, exc, attempt, settings, bound)

    bound.info("stage.succeeded", duration_ms=round((time.perf_counter() - started) * 1000, 1))
    return StageOutcome(Outcome.SUCCEEDED, stage, next_stage=following)


def _record_failure(
    document_id: uuid.UUID,
    stage: Stage,
    exc: Exception,
    attempt: int,
    settings: Settings,
    bound: Any,
) -> StageOutcome:
    permanent = isinstance(exc, PermanentStageError)
    will_retry = not permanent and attempt < settings.pipeline_max_retries
    message = _describe(exc)

    with session_scope() as session:
        job = _lock_job(session, document_id, stage)
        document = session.get(Document, document_id)
        if job is None or document is None:
            return StageOutcome(Outcome.GONE, stage)
        job.error = message
        job.finished_at = _now()
        if will_retry:
            # Back to pending so the retried message can claim it.
            job.status = JobStatus.PENDING
        else:
            job.status = JobStatus.FAILED
            document.status = DocumentStatus.FAILED
            document.error = (
                message
                if permanent
                else f"{stage.value} failed after {job.attempts} attempts: {message}"
            )

    if will_retry:
        delay = backoff_seconds(attempt, settings)
        bound.warning("stage.retrying", error=message, retry_in=delay)
        return StageOutcome(Outcome.RETRYING, stage, retry_in=delay, error=exc)

    # A traceback only helps for the unexpected; a permanent error is a verdict.
    bound.error(
        "stage.failed", error=message, permanent=permanent, exc_info=None if permanent else exc
    )
    return StageOutcome(Outcome.FAILED, stage, error=exc)
