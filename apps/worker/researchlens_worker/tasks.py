"""Pipeline tasks.

Phase 0 ships the two that prove the wiring: a ping, and a smoke task that
touches every dependency a real stage will need (database, object storage and
a component resolved from config). The ingest/parse/classify/extract/embed
stages land on this skeleton.
"""

from __future__ import annotations

from typing import Any

from researchlens_core import get_logger, get_settings
from researchlens_core.components import build_embedder, build_text_classifier
from researchlens_core.db.session import ping_database
from researchlens_core.storage import ping_storage

from researchlens_worker.celery_app import celery_app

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
