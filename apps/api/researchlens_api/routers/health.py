"""Health and readiness.

``/health`` answers "is this process up?" — no dependencies, so compose and
orchestrators can use it as a liveness probe. ``/health/ready`` answers "can it
actually serve?" and reports each dependency plus the applied migration and
the component wiring, which is the fastest way to see a misconfigured deploy.
"""

from __future__ import annotations

from typing import Literal

import redis
from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from researchlens_core import __version__, get_settings
from researchlens_core.components import registry_snapshot
from researchlens_core.db.session import get_engine, ping_database
from researchlens_core.storage import ping_storage
from sqlalchemy import text

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str
    version: str
    env: str


class ReadinessResponse(BaseModel):
    status: Literal["ready", "degraded"]
    version: str
    checks: dict[str, bool]
    db_revision: str | None = None
    components: dict[str, str]
    registered: dict[str, list[str]]


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(service=settings.service_name, version=__version__, env=settings.app_env)


def _ping_redis() -> bool:
    try:
        client = redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=2)
        return bool(client.ping())
    except Exception:
        return False


def _db_revision() -> str | None:
    try:
        with get_engine().connect() as conn:
            row = conn.execute(text("SELECT version_num FROM alembic_version")).first()
        return str(row[0]) if row else None
    except Exception:
        return None


@router.get("/health/ready", response_model=ReadinessResponse)
def readiness(response: Response) -> ReadinessResponse:
    settings = get_settings()
    checks = {
        "database": ping_database(),
        "redis": _ping_redis(),
        "storage": ping_storage(),
    }
    ready = all(checks.values())
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return ReadinessResponse(
        status="ready" if ready else "degraded",
        version=__version__,
        checks=checks,
        db_revision=_db_revision(),
        components=settings.components.model_dump(),
        registered=registry_snapshot(),
    )
