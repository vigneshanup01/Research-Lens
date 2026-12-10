"""The ResearchLens schema.

Reading order mirrors the pipeline: people and workspaces own documents;
parsing fans a document out into pages, sections, chunks, figures and tables;
ML fills in entities and experiment results; embeddings index all of it;
conversations, messages and citations record what the agent answered and what
it stood on; jobs and eval_runs track the machinery.

Every row that can be retrieved carries the evidence tuple
``(document_id, page_number, bbox, element_type, element_id)`` via
:class:`EvidenceMixin`.
"""

from __future__ import annotations

import datetime as dt
import enum
import uuid
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from researchlens_core.components.types import EntityType
from researchlens_core.config import get_settings
from researchlens_core.db.base import Base, EvidenceMixin, TimestampMixin, UUIDPrimaryKeyMixin
from researchlens_core.evidence import BBox, ElementType, EvidenceRef

EMBEDDING_DIM = get_settings().embedding_dim


def _pg_enum(python_enum: type[enum.Enum], name: str) -> Enum:
    """Store enum *values* (lowercase) rather than member names."""
    return Enum(
        python_enum,
        name=name,
        values_callable=lambda e: [member.value for member in e],
        native_enum=True,
    )


# One shared instance: ElementType is stored on two tables, and reusing the
# object stops SQLAlchemy from emitting CREATE TYPE twice.
ELEMENT_TYPE_ENUM = _pg_enum(ElementType, "element_type")


class DocumentStatus(enum.StrEnum):
    """Where a document is in the ingestion pipeline.

    ``uploaded`` → ``parsing`` → ``classifying`` → ``extracting`` →
    ``embedding`` → ``indexed``, or ``failed`` from any stage. The status names
    the stage *in progress*; per-stage detail lives on the document's jobs.
    """

    UPLOADED = "uploaded"
    PARSING = "parsing"
    CLASSIFYING = "classifying"
    EXTRACTING = "extracting"
    EMBEDDING = "embedding"
    INDEXED = "indexed"
    FAILED = "failed"

    @property
    def is_terminal(self) -> bool:
        return self in (DocumentStatus.INDEXED, DocumentStatus.FAILED)


class WorkspaceRole(enum.StrEnum):
    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"


class FigureKind(enum.StrEnum):
    CHART = "chart"
    DIAGRAM = "diagram"
    TABLE_IMAGE = "table_image"
    PHOTO = "photo"
    EQUATION = "equation"
    UNKNOWN = "unknown"


class JobType(enum.StrEnum):
    INGEST = "ingest"
    PARSE = "parse"
    CLASSIFY = "classify"
    EXTRACT = "extract"
    EMBED = "embed"
    EVAL = "eval"


class JobStatus(enum.StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class MessageRole(enum.StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class RunStatus(enum.StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


# --------------------------------------------------------------------------
# People and tenancy
# --------------------------------------------------------------------------


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"

    # Stored lowercased; the unique constraint is what makes signup race-safe.
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    workspaces: Mapped[list[Workspace]] = relationship(back_populates="owner")
    memberships: Mapped[list[WorkspaceMember]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class RefreshToken(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One issued refresh token; ``id`` is the JWT's ``jti``.

    Tokens rotate on every use. Presenting a token that was already rotated or
    revoked means it leaked, so every live token of that user is revoked.
    """

    __tablename__ = "refresh_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    replaced_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class Workspace(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A collection of papers a person reads together. The unit of retrieval."""

    __tablename__ = "workspaces"
    __table_args__ = (UniqueConstraint("owner_id", "slug"),)

    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)

    owner: Mapped[User] = relationship(back_populates="workspaces")
    documents: Mapped[list[Document]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    members: Mapped[list[WorkspaceMember]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )


class WorkspaceMember(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Who may see a workspace, and what they may do in it.

    Membership is the only path to a workspace's contents: the owner has a
    row here too, so access checks never special-case ``owner_id``.
    """

    __tablename__ = "workspace_members"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[WorkspaceRole] = mapped_column(
        _pg_enum(WorkspaceRole, "workspace_role"), nullable=False
    )

    workspace: Mapped[Workspace] = relationship(back_populates="members")
    user: Mapped[User] = relationship(back_populates="memberships")


# --------------------------------------------------------------------------
# Documents and their parsed structure
# --------------------------------------------------------------------------


class Document(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        # Re-uploading the same PDF into a workspace must not duplicate work.
        UniqueConstraint("workspace_id", "content_hash"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    title: Mapped[str | None] = mapped_column(Text)
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(1000), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), default="application/pdf", nullable=False)
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    num_pages: Mapped[int | None] = mapped_column(Integer)

    status: Mapped[DocumentStatus] = mapped_column(
        _pg_enum(DocumentStatus, "document_status"),
        default=DocumentStatus.UPLOADED,
        nullable=False,
        index=True,
    )
    error: Mapped[str | None] = mapped_column(Text)
    parsed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    # Bibliographic metadata, filled from the PDF and/or a lookup.
    doi: Mapped[str | None] = mapped_column(String(200), index=True)
    arxiv_id: Mapped[str | None] = mapped_column(String(50), index=True)
    venue: Mapped[str | None] = mapped_column(String(300))
    year: Mapped[int | None] = mapped_column(Integer)
    authors: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    abstract: Mapped[str | None] = mapped_column(Text)
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    workspace: Mapped[Workspace] = relationship(back_populates="documents")
    pages: Mapped[list[Page]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )
    sections: Mapped[list[Section]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )
    chunks: Mapped[list[Chunk]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )
    figures: Mapped[list[Figure]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )
    tables: Mapped[list[DocumentTable]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class Page(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One rendered page. Page geometry is the frame every bbox is drawn in."""

    __tablename__ = "pages"
    __table_args__ = (UniqueConstraint("document_id", "page_number"),)

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[float] = mapped_column(Float, nullable=False)
    height: Mapped[float] = mapped_column(Float, nullable=False)
    rotation: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    text: Mapped[str | None] = mapped_column(Text)
    image_storage_key: Mapped[str | None] = mapped_column(String(1000))
    thumbnail_storage_key: Mapped[str | None] = mapped_column(String(1000))
    is_scanned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    document: Mapped[Document] = relationship(back_populates="pages")


class Section(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """The document outline. Gives chunks their place in the paper's argument."""

    __tablename__ = "sections"

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sections.id", ondelete="CASCADE")
    )
    title: Mapped[str | None] = mapped_column(Text)
    label: Mapped[str | None] = mapped_column(String(50))  # "3.2"
    level: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    start_page: Mapped[int | None] = mapped_column(Integer)
    end_page: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str | None] = mapped_column(String(50))  # abstract, method, results, ...

    document: Mapped[Document] = relationship(back_populates="sections")
    children: Mapped[list[Section]] = relationship(cascade="all, delete-orphan")
    chunks: Mapped[list[Chunk]] = relationship(back_populates="section")


class Chunk(UUIDPrimaryKeyMixin, TimestampMixin, EvidenceMixin, Base):
    """A retrievable span of text, located on a page."""

    __tablename__ = "chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "ordinal"),
        Index("ix_chunks_document_id_page_number", "document_id", "page_number"),
    )

    section_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sections.id", ondelete="SET NULL")
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int | None] = mapped_column(Integer)
    char_start: Mapped[int | None] = mapped_column(Integer)
    char_end: Mapped[int | None] = mapped_column(Integer)

    # Output of the TextClassifier component.
    content_label: Mapped[str | None] = mapped_column(String(50), index=True)
    label_confidence: Mapped[float | None] = mapped_column(Float)
    classifier: Mapped[str | None] = mapped_column(String(100))

    meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    document: Mapped[Document] = relationship(back_populates="chunks")
    section: Mapped[Section | None] = relationship(back_populates="chunks")

    @property
    def element_type(self) -> ElementType:
        return ElementType.CHUNK


class Figure(UUIDPrimaryKeyMixin, TimestampMixin, EvidenceMixin, Base):
    """A figure or chart, cropped to its own image so a VLM can read it."""

    __tablename__ = "figures"
    __table_args__ = (Index("ix_figures_document_id_page_number", "document_id", "page_number"),)

    label: Mapped[str | None] = mapped_column(String(100))  # "Figure 3"
    caption: Mapped[str | None] = mapped_column(Text)
    caption_bbox: Mapped[dict[str, float] | None] = mapped_column(JSONB)
    image_storage_key: Mapped[str | None] = mapped_column(String(1000))

    # Output of the ImageClassifier and VisionLanguageModel components.
    kind: Mapped[FigureKind] = mapped_column(
        _pg_enum(FigureKind, "figure_kind"), default=FigureKind.UNKNOWN, nullable=False
    )
    kind_confidence: Mapped[float | None] = mapped_column(Float)
    description: Mapped[str | None] = mapped_column(Text)
    ocr_text: Mapped[str | None] = mapped_column(Text)
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    document: Mapped[Document] = relationship(back_populates="figures")

    @property
    def element_type(self) -> ElementType:
        return ElementType.FIGURE


class DocumentTable(UUIDPrimaryKeyMixin, TimestampMixin, EvidenceMixin, Base):
    """A table kept three ways: structured cells, HTML, and a cropped image."""

    __tablename__ = "tables"
    __table_args__ = (Index("ix_tables_document_id_page_number", "document_id", "page_number"),)

    label: Mapped[str | None] = mapped_column(String(100))  # "Table 2"
    caption: Mapped[str | None] = mapped_column(Text)
    html: Mapped[str | None] = mapped_column(Text)
    markdown: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # {columns: [], rows: [[]]}
    num_rows: Mapped[int | None] = mapped_column(Integer)
    num_cols: Mapped[int | None] = mapped_column(Integer)
    image_storage_key: Mapped[str | None] = mapped_column(String(1000))
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    document: Mapped[Document] = relationship(back_populates="tables")

    @property
    def element_type(self) -> ElementType:
        return ElementType.TABLE


# --------------------------------------------------------------------------
# Extracted knowledge
# --------------------------------------------------------------------------


class Entity(UUIDPrimaryKeyMixin, TimestampMixin, EvidenceMixin, Base):
    """A dataset, metric, method or model mentioned in a paper."""

    __tablename__ = "entities"
    __table_args__ = (Index("ix_entities_type_normalized_name", "type", "normalized_name"),)

    chunk_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chunks.id", ondelete="CASCADE")
    )
    type: Mapped[EntityType] = mapped_column(_pg_enum(EntityType, "entity_type"), nullable=False)
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    normalized_name: Mapped[str | None] = mapped_column(String(500))
    confidence: Mapped[float | None] = mapped_column(Float)
    extractor: Mapped[str | None] = mapped_column(String(100))

    @property
    def element_type(self) -> ElementType:
        return ElementType.ENTITY


class ExperimentResult(UUIDPrimaryKeyMixin, TimestampMixin, EvidenceMixin, Base):
    """One (method, dataset, metric, value) cell — what paper comparisons run on.

    It points back at the table or chunk it came from, so a comparison table in
    the UI can always be opened to the exact source region.
    """

    __tablename__ = "experiment_results"
    __table_args__ = (Index("ix_experiment_results_dataset_metric_name", "dataset", "metric_name"),)

    source_table_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tables.id", ondelete="SET NULL")
    )
    source_chunk_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chunks.id", ondelete="SET NULL")
    )

    method: Mapped[str | None] = mapped_column(String(300), index=True)
    dataset: Mapped[str | None] = mapped_column(String(300))
    task: Mapped[str | None] = mapped_column(String(300))
    split: Mapped[str | None] = mapped_column(String(100))
    metric_name: Mapped[str] = mapped_column(String(100), nullable=False)
    metric_value: Mapped[float] = mapped_column(Float, nullable=False)
    units: Mapped[str | None] = mapped_column(String(50))
    is_best: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float)
    extractor: Mapped[str | None] = mapped_column(String(100))
    raw_text: Mapped[str | None] = mapped_column(Text)

    @property
    def element_type(self) -> ElementType:
        return ElementType.EXPERIMENT_RESULT


# --------------------------------------------------------------------------
# Retrieval
# --------------------------------------------------------------------------


class Embedding(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One vector for one element.

    Polymorphic by ``(owner_type, owner_id)`` rather than a column per source
    table: chunks, figures, tables and pages all land in the same index, which
    is what makes retrieval multimodal. ``model_name`` is part of the identity
    so two embedders can coexist during a migration or an A/B.
    """

    __tablename__ = "embeddings"
    __table_args__ = (
        UniqueConstraint("owner_type", "owner_id", "model_name"),
        Index("ix_embeddings_workspace_id_owner_type", "workspace_id", "owner_type"),
        Index(
            "ix_embeddings_vector_hnsw",
            "vector",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"vector": "vector_cosine_ops"},
        ),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    owner_type: Mapped[ElementType] = mapped_column(ELEMENT_TYPE_ENUM, nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    model_name: Mapped[str] = mapped_column(String(200), nullable=False)
    dim: Mapped[int] = mapped_column(Integer, nullable=False)
    vector: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)


# --------------------------------------------------------------------------
# Conversations and citations
# --------------------------------------------------------------------------


class Conversation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "conversations"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    title: Mapped[str | None] = mapped_column(Text)
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    messages: Mapped[list[Message]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )


class Message(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_conversation_id_created_at", "conversation_id", "created_at"),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[MessageRole] = mapped_column(_pg_enum(MessageRole, "message_role"), nullable=False)
    content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    tool_calls: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    usage: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    model_name: Mapped[str | None] = mapped_column(String(200))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")
    citations: Mapped[list[Citation]] = relationship(
        back_populates="message", cascade="all, delete-orphan"
    )


class Citation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """What an answer stood on — the evidence tuple, persisted.

    Stored flat (not as an FK to chunks/figures/tables) so a citation survives
    re-parsing and still renders: the tuple is the contract, and
    ``element_type`` says which table ``element_id`` refers to.
    """

    __tablename__ = "citations"
    __table_args__ = (Index("ix_citations_message_id_rank", "message_id", "rank"),)

    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("messages.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    element_type: Mapped[ElementType] = mapped_column(ELEMENT_TYPE_ENUM, nullable=False)
    element_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer)
    bbox: Mapped[dict[str, float] | None] = mapped_column(JSONB)
    quote: Mapped[str | None] = mapped_column(Text)
    score: Mapped[float | None] = mapped_column(Float)
    rank: Mapped[int | None] = mapped_column(Integer)

    message: Mapped[Message] = relationship(back_populates="citations")

    def evidence_ref(self) -> EvidenceRef:
        return EvidenceRef(
            doc_id=self.document_id,
            element_type=self.element_type,
            element_id=self.element_id,
            page=self.page_number,
            bbox=BBox(**self.bbox) if self.bbox else None,
        )

    @classmethod
    def from_ref(cls, ref: EvidenceRef, **kwargs: Any) -> Citation:
        return cls(
            document_id=ref.doc_id,
            element_type=ref.element_type,
            element_id=ref.element_id,
            page_number=ref.page,
            bbox=ref.bbox.model_dump() if ref.bbox else None,
            **kwargs,
        )


# --------------------------------------------------------------------------
# Operations
# --------------------------------------------------------------------------


class Job(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A unit of background work. Mirrors Celery state into something queryable."""

    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_status_type", "status", "type"),
        # One job per pipeline stage per document: the row a stage task claims,
        # which is what makes a redelivered task a no-op. (NULLs are distinct,
        # so document-less jobs such as evals are unaffected.)
        UniqueConstraint("document_id", "type"),
    )

    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    type: Mapped[JobType] = mapped_column(_pg_enum(JobType, "job_type"), nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        _pg_enum(JobStatus, "job_status"), default=JobStatus.PENDING, nullable=False
    )
    celery_task_id: Mapped[str | None] = mapped_column(String(200), index=True)
    progress: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class EvalRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One run of an eval suite, with the config and git sha that produced it.

    Retrieval and extraction quality are claims; this table is what makes them
    checkable over time.
    """

    __tablename__ = "eval_runs"
    __table_args__ = (Index("ix_eval_runs_suite_created_at", "suite", "created_at"),)

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    suite: Mapped[str] = mapped_column(String(100), nullable=False)
    git_sha: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[RunStatus] = mapped_column(
        _pg_enum(RunStatus, "run_status"), default=RunStatus.RUNNING, nullable=False
    )
    config: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    notes: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


__all__ = [
    "Base",
    "Chunk",
    "Citation",
    "Conversation",
    "Document",
    "DocumentStatus",
    "DocumentTable",
    "Embedding",
    "Entity",
    "EntityType",
    "EvalRun",
    "ExperimentResult",
    "Figure",
    "FigureKind",
    "Job",
    "JobStatus",
    "JobType",
    "Message",
    "MessageRole",
    "Page",
    "RefreshToken",
    "RunStatus",
    "Section",
    "User",
    "Workspace",
    "WorkspaceMember",
    "WorkspaceRole",
]
