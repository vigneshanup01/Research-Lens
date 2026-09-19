"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from researchlens_core import __version__, configure_logging, get_logger, get_settings

from researchlens_api.middleware import RequestContextMiddleware
from researchlens_api.routers import health

log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(
        level=settings.log_level, json_logs=settings.log_json, service="researchlens-api"
    )
    log.info(
        "api.startup",
        version=__version__,
        env=settings.app_env,
        components=settings.components.model_dump(),
    )
    yield
    log.info("api.shutdown")


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title="ResearchLens API",
        version=__version__,
        description="Multimodal research agent over a corpus of papers.",
        lifespan=lifespan,
    )

    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"]
        if settings.is_local
        else [],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    app.include_router(health.router)
    return app


app = create_app()
