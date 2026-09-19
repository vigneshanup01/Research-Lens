"""The evidence model.

Every retrievable item in ResearchLens — a text chunk, a figure, a table cell,
an extracted result — must be able to point back at exactly where it came
from: ``(doc_id, page, bbox, element_type, element_id)``. Retrieval, the agent
and the UI all speak this one shape, so an answer can always be traced to a
region of a page.

Coordinates are in PDF points (72/inch) with the origin at the page's top-left,
matching the ``pages.width``/``pages.height`` recorded at ingest. Keeping one
convention here means the viewer never has to guess.
"""

from __future__ import annotations

import uuid
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ElementType(StrEnum):
    """What kind of page element a piece of evidence refers to."""

    PAGE = "page"
    SECTION = "section"
    CHUNK = "chunk"
    FIGURE = "figure"
    TABLE = "table"
    CAPTION = "caption"
    EQUATION = "equation"
    EXPERIMENT_RESULT = "experiment_result"
    ENTITY = "entity"


class BBox(BaseModel):
    """Axis-aligned box on a page, in PDF points from the top-left."""

    model_config = ConfigDict(frozen=True)

    x0: float
    y0: float
    x1: float
    y1: float

    @model_validator(mode="after")
    def _ordered(self) -> BBox:
        if self.x1 < self.x0 or self.y1 < self.y0:
            raise ValueError("bbox requires x0 <= x1 and y0 <= y1")
        return self

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def area(self) -> float:
        return self.width * self.height

    def union(self, other: BBox) -> BBox:
        return BBox(
            x0=min(self.x0, other.x0),
            y0=min(self.y0, other.y0),
            x1=max(self.x1, other.x1),
            y1=max(self.y1, other.y1),
        )

    def intersection(self, other: BBox) -> BBox | None:
        x0, y0 = max(self.x0, other.x0), max(self.y0, other.y0)
        x1, y1 = min(self.x1, other.x1), min(self.y1, other.y1)
        if x1 < x0 or y1 < y0:
            return None
        return BBox(x0=x0, y0=y0, x1=x1, y1=y1)

    def iou(self, other: BBox) -> float:
        inter = self.intersection(other)
        if inter is None:
            return 0.0
        union = self.area + other.area - inter.area
        return inter.area / union if union > 0 else 0.0

    def as_tuple(self) -> tuple[float, float, float, float]:
        return (self.x0, self.y0, self.x1, self.y1)


class EvidenceRef(BaseModel):
    """A pointer to a region of a document. The unit of citation."""

    model_config = ConfigDict(frozen=True)

    doc_id: uuid.UUID
    element_type: ElementType
    element_id: uuid.UUID
    page: int | None = Field(default=None, ge=1, description="1-based page number")
    bbox: BBox | None = None

    @property
    def is_locatable(self) -> bool:
        """True when the UI can highlight this on a rendered page."""
        return self.page is not None and self.bbox is not None


class RetrievedItem(BaseModel):
    """An evidence pointer plus the payload retrieval scored it on."""

    ref: EvidenceRef
    text: str | None = None
    image_key: str | None = None
    score: float = 0.0
    retriever: str | None = None
    rank: int | None = None
