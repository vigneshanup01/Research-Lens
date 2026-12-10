"""Workspaces, memberships, and the scope that gates everything inside them."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from researchlens_core.db.models import (
    Document,
    User,
    Workspace,
    WorkspaceMember,
    WorkspaceRole,
)
from researchlens_core.repositories.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
)

_ROLE_RANK = {WorkspaceRole.VIEWER: 0, WorkspaceRole.EDITOR: 1, WorkspaceRole.OWNER: 2}

# Only resolve_scope holds this; WorkspaceScope refuses to be built without it.
_SCOPE_ISSUER = object()

WORKSPACE_NOT_FOUND = "Workspace not found."


@dataclass(frozen=True)
class WorkspaceScope:
    """Proof that ``user_id`` is a member of ``workspace_id`` with ``role``.

    Workspace-owned repositories take one of these instead of a bare
    workspace id. It can only be issued by
    :meth:`WorkspaceRepository.resolve_scope` (or ``create``), after the
    membership check, so holding one means the check happened.
    """

    workspace_id: uuid.UUID
    user_id: uuid.UUID
    role: WorkspaceRole
    _issuer: object = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._issuer is not _SCOPE_ISSUER:
            raise TypeError("WorkspaceScope is issued by WorkspaceRepository.resolve_scope")

    def allows(self, role: WorkspaceRole) -> bool:
        return _ROLE_RANK[self.role] >= _ROLE_RANK[role]

    def require(self, role: WorkspaceRole) -> None:
        if not self.allows(role):
            raise PermissionDeniedError(f"This action needs the {role.value} role.")

    @property
    def can_edit(self) -> bool:
        return self.allows(WorkspaceRole.EDITOR)


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:180] or "workspace"


@dataclass(frozen=True)
class MemberRow:
    member: WorkspaceMember
    user: User


class WorkspaceRepository:
    """Workspace access for one acting user."""

    def __init__(self, session: Session, user_id: uuid.UUID) -> None:
        self.session = session
        self.user_id = user_id

    # -- scope ---------------------------------------------------------------

    def resolve_scope(
        self, workspace_id: uuid.UUID, *, require: WorkspaceRole | None = None
    ) -> WorkspaceScope:
        """The acting user's scope in a workspace.

        Raises :class:`NotFoundError` if the workspace does not exist *or* the
        user is not a member — callers cannot tell the two apart.
        """
        role = self.session.scalar(
            select(WorkspaceMember.role).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == self.user_id,
            )
        )
        if role is None:
            raise NotFoundError(WORKSPACE_NOT_FOUND)
        scope = self._issue(workspace_id, role)
        if require is not None:
            scope.require(require)
        return scope

    def _issue(self, workspace_id: uuid.UUID, role: WorkspaceRole) -> WorkspaceScope:
        return WorkspaceScope(
            workspace_id=workspace_id, user_id=self.user_id, role=role, _issuer=_SCOPE_ISSUER
        )

    # -- workspaces ----------------------------------------------------------

    def list_for_user(self) -> list[tuple[Workspace, WorkspaceRole]]:
        rows = self.session.execute(
            select(Workspace, WorkspaceMember.role)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .where(WorkspaceMember.user_id == self.user_id)
            .order_by(Workspace.created_at.desc(), Workspace.id)
        ).all()
        return [(workspace, role) for workspace, role in rows]

    def document_counts(self) -> dict[uuid.UUID, int]:
        """Documents per workspace, over the acting user's memberships only."""
        rows = self.session.execute(
            select(Document.workspace_id, func.count(Document.id))
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Document.workspace_id)
            .where(WorkspaceMember.user_id == self.user_id)
            .group_by(Document.workspace_id)
        ).all()
        return {workspace_id: int(count) for workspace_id, count in rows}

    def get(self, scope: WorkspaceScope) -> Workspace:
        workspace = self.session.get(Workspace, scope.workspace_id)
        if workspace is None:  # Deleted since the scope was resolved.
            raise NotFoundError(WORKSPACE_NOT_FOUND)
        return workspace

    def create(self, *, name: str, description: str | None) -> tuple[Workspace, WorkspaceScope]:
        workspace = Workspace(
            owner_id=self.user_id,
            name=name,
            slug=self._unique_slug(slugify(name)),
            description=description,
        )
        self.session.add(workspace)
        self.session.flush()
        self.session.add(
            WorkspaceMember(
                workspace_id=workspace.id, user_id=self.user_id, role=WorkspaceRole.OWNER
            )
        )
        self.session.flush()
        return workspace, self._issue(workspace.id, WorkspaceRole.OWNER)

    def update(
        self,
        scope: WorkspaceScope,
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> Workspace:
        scope.require(WorkspaceRole.EDITOR)
        workspace = self.get(scope)
        if name is not None and name != workspace.name:
            workspace.name = name
            workspace.slug = self._unique_slug(slugify(name), exclude=workspace.id)
        if description is not None:
            workspace.description = description or None
        self.session.flush()
        return workspace

    def delete(self, scope: WorkspaceScope) -> Workspace:
        """Delete the workspace; returns it so the caller can clean up storage."""
        scope.require(WorkspaceRole.OWNER)
        workspace = self.get(scope)
        self.session.delete(workspace)
        self.session.flush()
        return workspace

    def _unique_slug(self, base: str, *, exclude: uuid.UUID | None = None) -> str:
        query = select(Workspace.slug).where(
            Workspace.owner_id == self.user_id, Workspace.slug.like(f"{base}%")
        )
        if exclude is not None:
            query = query.where(Workspace.id != exclude)
        taken = set(self.session.scalars(query))
        if base not in taken:
            return base
        suffix = 2
        while f"{base}-{suffix}" in taken:
            suffix += 1
        return f"{base}-{suffix}"

    # -- members -------------------------------------------------------------

    def list_members(self, scope: WorkspaceScope) -> list[MemberRow]:
        rows = self.session.execute(
            select(WorkspaceMember, User)
            .join(User, User.id == WorkspaceMember.user_id)
            .where(WorkspaceMember.workspace_id == scope.workspace_id)
            .order_by(WorkspaceMember.created_at, User.email)
        ).all()
        return [MemberRow(member=member, user=user) for member, user in rows]

    def add_member(self, scope: WorkspaceScope, user: User, role: WorkspaceRole) -> MemberRow:
        scope.require(WorkspaceRole.OWNER)
        if role is WorkspaceRole.OWNER:
            raise PermissionDeniedError("A workspace has exactly one owner.")
        member = WorkspaceMember(workspace_id=scope.workspace_id, user_id=user.id, role=role)
        try:
            with self.session.begin_nested():
                self.session.add(member)
                self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("That user is already a member.") from exc
        return MemberRow(member=member, user=user)

    def remove_member(self, scope: WorkspaceScope, user_id: uuid.UUID) -> None:
        """Owners remove anyone but themselves; anyone else may only leave."""
        leaving = user_id == scope.user_id
        if not leaving:
            scope.require(WorkspaceRole.OWNER)
        member = self.session.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == scope.workspace_id,
                WorkspaceMember.user_id == user_id,
            )
        )
        if member is None:
            raise NotFoundError("Member not found.")
        if member.role is WorkspaceRole.OWNER:
            raise PermissionDeniedError("The owner cannot be removed; delete the workspace.")
        self.session.delete(member)
        self.session.flush()
