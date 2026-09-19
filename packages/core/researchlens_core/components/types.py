"""Data shapes exchanged across component boundaries.

These are deliberately plain: an implementation swap must not ripple into the
callers, so nothing here mentions a model, a provider or a vendor SDK.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from researchlens_core.evidence import BBox

Vector = list[float]


class Classification(BaseModel):
    """One label decision, with the full distribution kept for thresholding."""

    label: str
    score: float = Field(ge=0.0, le=1.0)
    scores: dict[str, float] = Field(default_factory=dict)


class EntityType(StrEnum):
    DATASET = "dataset"
    METRIC = "metric"
    METHOD = "method"
    MODEL = "model"
    TASK = "task"
    ORGANIZATION = "organization"
    OTHER = "other"


class EntityDraft(BaseModel):
    """A candidate research entity, before it is persisted and de-duplicated."""

    type: EntityType
    name: str
    normalized_name: str | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    char_span: tuple[int, int] | None = None


class ExperimentResultDraft(BaseModel):
    """A candidate (model, dataset, metric, value) tuple pulled from a paper."""

    metric_name: str
    metric_value: float
    dataset: str | None = None
    task: str | None = None
    method: str | None = None
    split: str | None = None
    units: str | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    char_span: tuple[int, int] | None = None


class ExtractionResult(BaseModel):
    entities: list[EntityDraft] = Field(default_factory=list)
    results: list[ExperimentResultDraft] = Field(default_factory=list)


class OCRSpan(BaseModel):
    text: str
    bbox: BBox
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class Message(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    name: str | None = None
    tool_call_id: str | None = None


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0


class LLMResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    model: str | None = None
    stop_reason: str | None = None
