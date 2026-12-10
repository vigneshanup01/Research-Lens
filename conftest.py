"""Fixtures shared by every package's tests.

Database tests run against a real Postgres (the isolation guarantees are SQL
guarantees, so a fake would prove little). The database named by
``RL_TEST_DATABASE_URL`` is created if missing and migrated to head once per
session; every test then starts from empty tables.

Without a reachable Postgres those tests skip — unless
``RL_TEST_REQUIRE_DB=1`` (set in CI), where they fail instead, so a broken
database can never turn the suite green by skipping.

Object storage is replaced by an in-memory fake; the code under test still
goes through ``researchlens_core.storage``.
"""

from __future__ import annotations

import io
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent

# Read at import: the core tests' autouse fixture strips RL_* variables.
TEST_DATABASE_URL = os.environ.get(
    "RL_TEST_DATABASE_URL",
    "postgresql+psycopg://researchlens:researchlens@localhost:5432/researchlens_test",
)
REQUIRE_DB = os.environ.get("RL_TEST_REQUIRE_DB", "").lower() in ("1", "true", "yes")

# Fast, deterministic pipeline settings for every DB-backed test.
TEST_ENV = {
    "RL_APP_ENV": "test",
    "RL_LOG_JSON": "false",
    "RL_LOG_LEVEL": "WARNING",
    "RL_DATABASE_URL": TEST_DATABASE_URL,
    "RL_PIPELINE_STAGE_DELAY_SECONDS": "0",
    "RL_PIPELINE_RETRY_BACKOFF_SECONDS": "0",
    "RL_PIPELINE_MAX_RETRIES": "2",
}


def _clear_caches() -> None:
    from researchlens_core import storage
    from researchlens_core.config import get_settings
    from researchlens_core.db import session

    get_settings.cache_clear()
    if session.get_engine.cache_info().currsize:
        session.get_engine().dispose()
    session.get_engine.cache_clear()
    session.get_sessionmaker.cache_clear()
    # Absent while fake_storage has it monkeypatched.
    clear = getattr(storage.get_s3_client, "cache_clear", None)
    if clear is not None:
        clear()


def _ensure_database(url: str) -> None:
    target = make_url(url)
    admin = create_engine(
        target.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        connect_args={"connect_timeout": 3},
    )
    try:
        with admin.connect() as conn:
            exists = conn.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": target.database},
            )
            if not exists:
                conn.execute(text(f'CREATE DATABASE "{target.database}"'))
    finally:
        admin.dispose()


@pytest.fixture(scope="session")
def migrated_database() -> str:
    """Create and migrate the test database once; skip or fail if unreachable."""
    try:
        _ensure_database(TEST_DATABASE_URL)
    except Exception as exc:
        message = f"Postgres unavailable at {make_url(TEST_DATABASE_URL).render_as_string()}: {exc}"
        if REQUIRE_DB:
            pytest.fail(message)
        pytest.skip(message)

    from alembic import command
    from alembic.config import Config

    saved = os.environ.get("RL_DATABASE_URL")
    os.environ["RL_DATABASE_URL"] = TEST_DATABASE_URL
    _clear_caches()
    try:
        command.upgrade(Config(str(ROOT / "packages/core/alembic.ini")), "head")
    finally:
        if saved is None:
            os.environ.pop("RL_DATABASE_URL", None)
        else:
            os.environ["RL_DATABASE_URL"] = saved
        _clear_caches()
    return TEST_DATABASE_URL


@pytest.fixture
def db_env(migrated_database: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Point the app at the test database with empty tables."""
    for key, value in TEST_ENV.items():
        monkeypatch.setenv(key, value)
    _clear_caches()

    from researchlens_core.db.base import Base
    from researchlens_core.db.session import get_engine

    tables = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield
    _clear_caches()


@pytest.fixture
def db_session(db_env: None) -> Iterator[Any]:
    from researchlens_core.db.session import get_sessionmaker

    session = get_sessionmaker()()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


# --------------------------------------------------------------------------
# Object storage
# --------------------------------------------------------------------------


class FakeS3:
    """The slice of the boto3 S3 client that researchlens_core.storage uses."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.fail_uploads = False

    def upload_fileobj(self, fileobj: Any, bucket: str, key: str, ExtraArgs: Any = None) -> None:
        if self.fail_uploads:
            raise ConnectionError("storage is down")
        self.objects[key] = fileobj.read()

    def put_object(self, Bucket: str, Key: str, Body: bytes, ContentType: str = "") -> None:
        self.objects[Key] = Body

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        return {"Body": io.BytesIO(self.objects[Key])}

    def head_bucket(self, Bucket: str) -> None:
        return None

    def get_paginator(self, _name: str) -> Any:
        objects = self.objects

        class _Paginator:
            def paginate(self, Bucket: str, Prefix: str) -> list[dict[str, Any]]:
                keys = [key for key in objects if key.startswith(Prefix)]
                return [{"Contents": [{"Key": key} for key in keys]}] if keys else [{}]

        return _Paginator()

    def delete_objects(self, Bucket: str, Delete: dict[str, Any]) -> None:
        for item in Delete["Objects"]:
            self.objects.pop(item["Key"], None)


@pytest.fixture
def fake_storage(monkeypatch: pytest.MonkeyPatch) -> FakeS3:
    from researchlens_core import storage

    fake = FakeS3()
    monkeypatch.setattr(storage, "get_s3_client", lambda: fake)
    return fake


# --------------------------------------------------------------------------
# PDFs
# --------------------------------------------------------------------------


@pytest.fixture
def make_pdf() -> Callable[..., bytes]:
    """Build a real PDF: ``make_pdf(pages=3, title="X")``. ``seed`` varies the
    bytes so two calls can produce distinct checksums."""
    from pypdf import PdfWriter

    def build(pages: int = 1, title: str | None = "A Test Paper", seed: str = "") -> bytes:
        writer = PdfWriter()
        for _ in range(pages):
            writer.add_blank_page(width=612, height=792)
        metadata = {"/Producer": f"researchlens-tests {seed}"}
        if title:
            metadata["/Title"] = title
        writer.add_metadata(metadata)
        buffer = io.BytesIO()
        writer.write(buffer)
        return buffer.getvalue()

    return build
