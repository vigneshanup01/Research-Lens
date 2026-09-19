"""The eight swappable component interfaces.

Application code depends only on these Protocols; implementations are picked
from the registry by config (``RL_COMPONENTS__*``). Replacing a hashing
embedder with a served model, or a stub VLM with Claude, is a config change
plus one new class — never an edit to the pipeline or the API.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable

from researchlens_core.components.types import (
    Classification,
    ExtractionResult,
    LLMResponse,
    Message,
    OCRSpan,
    Vector,
)
from researchlens_core.evidence import RetrievedItem


@runtime_checkable
class Embedder(Protocol):
    """Turns text (and page/figure images) into vectors in one shared space."""

    name: str
    dim: int

    def embed_texts(self, texts: Sequence[str]) -> list[Vector]: ...

    def embed_images(self, images: Sequence[bytes]) -> list[Vector]: ...


@runtime_checkable
class Reranker(Protocol):
    """Re-scores candidate evidence against the query after first-stage recall."""

    name: str

    def rerank(
        self, query: str, items: Sequence[RetrievedItem], top_k: int | None = None
    ) -> list[RetrievedItem]: ...


@runtime_checkable
class TextClassifier(Protocol):
    """Labels text blocks (abstract, method, results, caption, reference, ...)."""

    name: str
    labels: Sequence[str]

    def classify(self, texts: Sequence[str]) -> list[Classification]: ...


@runtime_checkable
class ImageClassifier(Protocol):
    """Labels page images (chart, diagram, table image, photo, equation, ...)."""

    name: str
    labels: Sequence[str]

    def classify(self, images: Sequence[bytes]) -> list[Classification]: ...


@runtime_checkable
class Extractor(Protocol):
    """Pulls research entities and experimental results out of text."""

    name: str

    def extract(self, text: str, *, context: dict[str, Any] | None = None) -> ExtractionResult: ...


@runtime_checkable
class VisionLanguageModel(Protocol):
    """Reads figures and charts: descriptions, and questions about an image."""

    name: str

    def describe(self, image: bytes, *, prompt: str | None = None) -> str: ...

    def answer(self, images: Sequence[bytes], question: str) -> str: ...


@runtime_checkable
class LLM(Protocol):
    """Text generation and tool calling for the research agent."""

    name: str

    def complete(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[dict[str, Any]] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> LLMResponse: ...


@runtime_checkable
class OCREngine(Protocol):
    """Recovers text, with boxes, from scanned pages and rasterized figures."""

    name: str

    def recognize(self, image: bytes) -> list[OCRSpan]: ...
