"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from researchlens_core import __version__, configure_logging, get_logger, get_settings

from researchlens_api.errors import install_error_handlers
from researchlens_api.limits import BodySizeLimitMiddleware
from researchlens_api.middleware import RequestContextMiddleware
from researchlens_api.routers import auth, documents, health, workspaces

# Multipart framing around the file itself.
_MULTIPART_OVERHEAD = 1024 * 1024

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

    # Starlette runs the last-added middleware first: CORS answers preflights,
    # then every request gets an id, then oversized bodies are refused.
    app.add_middleware(
        BodySizeLimitMiddleware, max_bytes=settings.upload_max_bytes + _MULTIPART_OVERHEAD
    )
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        # Credentials carry the refresh cookie on /auth/refresh.
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(workspaces.router)
    app.include_router(documents.router)
    return app


app = create_app()
