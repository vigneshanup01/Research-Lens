"""Database layer: declarative base, schema, sessions."""

from researchlens_core.db.base import Base, EvidenceMixin, TimestampMixin, UUIDPrimaryKeyMixin
from researchlens_core.db.session import (
    get_db,
    get_engine,
    get_sessionmaker,
    ping_database,
    session_scope,
)

__all__ = [
    "Base",
    "EvidenceMixin",
    "TimestampMixin",
    "UUIDPrimaryKeyMixin",
    "get_db",
    "get_engine",
    "get_sessionmaker",
    "ping_database",
    "session_scope",
]
