"""Celery application.

Queues are split by cost now so the expensive stages (parsing, GPU inference)
can be scaled — or moved to different machines — without changing task code.
Each task runs inside a request context, so worker logs join up with the API
request that triggered them via ``request_id``.
"""

from __future__ import annotations

from typing import Any

from celery import Celery
from celery.signals import setup_logging, task_postrun, task_prerun
from researchlens_core import configure_logging, get_logger, get_settings
from researchlens_core.logging import set_request_id
from researchlens_core.pipeline import TASK_ROUTES

settings = get_settings()
log = get_logger(__name__)

celery_app = Celery(
    "researchlens",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["researchlens_worker.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    result_expires=60 * 60 * 24,
    task_default_queue="default",
    # Shared with the API's client, so both agree on where each stage runs.
    # The compose worker consumes all three queues (-Q default,parse,ml).
    task_routes=TASK_ROUTES,
)


@setup_logging.connect
def _configure_celery_logging(**_: Any) -> None:
    """Stop Celery installing its own handlers; use the structlog pipeline."""
    configure_logging(
        level=settings.log_level, json_logs=settings.log_json, service="researchlens-worker"
    )


def _inbound_request_id(task: Any) -> str | None:
    """The request id the API (or a previous stage) sent in the headers."""
    request = getattr(task, "request", None)
    if request is None:
        return None
    value = getattr(request, "request_id", None)
    if value is None:
        headers = getattr(request, "headers", None) or {}
        value = headers.get("request_id")
    return str(value) if value else None


@task_prerun.connect
def _bind_task_context(task_id: str | None = None, task: Any = None, **_: Any) -> None:
    # Prefer the originating HTTP request's id so one upload can be traced
    # end to end; fall back to the task id.
    request_id = _inbound_request_id(task) or task_id
    if request_id:
        set_request_id(request_id)
    log.info("task.started", task=getattr(task, "name", None), task_id=task_id)


@task_postrun.connect
def _log_task_finished(
    task_id: str | None = None, task: Any = None, state: str | None = None, **_: Any
) -> None:
    log.info("task.finished", task=getattr(task, "name", None), task_id=task_id, state=state)
