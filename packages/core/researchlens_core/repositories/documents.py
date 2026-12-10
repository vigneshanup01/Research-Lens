"""Documents, always within one workspace scope."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from researchlens_core.db.models import Document, DocumentStatus, Job, WorkspaceRole
from researchlens_core.pipeline import create_stage_jobs, stage_jobs
from researchlens_core.repositories.errors import ConflictError, NotFoundError
from researchlens_core.repositories.workspaces import WorkspaceScope

DOCUMENT_NOT_FOUND = "Document not found."


class DocumentRepository:
    """Every query here filters on ``scope.workspace_id``.

    There is no method that takes a bare document id without the scope, so a
    document id from another workspace resolves to :class:`NotFoundError`
    exactly as a nonexistent one does.
    """

    def __init__(self, session: Session, scope: WorkspaceScope) -> None:
        self.session = session
        self.scope = scope

    def list_documents(self) -> list[Document]:
        return list(
            self.session.scalars(
                select(Document)
                .where(Document.workspace_id == self.scope.workspace_id)
                .order_by(Document.created_at.desc(), Document.id)
            )
        )

    def get(self, document_id: uuid.UUID) -> Document:
        document = self.session.scalar(
            select(Document).where(
                Document.id == document_id,
                Document.workspace_id == self.scope.workspace_id,
            )
        )
        if document is None:
            raise NotFoundError(DOCUMENT_NOT_FOUND)
        return document

    def get_for_update(self, document_id: uuid.UUID) -> Document:
        document = self.session.scalar(
            select(Document)
            .where(
                Document.id == document_id,
                Document.workspace_id == self.scope.workspace_id,
            )
            .with_for_update()
        )
        if document is None:
            raise NotFoundError(DOCUMENT_NOT_FOUND)
        return document

    def find_by_hash(self, content_hash: str) -> Document | None:
        return self.session.scalar(
            select(Document).where(
                Document.workspace_id == self.scope.workspace_id,
                Document.content_hash == content_hash,
            )
        )

    def add(
        self,
        *,
        document_id: uuid.UUID,
        filename: str,
        content_hash: str,
        storage_key: str,
        mime_type: str,
        size_bytes: int,
        num_pages: int | None,
        title: str | None,
    ) -> Document:
        """Create a document and its pending stage jobs.

        Raises :class:`ConflictError` if the same content is already in this
        workspace (the unique constraint settles concurrent uploads).
        """
        self.scope.require(WorkspaceRole.EDITOR)
        document = Document(
            id=document_id,
            workspace_id=self.scope.workspace_id,
            uploaded_by=self.scope.user_id,
            filename=filename,
            content_hash=content_hash,
            storage_key=storage_key,
            mime_type=mime_type,
            size_bytes=size_bytes,
            num_pages=num_pages,
            title=title,
            status=DocumentStatus.UPLOADED,
        )
        try:
            with self.session.begin_nested():
                self.session.add(document)
                self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("This file is already in the workspace.") from exc
        create_stage_jobs(self.session, document)
        self.session.flush()
        return document

    def delete(self, document_id: uuid.UUID) -> Document:
        self.scope.require(WorkspaceRole.EDITOR)
        document = self.get(document_id)
        self.session.delete(document)
        self.session.flush()
        return document

    def stages(self, documents: list[Document]) -> dict[uuid.UUID, list[Job]]:
        return stage_jobs(
            self.session,
            [document.id for document in documents],
            workspace_id=self.scope.workspace_id,
        )
