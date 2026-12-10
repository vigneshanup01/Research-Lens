"""Upload documents into a workspace and follow them through the pipeline."""

from __future__ import annotations

import hashlib
import uuid
from typing import BinaryIO

from fastapi import APIRouter, File, HTTPException, Response, UploadFile, status
from researchlens_core import get_logger, storage
from researchlens_core.db.models import Document, DocumentStatus, WorkspaceRole
from researchlens_core.pdf import InvalidPdfError, inspect_pdf, looks_like_pdf
from researchlens_core.pipeline import Stage, reset_for_retry
from researchlens_core.repositories import ConflictError, DocumentRepository
from sqlalchemy.orm import Session

from researchlens_api.deps import AppSettings, DbSession, Dispatcher, Documents, Scope
from researchlens_api.dispatch import PipelineDispatcher
from researchlens_api.limits import human_bytes
from researchlens_api.schemas import DocumentOut

router = APIRouter(prefix="/workspaces/{workspace_id}/documents", tags=["documents"])
log = get_logger(__name__)

PDF_MIME = "application/pdf"
# Browsers label PDFs inconsistently; the bytes are checked regardless.
ACCEPTED_CONTENT_TYPES = {PDF_MIME, "application/x-pdf", "application/octet-stream", ""}
_CHUNK = 1024 * 1024
QUEUE_FAILED = "Processing could not be queued. Retry the document."


def _out(repo: DocumentRepository, document: Document, *, duplicate: bool = False) -> DocumentOut:
    jobs = repo.stages([document]).get(document.id, [])
    return DocumentOut.build(document, jobs, duplicate=duplicate)


def _hash_and_size(stream: BinaryIO, max_bytes: int) -> tuple[str, int]:
    """SHA-256 and byte count, read in chunks; 413 past ``max_bytes``."""
    digest = hashlib.sha256()
    size = 0
    stream.seek(0)
    while chunk := stream.read(_CHUNK):
        size += len(chunk)
        if size > max_bytes:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"File exceeds the {human_bytes(max_bytes)} limit.",
            )
        digest.update(chunk)
    stream.seek(0)
    return digest.hexdigest(), size


def _dispatch_or_fail(
    db: Session, dispatcher: PipelineDispatcher, document: Document, stage: Stage
) -> None:
    """Queue a stage; if the broker is down, fail the document visibly so it
    can be retried, rather than leaving it 'uploaded' forever."""
    try:
        dispatcher.dispatch(document.id, stage)
    except Exception:
        log.exception("pipeline.dispatch_failed", document_id=str(document.id), stage=stage)
        document.status = DocumentStatus.FAILED
        document.error = QUEUE_FAILED
        db.commit()


@router.post(
    "",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {"description": "The same file is already in this workspace; it is returned."},
        413: {"description": "File too large."},
        415: {"description": "Not a PDF."},
        422: {"description": "Unreadable PDF, or too many pages."},
    },
)
def upload_document(
    response: Response,
    scope: Scope,
    repo: Documents,
    db: DbSession,
    dispatcher: Dispatcher,
    settings: AppSettings,
    file: UploadFile = File(..., description="A PDF."),
) -> DocumentOut:
    scope.require(WorkspaceRole.EDITOR)
    filename = (file.filename or "document.pdf").strip()[:500] or "document.pdf"

    # Type: a cheap check on the declared type, then the bytes themselves.
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type not in ACCEPTED_CONTENT_TYPES:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Only PDF files are accepted.")

    # Size, and the checksum used for dedupe, in one pass.
    content_hash, size = _hash_and_size(file.file, settings.upload_max_bytes)
    if size == 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The file is empty.")
    if not looks_like_pdf(file.file.read(1024)):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Only PDF files are accepted.")

    # Dedupe before the expensive part: the same bytes are the same paper.
    existing = repo.find_by_hash(content_hash)
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return _out(repo, existing, duplicate=True)

    # Page count (and that the file opens at all).
    try:
        info = inspect_pdf(file.file)
    except InvalidPdfError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if info.num_pages > settings.upload_max_pages:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"The PDF has {info.num_pages} pages; the limit is {settings.upload_max_pages}.",
        )

    document_id = uuid.uuid4()
    key = storage.document_key(document_id, filename)
    try:
        storage.put_stream(key, file.file, content_type=PDF_MIME)
    except Exception as exc:
        log.exception("storage.upload_failed", document_id=str(document_id))
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "File storage is unavailable; try again."
        ) from exc

    try:
        document = repo.add(
            document_id=document_id,
            filename=filename,
            content_hash=content_hash,
            storage_key=key,
            mime_type=PDF_MIME,
            size_bytes=size,
            num_pages=info.num_pages,
            title=info.title,
        )
        db.commit()
    except ConflictError:
        # A concurrent upload of the same file won the race; return its row.
        db.rollback()
        _delete_quietly(document_id)
        winner = repo.find_by_hash(content_hash)
        if winner is None:
            raise
        response.status_code = status.HTTP_200_OK
        return _out(repo, winner, duplicate=True)
    except Exception:
        db.rollback()
        _delete_quietly(document_id)
        raise

    log.info(
        "document.uploaded",
        document_id=str(document.id),
        size_bytes=size,
        num_pages=info.num_pages,
    )
    _dispatch_or_fail(db, dispatcher, document, Stage.PARSE)
    return _out(repo, document)


def _delete_quietly(document_id: uuid.UUID) -> None:
    try:
        storage.delete_prefix(storage.document_prefix(document_id))
    except Exception:
        log.warning("storage.cleanup_failed", document_id=str(document_id), exc_info=True)


@router.get("", response_model=list[DocumentOut])
def list_documents(repo: Documents) -> list[DocumentOut]:
    documents = repo.list_documents()
    jobs = repo.stages(documents)
    return [DocumentOut.build(doc, jobs.get(doc.id, [])) for doc in documents]


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(document_id: uuid.UUID, repo: Documents) -> DocumentOut:
    return _out(repo, repo.get(document_id))


@router.post("/{document_id}/retry", response_model=DocumentOut)
def retry_document(
    document_id: uuid.UUID,
    scope: Scope,
    repo: Documents,
    db: DbSession,
    dispatcher: Dispatcher,
) -> DocumentOut:
    """Run a failed document again, resuming at the stage that failed."""
    scope.require(WorkspaceRole.EDITOR)
    document = repo.get_for_update(document_id)
    if document.status is not DocumentStatus.FAILED:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only failed documents can be retried.")
    stage = reset_for_retry(db, document)
    db.commit()
    log.info("document.retry", document_id=str(document.id), stage=stage)
    if stage is not None:
        _dispatch_or_fail(db, dispatcher, document, stage)
    return _out(repo, document)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: uuid.UUID, repo: Documents, db: DbSession) -> None:
    document = repo.delete(document_id)
    db.commit()
    log.info("document.deleted", document_id=str(document.id))
    # Any in-flight stage task finds its job row gone and stops.
    _delete_quietly(document.id)
