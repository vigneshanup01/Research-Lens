"""The stage pipeline: happy path, idempotency, retries and failure paths.

Celery runs eagerly (in-process, retries included) against the real test
database, so these exercise the same claim/commit logic a live worker runs.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from researchlens_core import get_settings, storage
from researchlens_core.db.models import Document, DocumentStatus, Job, JobStatus
from researchlens_core.db.session import session_scope
from researchlens_core.pipeline import STAGES, Stage
from researchlens_core.repositories import (
    DocumentRepository,
    UserRepository,
    WorkspaceRepository,
)
from researchlens_worker import pipeline
from researchlens_worker.celery_app import celery_app
from researchlens_worker.pipeline import Outcome, PermanentStageError, execute_stage
from researchlens_worker.tasks import STAGE_TASKS, dispatch_stage
from sqlalchemy import select


@pytest.fixture(autouse=True)
def eager_celery():
    # Not propagating: eager apply() must see the Retry signal to re-run the
    # task. The tests assert on database state, which is what matters.
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = False
    yield
    celery_app.conf.task_always_eager = False
    celery_app.conf.task_eager_propagates = False


@pytest.fixture
def document_id(db_session, fake_storage, make_pdf) -> uuid.UUID:
    """An uploaded document: stored PDF, row, and four pending stage jobs."""
    user = UserRepository(db_session).create(
        email="worker@example.com", password_hash="x", display_name=None
    )
    _, scope = WorkspaceRepository(db_session, user.id).create(name="W", description=None)
    doc_id = uuid.uuid4()
    key = storage.document_key(doc_id, "paper.pdf")
    fake_storage.objects[key] = make_pdf(pages=4, title="Deep Things")
    DocumentRepository(db_session, scope).add(
        document_id=doc_id,
        filename="paper.pdf",
        content_hash="f" * 64,
        storage_key=key,
        mime_type="application/pdf",
        size_bytes=123,
        num_pages=None,
        title=None,
    )
    db_session.commit()
    return doc_id


def _state(document_id: uuid.UUID) -> tuple[Document, dict[Stage, Job]]:
    with session_scope() as session:
        document = session.get(Document, document_id)
        jobs = session.scalars(select(Job).where(Job.document_id == document_id)).all()
        assert document is not None
        session.expunge_all()
    return document, {Stage(job.type.value): job for job in jobs}


def _failing(times: int, exc: Exception | None = None):
    """A stage handler that raises ``times`` times, then succeeds."""
    calls = {"n": 0}

    def handler(_ctx):
        calls["n"] += 1
        if calls["n"] <= times:
            raise exc or RuntimeError(f"transient failure {calls['n']}")
        return {"ok": True}

    handler.calls = calls
    return handler


def test_stage_tasks_are_registered_and_routed():
    for stage in STAGES:
        assert stage.task_name in celery_app.tasks
        assert STAGE_TASKS[stage].name == stage.task_name
    assert celery_app.amqp.router.route({}, "researchlens.parse.document")["queue"].name == "parse"
    assert celery_app.amqp.router.route({}, "researchlens.ml.embed")["queue"].name == "ml"


def test_a_document_runs_through_every_stage_to_indexed(document_id):
    dispatch_stage(document_id, Stage.PARSE)

    document, jobs = _state(document_id)
    assert document.status is DocumentStatus.INDEXED
    assert document.error is None
    # The parse stage really opened the stored PDF.
    assert document.num_pages == 4
    assert document.title == "Deep Things"
    assert document.parsed_at is not None
    for stage in STAGES:
        job = jobs[stage]
        assert job.status is JobStatus.SUCCEEDED, stage
        assert job.attempts == 1
        assert job.started_at is not None and job.finished_at is not None


def test_a_duplicate_message_does_no_work(document_id, monkeypatch):
    dispatch_stage(document_id, Stage.PARSE)
    _, before = _state(document_id)

    spy = _failing(0)
    monkeypatch.setitem(pipeline.STAGE_HANDLERS, Stage.PARSE, spy)
    # Redelivered parse message: skipped, and its chain of skips is harmless.
    dispatch_stage(document_id, Stage.PARSE)

    document, after = _state(document_id)
    assert spy.calls["n"] == 0
    assert document.status is DocumentStatus.INDEXED
    assert {s: j.attempts for s, j in after.items()} == {s: j.attempts for s, j in before.items()}


def test_a_transient_failure_is_retried_then_succeeds(document_id, monkeypatch):
    flaky = _failing(2)
    monkeypatch.setitem(pipeline.STAGE_HANDLERS, Stage.CLASSIFY, flaky)

    dispatch_stage(document_id, Stage.PARSE)

    document, jobs = _state(document_id)
    assert document.status is DocumentStatus.INDEXED
    assert flaky.calls["n"] == 3
    assert jobs[Stage.CLASSIFY].attempts == 3
    assert jobs[Stage.CLASSIFY].status is JobStatus.SUCCEEDED
    assert jobs[Stage.CLASSIFY].error is None


def test_exhausted_retries_fail_the_stage_and_the_document(document_id, monkeypatch):
    broken = _failing(99, RuntimeError("extractor exploded"))
    monkeypatch.setitem(pipeline.STAGE_HANDLERS, Stage.EXTRACT, broken)

    dispatch_stage(document_id, Stage.PARSE)

    document, jobs = _state(document_id)
    max_retries = get_settings().pipeline_max_retries
    assert broken.calls["n"] == max_retries + 1
    assert document.status is DocumentStatus.FAILED
    assert "extract failed after 3 attempts: extractor exploded" in (document.error or "")
    assert jobs[Stage.PARSE].status is JobStatus.SUCCEEDED
    assert jobs[Stage.CLASSIFY].status is JobStatus.SUCCEEDED
    assert jobs[Stage.EXTRACT].status is JobStatus.FAILED
    assert jobs[Stage.EXTRACT].attempts == max_retries + 1
    assert jobs[Stage.EXTRACT].error == "extractor exploded"
    # Nothing ran past the failure.
    assert jobs[Stage.EMBED].status is JobStatus.PENDING
    assert jobs[Stage.EMBED].attempts == 0


def test_a_permanent_error_fails_without_retrying(document_id, monkeypatch):
    fatal = _failing(99, PermanentStageError("The PDF could not be read."))
    monkeypatch.setitem(pipeline.STAGE_HANDLERS, Stage.PARSE, fatal)

    dispatch_stage(document_id, Stage.PARSE)

    document, jobs = _state(document_id)
    assert fatal.calls["n"] == 1
    assert document.status is DocumentStatus.FAILED
    assert document.error == "The PDF could not be read."
    assert jobs[Stage.PARSE].attempts == 1


def test_an_unreadable_stored_pdf_is_a_permanent_failure(document_id, fake_storage):
    for key in fake_storage.objects:
        fake_storage.objects[key] = b"%PDF-1.7 this is not really a pdf"

    dispatch_stage(document_id, Stage.PARSE)

    document, jobs = _state(document_id)
    assert document.status is DocumentStatus.FAILED
    assert jobs[Stage.PARSE].attempts == 1
    assert "could not be read" in (document.error or "")


def _set_job(document_id, stage, **fields):
    with session_scope() as session:
        job = session.scalar(
            select(Job).where(Job.document_id == document_id, Job.type == stage.job_type)
        )
        for name, value in fields.items():
            setattr(job, name, value)


def test_a_stage_held_by_another_task_is_left_alone(document_id, monkeypatch):
    _set_job(
        document_id,
        Stage.PARSE,
        status=JobStatus.RUNNING,
        started_at=dt.datetime.now(dt.UTC),
        celery_task_id="someone-else",
        attempts=1,
    )
    spy = _failing(0)
    monkeypatch.setitem(pipeline.STAGE_HANDLERS, Stage.PARSE, spy)

    outcome = execute_stage(document_id, Stage.PARSE, task_id="me")

    assert outcome.outcome is Outcome.BUSY
    assert outcome.next_stage is None
    assert spy.calls["n"] == 0
    _, jobs = _state(document_id)
    assert jobs[Stage.PARSE].attempts == 1


def test_a_redelivered_message_reclaims_its_own_stage(document_id):
    # The first delivery's worker died mid-stage, leaving the job "running".
    _set_job(
        document_id,
        Stage.PARSE,
        status=JobStatus.RUNNING,
        started_at=dt.datetime.now(dt.UTC),
        celery_task_id="task-1",
        attempts=1,
    )
    outcome = execute_stage(document_id, Stage.PARSE, task_id="task-1")

    assert outcome.outcome is Outcome.SUCCEEDED
    assert outcome.next_stage is Stage.CLASSIFY
    _, jobs = _state(document_id)
    assert jobs[Stage.PARSE].attempts == 2


def test_a_stale_running_stage_can_be_reclaimed(document_id):
    stale = dt.datetime.now(dt.UTC) - dt.timedelta(
        seconds=get_settings().pipeline_stale_after_seconds + 60
    )
    _set_job(
        document_id,
        Stage.PARSE,
        status=JobStatus.RUNNING,
        started_at=stale,
        celery_task_id="dead-task",
    )
    assert execute_stage(document_id, Stage.PARSE, task_id="new").outcome is Outcome.SUCCEEDED


def test_a_failed_stage_ignores_stray_messages(document_id):
    _set_job(document_id, Stage.PARSE, status=JobStatus.FAILED)
    outcome = execute_stage(document_id, Stage.PARSE, task_id="late")
    assert outcome.outcome is Outcome.BLOCKED


def test_a_deleted_document_stops_the_pipeline(document_id):
    with session_scope() as session:
        session.delete(session.get(Document, document_id))
    outcome = execute_stage(document_id, Stage.PARSE, task_id="t")
    assert outcome.outcome is Outcome.GONE


def test_backoff_grows_and_is_capped():
    settings = get_settings().model_copy(update={"pipeline_retry_backoff_seconds": 2.0})
    assert [pipeline.backoff_seconds(n, settings) for n in range(4)] == [2.0, 4.0, 8.0, 16.0]
    assert pipeline.backoff_seconds(20, settings) == pipeline.MAX_BACKOFF_SECONDS
