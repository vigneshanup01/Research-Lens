"""Domain errors the API maps onto HTTP statuses."""

from __future__ import annotations


class RepositoryError(Exception):
    """Base class; ``message`` is safe to show a client."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFoundError(RepositoryError):
    """Missing — or not visible to the caller. The two are deliberately the same
    error, so a response never confirms that another tenant's row exists."""


class PermissionDeniedError(RepositoryError):
    """Visible to the caller, but their role does not allow the action."""


class ConflictError(RepositoryError):
    """Would violate a uniqueness rule (duplicate email, member, ...)."""
