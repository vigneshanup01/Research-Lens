"""Workspace CRUD and membership over HTTP."""

from __future__ import annotations


def test_create_list_get_update_delete(api, signup):
    ada = signup("ada@example.com")

    created = api.post(
        "/workspaces",
        json={"name": "  Vision Transformers ", "description": "ViT papers"},
        headers=ada.headers,
    )
    assert created.status_code == 201
    workspace = created.json()
    assert workspace["name"] == "Vision Transformers"
    assert workspace["slug"] == "vision-transformers"
    assert workspace["role"] == "owner"
    assert workspace["document_count"] == 0

    listed = api.get("/workspaces", headers=ada.headers).json()
    assert [w["id"] for w in listed] == [workspace["id"]]

    url = f"/workspaces/{workspace['id']}"
    assert api.get(url, headers=ada.headers).json()["description"] == "ViT papers"

    renamed = api.patch(url, json={"name": "ViTs"}, headers=ada.headers)
    assert renamed.status_code == 200
    assert renamed.json()["slug"] == "vits"
    assert renamed.json()["description"] == "ViT papers"

    assert api.delete(url, headers=ada.headers).status_code == 204
    assert api.get(url, headers=ada.headers).status_code == 404
    assert api.get("/workspaces", headers=ada.headers).json() == []


def test_workspace_input_is_validated(api, signup):
    ada = signup("ada@example.com")
    assert api.post("/workspaces", json={"name": "   "}, headers=ada.headers).status_code == 422
    assert api.post("/workspaces", json={"name": "x" * 201}, headers=ada.headers).status_code == 422


def test_document_counts_are_reported(api, signup, workspace_of, upload):
    ada = signup("ada@example.com")
    workspace_id = workspace_of(ada)
    upload(ada, workspace_id)
    upload(ada, workspace_id)
    assert api.get(f"/workspaces/{workspace_id}", headers=ada.headers).json()["document_count"] == 2
    assert api.get("/workspaces", headers=ada.headers).json()[0]["document_count"] == 2


def test_owners_manage_members(api, signup, workspace_of):
    ada = signup("ada@example.com")
    bob = signup("bob@example.com")
    workspace_id = workspace_of(ada)
    members_url = f"/workspaces/{workspace_id}/members"

    added = api.post(
        members_url, json={"email": "BOB@example.com", "role": "editor"}, headers=ada.headers
    )
    assert added.status_code == 201
    assert added.json()["role"] == "editor"
    assert added.json()["user_id"] == bob.user_id

    again = api.post(members_url, json={"email": "bob@example.com"}, headers=ada.headers)
    assert again.status_code == 409
    unknown = api.post(members_url, json={"email": "nobody@example.com"}, headers=ada.headers)
    assert unknown.status_code == 404
    owner = api.post(
        members_url, json={"email": "bob@example.com", "role": "owner"}, headers=ada.headers
    )
    assert owner.status_code == 422

    roles = {m["email"]: m["role"] for m in api.get(members_url, headers=ada.headers).json()}
    assert roles == {"ada@example.com": "owner", "bob@example.com": "editor"}

    # Bob now sees the workspace with his role.
    assert api.get("/workspaces", headers=bob.headers).json()[0]["role"] == "editor"

    removed = api.delete(f"{members_url}/{bob.user_id}", headers=ada.headers)
    assert removed.status_code == 204
    assert api.get(f"/workspaces/{workspace_id}", headers=bob.headers).status_code == 404


def test_roles_limit_what_members_can_do(api, signup, workspace_of, upload):
    ada = signup("ada@example.com")
    eve = signup("eve@example.com")
    vic = signup("vic@example.com")
    workspace_id = workspace_of(ada)
    url = f"/workspaces/{workspace_id}"
    api.post(f"{url}/members", json={"email": eve.email, "role": "editor"}, headers=ada.headers)
    api.post(f"{url}/members", json={"email": vic.email, "role": "viewer"}, headers=ada.headers)

    # Viewer: read-only.
    assert api.get(url, headers=vic.headers).status_code == 200
    assert api.get(f"{url}/documents", headers=vic.headers).status_code == 200
    assert api.patch(url, json={"name": "Mine"}, headers=vic.headers).status_code == 403
    assert upload(vic, workspace_id).status_code == 403

    # Editor: content, not administration.
    assert api.patch(url, json={"name": "Shared"}, headers=eve.headers).status_code == 200
    assert upload(eve, workspace_id).status_code == 201
    assert api.delete(url, headers=eve.headers).status_code == 403
    assert (
        api.post(f"{url}/members", json={"email": "x@example.com"}, headers=eve.headers).status_code
        == 403
    )
    assert api.delete(f"{url}/members/{vic.user_id}", headers=eve.headers).status_code == 403

    # Anyone but the owner may leave.
    assert api.delete(f"{url}/members/{vic.user_id}", headers=vic.headers).status_code == 204
    assert api.delete(f"{url}/members/{ada.user_id}", headers=ada.headers).status_code == 403


def test_deleting_a_workspace_removes_its_files(api, signup, workspace_of, upload, fake_storage):
    ada = signup("ada@example.com")
    workspace_id = workspace_of(ada)
    upload(ada, workspace_id)
    assert fake_storage.objects

    assert api.delete(f"/workspaces/{workspace_id}", headers=ada.headers).status_code == 204
    assert fake_storage.objects == {}
