"""Request dependencies: the session, the caller, and the caller's scope.

Routes that touch a workspace declare ``scope: Scope``; FastAPI resolves it
from the ``workspace_id`` path parameter through the membership check, so a
handler cannot reach workspace data without one.
"""

from __future__ import annotations

import uuid
from typing import Annotated

import structlog
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from researchlens_core import Settings, get_settings
from researchlens_core.db.models import User
from researchlens_core.db.session import get_db
from researchlens_core.repositories import (
    DocumentRepository,
    WorkspaceRepository,
    WorkspaceScope,
)
from sqlalchemy.orm import Session

from researchlens_api.dispatch import PipelineDispatcher, get_dispatcher
from researchlens_api.security import InvalidTokenError, decode_token

DbSession = Annotated[Session, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]

_bearer = HTTPBearer(auto_error=False)


def _unauthorized(detail: str = "Not authenticated.") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    db: DbSession,
    settings: AppSettings,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None:
        raise _unauthorized()
    try:
        claims = decode_token(credentials.credentials, "access", settings)
    except InvalidTokenError as exc:
        raise _unauthorized("Invalid or expired token.") from exc
    user = db.get(User, claims.subject)
    if user is None or not user.is_active:
        raise _unauthorized("Invalid or expired token.")
    structlog.contextvars.bind_contextvars(user_id=str(user.id))
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_workspace_repository(db: DbSession, user: CurrentUser) -> WorkspaceRepository:
    return WorkspaceRepository(db, user.id)


Workspaces = Annotated[WorkspaceRepository, Depends(get_workspace_repository)]


def get_scope(workspace_id: uuid.UUID, workspaces: Workspaces) -> WorkspaceScope:
    scope = workspaces.resolve_scope(workspace_id)
    structlog.contextvars.bind_contextvars(workspace_id=str(workspace_id))
    return scope


Scope = Annotated[WorkspaceScope, Depends(get_scope)]


def get_document_repository(db: DbSession, scope: Scope) -> DocumentRepository:
    return DocumentRepository(db, scope)


Documents = Annotated[DocumentRepository, Depends(get_document_repository)]
Dispatcher = Annotated[PipelineDispatcher, Depends(get_dispatcher)]
