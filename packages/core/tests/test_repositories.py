"""Tenant isolation at the repository layer, against a real Postgres.

These are the guarantees the API relies on: a scope is only issued to members,
and everything a scope can reach belongs to its workspace.
"""

from __future__ import annotations

import uuid

import pytest
from researchlens_core.db.models import DocumentStatus, JobStatus, WorkspaceRole
from researchlens_core.pipeline import STAGES, reset_for_retry
from researchlens_core.repositories import (
    ConflictError,
    DocumentRepository,
    NotFoundError,
    PermissionDeniedError,
    UserRepository,
    WorkspaceRepository,
    WorkspaceScope,
)


def _user(session, email):
    return UserRepository(session).create(email=email, password_hash="x", display_name=None)


def _document(repo: DocumentRepository, content_hash: str = "a" * 64):
    return repo.add(
        document_id=uuid.uuid4(),
        filename="paper.pdf",
        content_hash=content_hash,
        storage_key="documents/x/source/paper.pdf",
        mime_type="application/pdf",
        size_bytes=100,
        num_pages=3,
        title=None,
    )


@pytest.fixture
def two_tenants(db_session):
    """Alice and Bob, each with a workspace holding one document."""
    alice = _user(db_session, "alice@example.com")
    bob = _user(db_session, "bob@example.com")
    alice_ws, alice_scope = WorkspaceRepository(db_session, alice.id).create(
        name="Alice's papers", description=None
    )
    bob_ws, bob_scope = WorkspaceRepository(db_session, bob.id).create(
        name="Bob's papers", description=None
    )
    alice_doc = _document(DocumentRepository(db_session, alice_scope), "a" * 64)
    bob_doc = _document(DocumentRepository(db_session, bob_scope), "b" * 64)
    db_session.commit()
    return {
        "alice": alice,
        "bob": bob,
        "alice_ws": alice_ws,
        "bob_ws": bob_ws,
        "alice_scope": alice_scope,
        "bob_scope": bob_scope,
        "alice_doc": alice_doc,
        "bob_doc": bob_doc,
    }


def test_a_scope_cannot_be_forged():
    with pytest.raises(TypeError):
        WorkspaceScope(workspace_id=uuid.uuid4(), user_id=uuid.uuid4(), role=WorkspaceRole.OWNER)


def test_non_members_cannot_resolve_a_scope(db_session, two_tenants):
    alice_repo = WorkspaceRepository(db_session, two_tenants["alice"].id)
    with pytest.raises(NotFoundError):
        alice_repo.resolve_scope(two_tenants["bob_ws"].id)


def test_missing_and_foreign_workspaces_look_identical(db_session, two_tenants):
    alice_repo = WorkspaceRepository(db_session, two_tenants["alice"].id)
    with pytest.raises(NotFoundError) as foreign:
        alice_repo.resolve_scope(two_tenants["bob_ws"].id)
    with pytest.raises(NotFoundError) as missing:
        alice_repo.resolve_scope(uuid.uuid4())
    assert foreign.value.message == missing.value.message


def test_listing_shows_only_memberships(db_session, two_tenants):
    listed = WorkspaceRepository(db_session, two_tenants["alice"].id).list_for_user()
    assert [ws.id for ws, _ in listed] == [two_tenants["alice_ws"].id]
    assert listed[0][1] is WorkspaceRole.OWNER


def test_document_counts_cover_only_memberships(db_session, two_tenants):
    counts = WorkspaceRepository(db_session, two_tenants["alice"].id).document_counts()
    assert counts == {two_tenants["alice_ws"].id: 1}


def test_a_scope_reaches_only_its_own_documents(db_session, two_tenants):
    repo = DocumentRepository(db_session, two_tenants["alice_scope"])
    assert [d.id for d in repo.list_documents()] == [two_tenants["alice_doc"].id]
    with pytest.raises(NotFoundError):
        repo.get(two_tenants["bob_doc"].id)
    with pytest.raises(NotFoundError):
        repo.get_for_update(two_tenants["bob_doc"].id)
    with pytest.raises(NotFoundError):
        repo.delete(two_tenants["bob_doc"].id)
    # Dedupe is per workspace: Bob's checksum is invisible to Alice.
    assert repo.find_by_hash("b" * 64) is None


def test_stage_lookup_ignores_foreign_documents(db_session, two_tenants):
    repo = DocumentRepository(db_session, two_tenants["alice_scope"])
    jobs = repo.stages([two_tenants["alice_doc"], two_tenants["bob_doc"]])
    assert len(jobs[two_tenants["alice_doc"].id]) == len(STAGES)
    assert jobs[two_tenants["bob_doc"].id] == []


def test_the_same_file_may_live_in_two_workspaces(db_session, two_tenants):
    # Bob uploads Alice's exact file: allowed, since dedupe is per workspace.
    bob_repo = DocumentRepository(db_session, two_tenants["bob_scope"])
    _document(bob_repo, "a" * 64)
    db_session.commit()


def test_duplicate_content_in_one_workspace_conflicts(db_session, two_tenants):
    repo = DocumentRepository(db_session, two_tenants["alice_scope"])
    with pytest.raises(ConflictError):
        _document(repo, "a" * 64)
    # The savepoint kept the session usable.
    assert len(repo.list_documents()) == 1


def test_a_document_is_created_with_one_pending_job_per_stage(db_session, two_tenants):
    doc = two_tenants["alice_doc"]
    jobs = DocumentRepository(db_session, two_tenants["alice_scope"]).stages([doc])[doc.id]
    assert [job.type.value for job in jobs] == [stage.value for stage in STAGES]
    assert {job.status for job in jobs} == {JobStatus.PENDING}
    assert doc.status is DocumentStatus.UPLOADED


def test_viewers_can_read_but_not_write(db_session, two_tenants):
    carol = _user(db_session, "carol@example.com")
    WorkspaceRepository(db_session, two_tenants["alice"].id).add_member(
        two_tenants["alice_scope"], carol, WorkspaceRole.VIEWER
    )
    db_session.commit()

    scope = WorkspaceRepository(db_session, carol.id).resolve_scope(two_tenants["alice_ws"].id)
    repo = DocumentRepository(db_session, scope)
    assert len(repo.list_documents()) == 1
    with pytest.raises(PermissionDeniedError):
        _document(repo, "c" * 64)
    with pytest.raises(PermissionDeniedError):
        repo.delete(two_tenants["alice_doc"].id)


def test_membership_rules(db_session, two_tenants):
    alice_repo = WorkspaceRepository(db_session, two_tenants["alice"].id)
    scope = two_tenants["alice_scope"]
    bob = two_tenants["bob"]

    with pytest.raises(PermissionDeniedError):
        alice_repo.add_member(scope, bob, WorkspaceRole.OWNER)
    alice_repo.add_member(scope, bob, WorkspaceRole.EDITOR)
    with pytest.raises(ConflictError):
        alice_repo.add_member(scope, bob, WorkspaceRole.VIEWER)
    db_session.commit()

    # Bob, an editor, can neither remove the owner nor delete the workspace.
    bob_repo = WorkspaceRepository(db_session, bob.id)
    bob_scope = bob_repo.resolve_scope(two_tenants["alice_ws"].id)
    assert bob_scope.role is WorkspaceRole.EDITOR
    with pytest.raises(PermissionDeniedError):
        bob_repo.remove_member(bob_scope, two_tenants["alice"].id)
    with pytest.raises(PermissionDeniedError):
        bob_repo.delete(bob_scope)
    # ...but may leave.
    bob_repo.remove_member(bob_scope, bob.id)
    db_session.commit()
    with pytest.raises(NotFoundError):
        bob_repo.resolve_scope(two_tenants["alice_ws"].id)


def test_the_owner_cannot_be_removed(db_session, two_tenants):
    repo = WorkspaceRepository(db_session, two_tenants["alice"].id)
    with pytest.raises(PermissionDeniedError):
        repo.remove_member(two_tenants["alice_scope"], two_tenants["alice"].id)


def test_slugs_are_unique_per_owner(db_session, two_tenants):
    repo = WorkspaceRepository(db_session, two_tenants["alice"].id)
    second, _ = repo.create(name="Alice's papers", description=None)
    third, _ = repo.create(name="Alice's papers", description=None)
    assert two_tenants["alice_ws"].slug == "alice-s-papers"
    assert second.slug == "alice-s-papers-2"
    assert third.slug == "alice-s-papers-3"


def test_emails_are_unique_case_insensitively(db_session, two_tenants):
    with pytest.raises(ConflictError):
        _user(db_session, "ALICE@example.com")
    assert UserRepository(db_session).get_by_email(" Alice@Example.com ") is not None


def test_retry_resumes_from_the_failed_stage(db_session, two_tenants):
    doc = two_tenants["alice_doc"]
    repo = DocumentRepository(db_session, two_tenants["alice_scope"])
    parse, classify, *_ = repo.stages([doc])[doc.id]
    parse.status = JobStatus.SUCCEEDED
    classify.status = JobStatus.FAILED
    classify.error = "boom"
    doc.status = DocumentStatus.FAILED
    db_session.flush()

    stage = reset_for_retry(db_session, doc)
    assert stage is not None and stage.value == "classify"
    assert doc.status is DocumentStatus.UPLOADED
    assert parse.status is JobStatus.SUCCEEDED
    assert classify.status is JobStatus.PENDING
    assert classify.error is None
