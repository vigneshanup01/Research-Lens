"""Workspace CRUD and membership."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, status
from researchlens_core import get_logger
from researchlens_core.db.models import WorkspaceRole
from researchlens_core.repositories import (
    DocumentRepository,
    NotFoundError,
    UserRepository,
)
from researchlens_core.repositories.workspaces import MemberRow
from researchlens_core.storage import delete_prefix, document_prefix

from researchlens_api.deps import DbSession, Scope, Workspaces
from researchlens_api.schemas import (
    MemberCreate,
    MemberOut,
    WorkspaceCreate,
    WorkspaceOut,
    WorkspaceUpdate,
)

router = APIRouter(prefix="/workspaces", tags=["workspaces"])
log = get_logger(__name__)


def _member_out(row: MemberRow) -> MemberOut:
    return MemberOut(
        user_id=row.user.id,
        email=row.user.email,
        display_name=row.user.display_name,
        role=row.member.role,
        joined_at=row.member.created_at,
    )


@router.get("", response_model=list[WorkspaceOut])
def list_workspaces(workspaces: Workspaces) -> list[WorkspaceOut]:
    counts = workspaces.document_counts()
    return [
        WorkspaceOut.build(workspace, role, counts.get(workspace.id, 0))
        for workspace, role in workspaces.list_for_user()
    ]


@router.post("", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
def create_workspace(body: WorkspaceCreate, workspaces: Workspaces, db: DbSession) -> WorkspaceOut:
    workspace, scope = workspaces.create(name=body.name, description=body.description)
    db.commit()
    log.info("workspace.created", workspace_id=str(workspace.id))
    return WorkspaceOut.build(workspace, scope.role, 0)


@router.get("/{workspace_id}", response_model=WorkspaceOut)
def get_workspace(scope: Scope, workspaces: Workspaces) -> WorkspaceOut:
    workspace = workspaces.get(scope)
    return WorkspaceOut.build(
        workspace, scope.role, workspaces.document_counts().get(workspace.id, 0)
    )


@router.patch("/{workspace_id}", response_model=WorkspaceOut)
def update_workspace(
    body: WorkspaceUpdate, scope: Scope, workspaces: Workspaces, db: DbSession
) -> WorkspaceOut:
    workspace = workspaces.update(scope, name=body.name, description=body.description)
    db.commit()
    return WorkspaceOut.build(
        workspace, scope.role, workspaces.document_counts().get(workspace.id, 0)
    )


@router.delete("/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workspace(scope: Scope, workspaces: Workspaces, db: DbSession) -> None:
    document_ids = [doc.id for doc in DocumentRepository(db, scope).list_documents()]
    workspaces.delete(scope)
    db.commit()
    log.info("workspace.deleted", workspace_id=str(scope.workspace_id))
    # Rows are gone (cascade); stored files are cleaned up best-effort.
    for document_id in document_ids:
        try:
            delete_prefix(document_prefix(document_id))
        except Exception:
            log.warning("storage.cleanup_failed", document_id=str(document_id), exc_info=True)


@router.get("/{workspace_id}/members", response_model=list[MemberOut])
def list_members(scope: Scope, workspaces: Workspaces) -> list[MemberOut]:
    return [_member_out(row) for row in workspaces.list_members(scope)]


@router.post(
    "/{workspace_id}/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED
)
def add_member(
    body: MemberCreate, scope: Scope, workspaces: Workspaces, db: DbSession
) -> MemberOut:
    # Check the role before looking the email up, so non-owners cannot use
    # this endpoint to probe which emails have accounts.
    scope.require(WorkspaceRole.OWNER)
    user = UserRepository(db).get_by_email(body.email)
    if user is None:
        raise NotFoundError("No account uses that email.")
    row = workspaces.add_member(scope, user, body.role)
    db.commit()
    return _member_out(row)


@router.delete("/{workspace_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(user_id: uuid.UUID, scope: Scope, workspaces: Workspaces, db: DbSession) -> None:
    workspaces.remove_member(scope, user_id)
    db.commit()
