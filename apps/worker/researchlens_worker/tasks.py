"""Pipeline tasks.

Two wiring tasks (a ping, and a smoke task that touches every dependency a
stage needs) and one task per pipeline stage. A stage task is a thin Celery
shell around :func:`researchlens_worker.pipeline.execute_stage`: it turns a
"retry" outcome into a Celery retry with backoff, and on success queues the
next stage.
"""

from __future__ import annotations

import uuid
from typing import Any

from celery import Task
from researchlens_core import get_logger, get_settings
from researchlens_core.components import build_embedder, build_text_classifier
from researchlens_core.db.session import ping_database
from researchlens_core.logging import get_request_id
from researchlens_core.pipeline import STAGES, Stage
from researchlens_core.storage import ping_storage

from researchlens_worker.celery_app import celery_app
from researchlens_worker.pipeline import Outcome, execute_stage

log = get_logger(__name__)


@celery_app.task(name="researchlens.ping")
def ping() -> str:
    return "pong"


@celery_app.task(name="researchlens.smoke")
def smoke() -> dict[str, Any]:
    """Exercise the worker's dependencies and report what answered."""
    settings = get_settings()
    embedder = build_embedder(settings)
    classifier = build_text_classifier(settings)

    sample = "We evaluate on ImageNet and report 84.2% accuracy."
    vector = embedder.embed_texts([sample])[0]
    label = classifier.classify([sample])[0]

    result = {
        "database": ping_database(),
        "storage": ping_storage(),
        "embedder": embedder.name,
        "embedding_dim": len(vector),
        "text_classifier": classifier.name,
        "label": label.label,
    }
    log.info("worker.smoke", **result)
    return result


# --------------------------------------------------------------------------
# Pipeline stages
# --------------------------------------------------------------------------


def dispatch_stage(document_id: uuid.UUID | str, stage: Stage) -> None:
    STAGE_TASKS[stage].apply_async(
        args=[str(document_id)], headers={"request_id": get_request_id()}
    )


def _run_stage(task: Task, document_id: str, stage: Stage) -> dict[str, Any]:
    outcome = execute_stage(
        uuid.UUID(document_id),
        stage,
        attempt=task.request.retries,
        task_id=task.request.id,
    )
    if outcome.outcome is Outcome.RETRYING:
        # Same task id, retries + 1; execute_stage decides when to stop.
        raise task.retry(countdown=outcome.retry_in, exc=outcome.error)
    if outcome.next_stage is not None:
        dispatch_stage(document_id, outcome.next_stage)
    return outcome.as_dict()


def _stage_task(stage: Stage) -> Task:
    # max_retries=None: the retry budget is RL_PIPELINE_MAX_RETRIES, enforced
    # in execute_stage so the failure is recorded on the job, not just in Celery.
    # acks_late + reject_on_worker_lost: a worker that dies mid-stage leaves
    # the message on the queue; the redelivery reclaims the stage by task id.
    @celery_app.task(
        name=stage.task_name,
        bind=True,
        max_retries=None,
        acks_late=True,
        reject_on_worker_lost=True,
    )
    def run(self: Task, document_id: str) -> dict[str, Any]:
        return _run_stage(self, document_id, stage)

    return run


STAGE_TASKS: dict[Stage, Task] = {stage: _stage_task(stage) for stage in STAGES}
