"""API test fixtures: an app on the test database, fake storage, and a
dispatcher that records (or runs) the stages the API queues."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi.testclient import TestClient
from researchlens_api.dispatch import get_dispatcher
from researchlens_api.main import create_app
from researchlens_core.config import get_settings
from researchlens_core.pipeline import Stage


@dataclass
class RecordingDispatcher:
    calls: list[tuple[uuid.UUID, Stage]] = field(default_factory=list)
    fail: bool = False

    def dispatch(self, document_id: uuid.UUID, stage: Stage) -> None:
        if self.fail:
            raise ConnectionError("broker unavailable")
        self.calls.append((document_id, stage))


@pytest.fixture
def dispatcher() -> RecordingDispatcher:
    return RecordingDispatcher()


@pytest.fixture
def make_client(
    db_env: None, fake_storage: Any, dispatcher: RecordingDispatcher
) -> Iterator[Callable[..., TestClient]]:
    """Build a client; pass settings overrides as env vars, e.g.
    ``make_client(RL_UPLOAD_MAX_PAGES="2")``."""
    clients: list[TestClient] = []
    monkeypatch = pytest.MonkeyPatch()

    def build(**env: str) -> TestClient:
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        get_settings.cache_clear()
        app = create_app()
        app.dependency_overrides[get_dispatcher] = lambda: dispatcher
        client = TestClient(app)
        clients.append(client)
        return client

    yield build
    for client in clients:
        client.close()
    monkeypatch.undo()
    get_settings.cache_clear()


@pytest.fixture
def api(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client()


@dataclass
class Account:
    email: str
    user_id: str
    token: str

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


@pytest.fixture
def signup(api: TestClient) -> Callable[..., Account]:
    def create(email: str, password: str = "correct horse battery") -> Account:
        response = api.post("/auth/signup", json={"email": email, "password": password})
        assert response.status_code == 201, response.text
        body = response.json()
        # Each test client holds one cookie jar; tests that juggle several
        # users authenticate with bearer headers, so drop the cookie here.
        api.cookies.clear()
        return Account(email=email, user_id=body["user"]["id"], token=body["access_token"])

    return create


@pytest.fixture
def workspace_of(api: TestClient) -> Callable[[Account], str]:
    def create(account: Account, name: str = "Papers") -> str:
        response = api.post("/workspaces", json={"name": name}, headers=account.headers)
        assert response.status_code == 201, response.text
        return str(response.json()["id"])

    return create


@pytest.fixture
def upload(api: TestClient, make_pdf: Callable[..., bytes]) -> Callable[..., Any]:
    def send(
        account: Account,
        workspace_id: str,
        content: bytes | None = None,
        *,
        filename: str = "paper.pdf",
        content_type: str = "application/pdf",
    ) -> Any:
        data = content if content is not None else make_pdf(seed=uuid.uuid4().hex)
        return api.post(
            f"/workspaces/{workspace_id}/documents",
            files={"file": (filename, data, content_type)},
            headers=account.headers,
        )

    return send
