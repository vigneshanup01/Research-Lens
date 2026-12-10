"""Passwords and tokens.

- Passwords: Argon2id (argon2-cffi defaults), rehashed on login when the
  parameters change.
- Access tokens: short-lived JWTs sent as ``Authorization: Bearer``; held in
  memory by the web app, never in storage.
- Refresh tokens: JWTs whose ``jti`` is a ``refresh_tokens`` row, delivered in
  an httpOnly cookie scoped to ``/auth`` and rotated on every use.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from researchlens_core.config import Settings

TokenType = Literal["access", "refresh"]

_hasher = PasswordHasher()


class InvalidTokenError(Exception):
    pass


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return False


@lru_cache
def _dummy_hash() -> str:
    return _hasher.hash("researchlens-timing-equalizer")


def burn_verification_time(password: str) -> None:
    """Spend a real verify's worth of time when the email is unknown, so login
    latency does not reveal which emails have accounts."""
    verify_password(_dummy_hash(), password)


@dataclass(frozen=True)
class TokenClaims:
    subject: uuid.UUID
    token_type: TokenType
    jti: uuid.UUID | None


def _encode(claims: dict[str, Any], settings: Settings) -> str:
    return jwt.encode(
        claims, settings.jwt_secret.get_secret_value(), algorithm=settings.jwt_algorithm
    )


def create_access_token(user_id: uuid.UUID, settings: Settings) -> str:
    now = dt.datetime.now(dt.UTC)
    return _encode(
        {
            "sub": str(user_id),
            "type": "access",
            "iat": now,
            "exp": now + dt.timedelta(seconds=settings.access_token_ttl_seconds),
        },
        settings,
    )


def create_refresh_token(
    user_id: uuid.UUID, jti: uuid.UUID, expires_at: dt.datetime, settings: Settings
) -> str:
    return _encode(
        {
            "sub": str(user_id),
            "type": "refresh",
            "jti": str(jti),
            "iat": dt.datetime.now(dt.UTC),
            "exp": expires_at,
        },
        settings,
    )


def decode_token(token: str, expected: TokenType, settings: Settings) -> TokenClaims:
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp", "type"]},
        )
        if claims.get("type") != expected:
            raise InvalidTokenError("wrong token type")
        jti = claims.get("jti")
        return TokenClaims(
            subject=uuid.UUID(claims["sub"]),
            token_type=expected,
            jti=uuid.UUID(jti) if jti else None,
        )
    except (jwt.PyJWTError, ValueError, TypeError) as exc:
        raise InvalidTokenError(str(exc)) from exc
