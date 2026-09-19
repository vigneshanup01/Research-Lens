import uuid

import pytest
from pydantic import ValidationError
from researchlens_core.evidence import BBox, ElementType, EvidenceRef


def test_bbox_rejects_inverted_coordinates():
    with pytest.raises(ValidationError):
        BBox(x0=10, y0=0, x1=5, y1=10)


def test_bbox_geometry():
    box = BBox(x0=0, y0=0, x1=10, y1=20)
    assert (box.width, box.height, box.area) == (10, 20, 200)


def test_bbox_iou_of_disjoint_boxes_is_zero():
    a = BBox(x0=0, y0=0, x1=10, y1=10)
    b = BBox(x0=20, y0=20, x1=30, y1=30)
    assert a.intersection(b) is None
    assert a.iou(b) == 0.0


def test_bbox_iou_of_identical_boxes_is_one():
    a = BBox(x0=0, y0=0, x1=10, y1=10)
    assert a.iou(a) == pytest.approx(1.0)


def test_bbox_union_covers_both():
    a = BBox(x0=0, y0=0, x1=10, y1=10)
    b = BBox(x0=5, y0=5, x1=20, y1=15)
    assert a.union(b).as_tuple() == (0.0, 0.0, 20.0, 15.0)


def test_evidence_ref_is_locatable_only_with_page_and_bbox():
    ref = EvidenceRef(
        doc_id=uuid.uuid4(),
        element_type=ElementType.FIGURE,
        element_id=uuid.uuid4(),
        page=3,
        bbox=BBox(x0=0, y0=0, x1=100, y1=50),
    )
    assert ref.is_locatable

    unlocated = ref.model_copy(update={"bbox": None})
    assert not unlocated.is_locatable


def test_page_numbers_are_one_based():
    with pytest.raises(ValidationError):
        EvidenceRef(
            doc_id=uuid.uuid4(),
            element_type=ElementType.CHUNK,
            element_id=uuid.uuid4(),
            page=0,
        )
