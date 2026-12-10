"""User A can never see, change or even detect user B's workspaces and documents.

Every workspace-scoped route is exercised with B's ids by A — including A's
own workspace in the path with B's document id, the classic IDOR. The answer
must always be 404 (never 403, which would confirm the id exists), and B's
data must be untouched afterwards.
"""

from __future__ import annotations

import pytest


@pytest.fixture
def world(api, signup, workspace_of, upload):
    alice = signup("alice@example.com")
    bob = signup("bob@example.com")
    alice_ws = workspace_of(alice, "Alice")
    bob_ws = workspace_of(bob, "Bob")
    bob_doc = upload(bob, bob_ws).json()
    alice_doc = upload(alice, alice_ws).json()
    return {
        "alice": alice,
        "bob": bob,
        "alice_ws": alice_ws,
        "bob_ws": bob_ws,
        "alice_doc": alice_doc["id"],
        "bob_doc": bob_doc["id"],
    }


# (method, path template, json body). {ws} and {doc} are filled per case.
SCOPED_ROUTES = [
    ("GET", "/workspaces/{ws}", None),
    ("PATCH", "/workspaces/{ws}", {"name": "pwned"}),
    ("DELETE", "/workspaces/{ws}", None),
    ("GET", "/workspaces/{ws}/members", None),
    ("POST", "/workspaces/{ws}/members", {"email": "alice@example.com", "role": "editor"}),
    ("DELETE", "/workspaces/{ws}/members/{bob_user}", None),
    ("GET", "/workspaces/{ws}/documents", None),
    ("GET", "/workspaces/{ws}/documents/{doc}", None),
    ("POST", "/workspaces/{ws}/documents/{doc}/retry", None),
    ("DELETE", "/workspaces/{ws}/documents/{doc}", None),
]


def _call(api, account, method, template, body, **ids):
    return api.request(method, template.format(**ids), json=body, headers=account.headers)


@pytest.mark.parametrize(("method", "template", "body"), SCOPED_ROUTES)
def test_bobs_workspace_does_not_exist_for_alice(api, world, method, template, body):
    response = _call(
        api,
        world["alice"],
        method,
        template,
        body,
        ws=world["bob_ws"],
        doc=world["bob_doc"],
        bob_user=world["bob"].user_id,
    )
    assert response.status_code == 404, response.text


@pytest.mark.parametrize(
    ("method", "template", "body"), [r for r in SCOPED_ROUTES if "{doc}" in r[1]]
)
def test_bobs_document_is_not_reachable_through_alices_workspace(
    api, world, method, template, body
):
    response = _call(
        api,
        world["alice"],
        method,
        template,
        body,
        ws=world["alice_ws"],
        doc=world["bob_doc"],
        bob_user=world["bob"].user_id,
    )
    assert response.status_code == 404, response.text


def test_foreign_and_nonexistent_ids_are_indistinguishable(api, world):
    import uuid

    foreign = api.get(f"/workspaces/{world['bob_ws']}", headers=world["alice"].headers)
    missing = api.get(f"/workspaces/{uuid.uuid4()}", headers=world["alice"].headers)
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json()


def test_alice_cannot_upload_into_bobs_workspace(api, world, upload, fake_storage):
    before = set(fake_storage.objects)
    assert upload(world["alice"], world["bob_ws"]).status_code == 404
    assert set(fake_storage.objects) == before


def test_listings_contain_only_your_own_data(api, world):
    alice = world["alice"]
    workspaces = api.get("/workspaces", headers=alice.headers).json()
    assert [w["id"] for w in workspaces] == [world["alice_ws"]]

    documents = api.get(f"/workspaces/{world['alice_ws']}/documents", headers=alice.headers).json()
    assert [d["id"] for d in documents] == [world["alice_doc"]]


def test_dedupe_does_not_leak_across_workspaces(api, world, upload, make_pdf):
    # Alice uploads a file Bob already has: she gets a new document of her
    # own, not a "duplicate" pointing at Bob's.
    pdf = make_pdf(seed="shared-paper")
    bobs = upload(world["bob"], world["bob_ws"], pdf).json()
    alices = upload(world["alice"], world["alice_ws"], pdf)
    assert alices.status_code == 201
    assert alices.json()["duplicate"] is False
    assert alices.json()["id"] != bobs["id"]


def test_bobs_data_survives_alices_attempts(api, world):
    alice, bob = world["alice"], world["bob"]
    for method, template, body in SCOPED_ROUTES:
        _call(
            api,
            alice,
            method,
            template,
            body,
            ws=world["bob_ws"],
            doc=world["bob_doc"],
            bob_user=bob.user_id,
        )

    workspace = api.get(f"/workspaces/{world['bob_ws']}", headers=bob.headers)
    assert workspace.status_code == 200
    assert workspace.json()["name"] == "Bob"
    members = api.get(f"/workspaces/{world['bob_ws']}/members", headers=bob.headers).json()
    assert [m["email"] for m in members] == ["bob@example.com"]
    doc = api.get(
        f"/workspaces/{world['bob_ws']}/documents/{world['bob_doc']}", headers=bob.headers
    )
    assert doc.status_code == 200


@pytest.mark.parametrize(("method", "template", "body"), SCOPED_ROUTES)
def test_every_scoped_route_requires_authentication(api, world, method, template, body):
    url = template.format(ws=world["bob_ws"], doc=world["bob_doc"], bob_user=world["bob"].user_id)
    assert api.request(method, url, json=body).status_code == 401


def test_listing_and_creating_require_authentication(api):
    assert api.get("/workspaces").status_code == 401
    assert api.post("/workspaces", json={"name": "x"}).status_code == 401
