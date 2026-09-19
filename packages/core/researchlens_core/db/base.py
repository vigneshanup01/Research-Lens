"""Declarative base and the mixins every table is built from."""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import DateTime, ForeignKey, Integer, MetaData, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

from researchlens_core.evidence import BBox, ElementType, EvidenceRef

# Predictable constraint names keep Alembic migrations reversible.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_N_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class UUIDPrimaryKeyMixin:
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


class TimestampMixin:
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class EvidenceMixin:
    """Locates a row on a page: ``(doc_id, page, bbox, element_type, element_id)``.

    ``element_id`` is the row's own primary key, so any retrievable row can
    hand back a complete :class:`EvidenceRef` and the UI can highlight it.
    """

    @declared_attr
    def document_id(cls) -> Mapped[uuid.UUID]:
        return mapped_column(
            UUID(as_uuid=True),
            ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )

    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bbox: Mapped[dict[str, float] | None] = mapped_column(JSONB, nullable=True)

    @property
    def element_type(self) -> ElementType:
        raise NotImplementedError("each evidence-bearing table declares its element type")

    def evidence_ref(self) -> EvidenceRef:
        return EvidenceRef(
            doc_id=self.document_id,
            element_type=self.element_type,
            element_id=self.id,  # type: ignore[attr-defined]
            page=self.page_number,
            bbox=BBox(**self.bbox) if self.bbox else None,
        )

    def set_bbox(self, bbox: BBox | None) -> None:
        self.bbox = bbox.model_dump() if bbox else None
