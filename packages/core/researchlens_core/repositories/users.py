"""Users. Not tenant-scoped: a user exists above any workspace."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from researchlens_core.db.models import User
from researchlens_core.repositories.errors import ConflictError


def normalize_email(email: str) -> str:
    return email.strip().lower()


class UserRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, user_id: uuid.UUID) -> User | None:
        return self.session.get(User, user_id)

    def get_by_email(self, email: str) -> User | None:
        # Emails are stored normalized, so this hits the unique index.
        return self.session.scalar(select(User).where(User.email == normalize_email(email)))

    def create(self, *, email: str, password_hash: str, display_name: str | None) -> User:
        user = User(
            email=normalize_email(email),
            password_hash=password_hash,
            display_name=display_name,
            is_active=True,
        )
        try:
            # Add and flush inside a savepoint: a duplicate email fails here, not
            # at commit, and leaves the outer transaction usable. (The add must
            # be inside: begin_nested() flushes anything already pending.)
            with self.session.begin_nested():
                self.session.add(user)
                self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("An account with this email already exists.") from exc
        return user
