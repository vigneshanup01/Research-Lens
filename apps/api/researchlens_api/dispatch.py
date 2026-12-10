"""Hands pipeline stages to the worker.

The API never imports worker code: it sends tasks by name over the broker,
with the same routing table the worker consumes. Behind a Protocol so tests
can record dispatches or run stages in-process.
"""

from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Protocol

from celery import Celery
from researchlens_core import get_settings
from researchlens_core.logging import get_request_id
from researchlens_core.pipeline import TASK_ROUTES, Stage


class PipelineDispatcher(Protocol):
    def dispatch(self, document_id: uuid.UUID, stage: Stage) -> None: ...


@lru_cache
def get_celery_client() -> Celery:
    settings = get_settings()
    client = Celery("researchlens-api", broker=settings.redis_url, backend=settings.redis_url)
    client.conf.update(
        task_serializer="json",
        accept_content=["json"],
        task_routes=TASK_ROUTES,
        # Fail an upload's dispatch quickly rather than hang on a dead broker.
        broker_connection_timeout=3,
        broker_connection_max_retries=1,
        broker_transport_options={"max_retries": 1},
    )
    return client


class CeleryDispatcher:
    def __init__(self, client: Celery) -> None:
        self.client = client

    def dispatch(self, document_id: uuid.UUID, stage: Stage) -> None:
        self.client.send_task(
            stage.task_name,
            args=[str(document_id)],
            # Carried into the worker's log context, so one upload can be
            # followed from the HTTP request through every stage.
            headers={"request_id": get_request_id()},
        )


def get_dispatcher() -> PipelineDispatcher:
    return CeleryDispatcher(get_celery_client())
