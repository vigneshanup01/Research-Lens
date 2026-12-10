"""Uploads: validation, storage, dedupe, dispatch, retry, delete — and the
whole path from upload to an indexed document."""

from __future__ import annotations

import hashlib

import pytest
from researchlens_core.pipeline import Stage


@pytest.fixture
def ada(signup):
    return signup("ada@example.com")


@pytest.fixture
def workspace_id(ada, workspace_of):
    return workspace_of(ada)


def test_upload_stores_the_file_and_queues_parsing(
    api, ada, workspace_id, upload, make_pdf, fake_storage, dispatcher
):
    pdf = make_pdf(pages=3, title="On Vision")
    response = upload(ada, workspace_id, pdf, filename="../../vit paper.pdf")

    assert response.status_code == 201
    doc = response.json()
    assert doc["status"] == "uploaded"
    assert doc["filename"] == "../../vit paper.pdf"
    assert doc["num_pages"] == 3
    assert doc["title"] == "On Vision"
    assert doc["size_bytes"] == len(pdf)
    assert doc["content_hash"] == hashlib.sha256(pdf).hexdigest()
    assert doc["duplicate"] is False
    assert doc["progress"] == 0
    assert [(s["stage"], s["status"]) for s in doc["stages"]] == [
        ("parse", "pending"),
        ("classify", "pending"),
        ("extract", "pending"),
        ("embed", "pending"),
    ]

    # Stored under the document's prefix with a sanitized name.
    assert fake_storage.objects == {f"documents/{doc['id']}/source/vit_paper.pdf": pdf}
    assert [(str(d), s) for d, s in dispatcher.calls] == [(doc["id"], Stage.PARSE)]


def test_reuploading_the_same_file_returns_the_existing_document(
    api, ada, workspace_id, upload, make_pdf, fake_storage, dispatcher
):
    pdf = make_pdf()
    first = upload(ada, workspace_id, pdf)
    second = upload(ada, workspace_id, pdf, filename="renamed.pdf")

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["duplicate"] is True
    assert len(fake_storage.objects) == 1
    assert len(dispatcher.calls) == 1
    assert len(api.get(f"/workspaces/{workspace_id}/documents", headers=ada.headers).json()) == 1


@pytest.mark.parametrize(
    ("content", "filename", "content_type", "status"),
    [
        (b"just some text", "notes.txt", "text/plain", 415),
        (b"\x89PNG\r\n\x1a\n....", "figure.png", "image/png", 415),
        (b"\x89PNG\r\n\x1a\n....", "sneaky.pdf", "application/pdf", 415),
        (b"", "empty.pdf", "application/pdf", 422),
        (b"%PDF-1.7\n this is not a real pdf", "broken.pdf", "application/pdf", 422),
    ],
)
def test_invalid_files_are_rejected(
    ada, workspace_id, upload, fake_storage, dispatcher, content, filename, content_type, status
):
    response = upload(ada, workspace_id, content, filename=filename, content_type=content_type)
    assert response.status_code == status, response.text
    assert fake_storage.objects == {}
    assert dispatcher.calls == []


def test_page_limit(make_client, make_pdf, signup, workspace_of, upload):
    make_client(RL_UPLOAD_MAX_PAGES="2")
    ada = signup("ada@example.com")
    workspace_id = workspace_of(ada)

    response = upload(ada, workspace_id, make_pdf(pages=3))
    assert response.status_code == 422
    assert "limit is 2" in response.json()["detail"]
    assert upload(ada, workspace_id, make_pdf(pages=2)).status_code == 201


def test_size_limit(make_client, make_pdf, fake_storage):
    # 1 KiB file limit; the request limit adds 1 MiB for multipart framing,
    # so a mid-sized file is refused by the handler...
    client = make_client(RL_UPLOAD_MAX_BYTES="1024")
    token = client.post(
        "/auth/signup", json={"email": "big@example.com", "password": "correct horse"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = client.post("/workspaces", json={"name": "W"}, headers=headers).json()["id"]
    url = f"/workspaces/{workspace_id}/documents"

    pdf = make_pdf(pages=30)
    assert len(pdf) > 1024
    handled = client.post(url, files={"file": ("a.pdf", pdf, "application/pdf")}, headers=headers)
    assert handled.status_code == 413
    assert handled.json()["detail"] == "File exceeds the 1 KB limit."

    # ...and a body declared bigger than the request limit is refused unread.
    huge = b"%PDF-" + b"0" * (2 * 1024 * 1024)
    refused = client.post(url, files={"file": ("b.pdf", huge, "application/pdf")}, headers=headers)
    assert refused.status_code == 413
    assert fake_storage.objects == {}


def test_storage_outage_fails_the_upload_cleanly(api, ada, workspace_id, upload, fake_storage):
    fake_storage.fail_uploads = True
    response = upload(ada, workspace_id)
    assert response.status_code == 503
    assert api.get(f"/workspaces/{workspace_id}/documents", headers=ada.headers).json() == []


def test_a_broker_outage_marks_the_document_failed_and_retry_requeues_it(
    api, ada, workspace_id, upload, dispatcher
):
    dispatcher.fail = True
    response = upload(ada, workspace_id)
    assert response.status_code == 201
    doc = response.json()
    assert doc["status"] == "failed"
    assert "could not be queued" in doc["error"]

    dispatcher.fail = False
    retried = api.post(
        f"/workspaces/{workspace_id}/documents/{doc['id']}/retry", headers=ada.headers
    )
    assert retried.status_code == 200
    assert retried.json()["status"] == "uploaded"
    assert retried.json()["error"] is None
    assert [s for _, s in dispatcher.calls] == [Stage.PARSE]


def test_only_failed_documents_can_be_retried(api, ada, workspace_id, upload):
    doc = upload(ada, workspace_id).json()
    response = api.post(
        f"/workspaces/{workspace_id}/documents/{doc['id']}/retry", headers=ada.headers
    )
    assert response.status_code == 409


def test_get_list_and_delete(api, ada, workspace_id, upload, fake_storage):
    first = upload(ada, workspace_id).json()
    second = upload(ada, workspace_id).json()
    base = f"/workspaces/{workspace_id}/documents"

    listed = api.get(base, headers=ada.headers).json()
    assert [d["id"] for d in listed] == [second["id"], first["id"]]  # newest first
    assert api.get(f"{base}/{first['id']}", headers=ada.headers).json()["id"] == first["id"]

    assert api.delete(f"{base}/{first['id']}", headers=ada.headers).status_code == 204
    assert api.get(f"{base}/{first['id']}", headers=ada.headers).status_code == 404
    assert not any(key.startswith(f"documents/{first['id']}/") for key in fake_storage.objects)
    assert len(fake_storage.objects) == 1


# --------------------------------------------------------------------------
# End to end: upload → pipeline (in-process worker) → indexed
# --------------------------------------------------------------------------


class InlineWorkerDispatcher:
    """Runs the real worker tasks eagerly, as a live worker would."""

    def dispatch(self, document_id, stage):
        from researchlens_worker.tasks import dispatch_stage

        dispatch_stage(document_id, stage)


@pytest.fixture
def inline_worker(api):
    from researchlens_api.dispatch import get_dispatcher
    from researchlens_worker.celery_app import celery_app

    celery_app.conf.task_always_eager = True
    api.app.dependency_overrides[get_dispatcher] = InlineWorkerDispatcher
    yield
    celery_app.conf.task_always_eager = False


def test_upload_runs_through_the_pipeline_to_indexed(
    api, ada, workspace_id, upload, make_pdf, inline_worker
):
    response = upload(ada, workspace_id, make_pdf(pages=5, title="End to End"))
    assert response.status_code == 201

    doc = api.get(
        f"/workspaces/{workspace_id}/documents/{response.json()['id']}", headers=ada.headers
    ).json()
    assert doc["status"] == "indexed"
    assert doc["progress"] == 1.0
    assert doc["num_pages"] == 5
    assert {s["status"] for s in doc["stages"]} == {"succeeded"}
    assert all(s["attempts"] == 1 for s in doc["stages"])


def test_a_failing_stage_surfaces_in_the_api_and_retry_resumes_there(
    api, ada, workspace_id, upload, inline_worker, monkeypatch
):
    from researchlens_worker import pipeline

    def broken(_ctx):
        raise RuntimeError("embedder offline")

    monkeypatch.setitem(pipeline.STAGE_HANDLERS, Stage.EMBED, broken)
    doc_id = upload(ada, workspace_id).json()["id"]
    url = f"/workspaces/{workspace_id}/documents/{doc_id}"

    failed = api.get(url, headers=ada.headers).json()
    assert failed["status"] == "failed"
    assert "embedder offline" in failed["error"]
    stages = {s["stage"]: s for s in failed["stages"]}
    assert stages["extract"]["status"] == "succeeded"
    assert stages["embed"]["status"] == "failed"
    assert stages["embed"]["error"] == "embedder offline"
    assert failed["progress"] == 0.75

    # Fix the stage and retry: earlier stages are not redone.
    monkeypatch.setitem(pipeline.STAGE_HANDLERS, Stage.EMBED, lambda _ctx: {})
    retried = api.post(f"{url}/retry", headers=ada.headers)
    assert retried.status_code == 200

    done = api.get(url, headers=ada.headers).json()
    assert done["status"] == "indexed"
    stages = {s["stage"]: s for s in done["stages"]}
    assert stages["parse"]["attempts"] == 1
    assert stages["embed"]["attempts"] == 4  # 3 failed tries + the successful retry
