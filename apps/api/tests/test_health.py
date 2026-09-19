"""/health must answer without touching a database, a broker or object storage."""

import pytest
from fastapi.testclient import TestClient
from researchlens_api.main import create_app


@pytest.fixture
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


def test_health_is_ok(client):
    response = client.get("/health")
    assert response.status_code == 200

    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "researchlens"
    assert body["version"]


def test_health_echoes_the_inbound_request_id(client):
    response = client.get("/health", headers={"X-Request-ID": "trace-me"})
    assert response.headers["X-Request-ID"] == "trace-me"


def test_health_generates_a_request_id_when_absent(client):
    response = client.get("/health")
    assert response.headers["X-Request-ID"]


def test_readiness_reports_each_dependency(client):
    response = client.get("/health/ready")
    # 503 when a dependency is down — expected outside docker compose.
    assert response.status_code in (200, 503)

    body = response.json()
    assert set(body["checks"]) == {"database", "redis", "storage"}
    assert body["status"] == ("ready" if all(body["checks"].values()) else "degraded")
    assert body["components"]["embedder"]
    assert "embedder" in body["registered"]


def test_openapi_documents_the_api(client):
    schema = client.get("/openapi.json").json()
    assert schema["info"]["title"] == "ResearchLens API"
    assert "/health" in schema["paths"]
