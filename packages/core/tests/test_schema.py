"""Schema invariants worth failing a build over."""

import uuid

import pytest
from researchlens_core.db.base import Base, EvidenceMixin
from researchlens_core.db.models import Chunk, Citation, DocumentTable, Entity, Figure
from researchlens_core.evidence import BBox, ElementType, EvidenceRef

EXPECTED_TABLES = {
    "users",
    "workspaces",
    "documents",
    "pages",
    "sections",
    "chunks",
    "figures",
    "tables",
    "entities",
    "experiment_results",
    "embeddings",
    "conversations",
    "messages",
    "citations",
    "jobs",
    "eval_runs",
}


def test_all_planned_tables_exist():
    assert set(Base.metadata.tables) >= EXPECTED_TABLES


def _evidence_models():
    return [
        mapper.class_
        for mapper in Base.registry.mappers
        if issubclass(mapper.class_, EvidenceMixin)
    ]


def test_every_evidence_table_carries_the_full_tuple():
    models = _evidence_models()
    assert models, "expected retrievable tables to use EvidenceMixin"

    for model in models:
        columns = model.__table__.columns
        assert "document_id" in columns, model.__tablename__
        assert "page_number" in columns, model.__tablename__
        assert "bbox" in columns, model.__tablename__
        # element_id is the row's own primary key.
        assert "id" in columns, model.__tablename__


@pytest.mark.parametrize(
    ("model", "element_type"),
    [
        (Chunk, ElementType.CHUNK),
        (Figure, ElementType.FIGURE),
        (DocumentTable, ElementType.TABLE),
        (Entity, ElementType.ENTITY),
    ],
)
def test_evidence_ref_round_trips(model, element_type):
    row = model(id=uuid.uuid4(), document_id=uuid.uuid4(), page_number=4)
    row.set_bbox(BBox(x0=10, y0=20, x1=110, y1=80))

    ref = row.evidence_ref()
    assert ref.element_type is element_type
    assert ref.element_id == row.id
    assert ref.doc_id == row.document_id
    assert ref.page == 4
    assert ref.bbox is not None
    assert ref.bbox.as_tuple() == (10.0, 20.0, 110.0, 80.0)
    assert ref.is_locatable


def test_citation_is_built_from_an_evidence_ref():
    ref = EvidenceRef(
        doc_id=uuid.uuid4(),
        element_type=ElementType.TABLE,
        element_id=uuid.uuid4(),
        page=7,
        bbox=BBox(x0=0, y0=0, x1=50, y1=25),
    )
    citation = Citation.from_ref(ref, message_id=uuid.uuid4(), quote="84.2", rank=1)
    assert citation.evidence_ref() == ref


def test_embeddings_are_unique_per_element_and_model():
    constraints = {
        tuple(sorted(column.name for column in constraint.columns))
        for constraint in Base.metadata.tables["embeddings"].constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }
    assert ("model_name", "owner_id", "owner_type") in constraints
