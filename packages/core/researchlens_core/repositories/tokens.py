"""Refresh-token bookkeeping: issue, rotate, revoke, detect reuse."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from researchlens_core.db.models import RefreshToken

# Two tabs refreshing at once both present the same token; the loser of that
# race is not a thief. Within this window a just-rotated token is refused
# quietly instead of revoking every session.
ROTATION_GRACE = dt.timedelta(seconds=10)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


@dataclass(frozen=True)
class RotationResult:
    user_id: uuid.UUID
    new_token: RefreshToken


class RefreshTokenRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def issue(self, user_id: uuid.UUID, *, ttl_seconds: int) -> RefreshToken:
        token = RefreshToken(
            id=uuid.uuid4(),
            user_id=user_id,
            expires_at=_now() + dt.timedelta(seconds=ttl_seconds),
        )
        self.session.add(token)
        self.session.flush()
        return token

    def rotate(
        self, jti: uuid.UUID, user_id: uuid.UUID, *, ttl_seconds: int
    ) -> RotationResult | None:
        """Exchange a live token for a new one; ``None`` if it may not be used.

        A token that exists but was already rotated or revoked is evidence of
        theft (someone else used it first), so the user's whole set of live
        tokens is revoked and both parties have to sign in again.
        """
        token = self.session.scalar(
            select(RefreshToken)
            .where(RefreshToken.id == jti, RefreshToken.user_id == user_id)
            .with_for_update()
        )
        if token is None:
            return None
        if token.revoked_at is not None:
            just_rotated = (
                token.replaced_by is not None and token.revoked_at > _now() - ROTATION_GRACE
            )
            if not just_rotated:
                self.revoke_all(user_id)
            return None
        if token.expires_at <= _now():
            return None

        new_token = self.issue(user_id, ttl_seconds=ttl_seconds)
        token.revoked_at = _now()
        token.replaced_by = new_token.id
        self.session.flush()
        return RotationResult(user_id=user_id, new_token=new_token)

    def revoke(self, jti: uuid.UUID) -> None:
        self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.id == jti, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=_now())
        )

    def revoke_all(self, user_id: uuid.UUID) -> None:
        self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=_now())
        )
