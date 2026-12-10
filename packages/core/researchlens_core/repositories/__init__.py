"""Data access, scoped by tenant.

Workspace isolation is enforced here, not in route handlers: every query over
workspace-owned rows goes through a repository that takes a
:class:`WorkspaceScope`, and the only way to get a scope is
:meth:`WorkspaceRepository.resolve_scope`, which checks membership. A handler
that forgets to check access therefore has nothing to query with.
"""

from researchlens_core.repositories.documents import DocumentRepository
from researchlens_core.repositories.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    RepositoryError,
)
from researchlens_core.repositories.tokens import RefreshTokenRepository
from researchlens_core.repositories.users import UserRepository
from researchlens_core.repositories.workspaces import WorkspaceRepository, WorkspaceScope

__all__ = [
    "ConflictError",
    "DocumentRepository",
    "NotFoundError",
    "PermissionDeniedError",
    "RefreshTokenRepository",
    "RepositoryError",
    "UserRepository",
    "WorkspaceRepository",
    "WorkspaceScope",
]
