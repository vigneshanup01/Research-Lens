"""Map domain errors to HTTP responses in one place."""

from __future__ import annotations

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from researchlens_core.repositories import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    RepositoryError,
)

_STATUS: dict[type[RepositoryError], int] = {
    NotFoundError: status.HTTP_404_NOT_FOUND,
    PermissionDeniedError: status.HTTP_403_FORBIDDEN,
    ConflictError: status.HTTP_409_CONFLICT,
}


async def _repository_error(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RepositoryError)
    code = next(
        (code for kind, code in _STATUS.items() if isinstance(exc, kind)),
        status.HTTP_400_BAD_REQUEST,
    )
    return JSONResponse(status_code=code, content={"detail": exc.message})


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RepositoryError, _repository_error)
