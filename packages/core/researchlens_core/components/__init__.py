"""Swappable component interfaces, their registry, and baseline implementations.

Importing this package registers the builtins, so ``build_llm()`` and friends
work anywhere in the app without the caller knowing what is installed.
"""

from researchlens_core.components import builtins as _builtins  # noqa: F401  (registration)
from researchlens_core.components.protocols import (
    LLM,
    Embedder,
    Extractor,
    ImageClassifier,
    OCREngine,
    Reranker,
    TextClassifier,
    VisionLanguageModel,
)
from researchlens_core.components.registry import (
    EMBEDDERS,
    EXTRACTORS,
    IMAGE_CLASSIFIERS,
    LLMS,
    OCR_ENGINES,
    RERANKERS,
    TEXT_CLASSIFIERS,
    VLMS,
    Registry,
    UnknownImplementationError,
    build_embedder,
    build_extractor,
    build_image_classifier,
    build_llm,
    build_ocr,
    build_reranker,
    build_text_classifier,
    build_vlm,
    registry_snapshot,
)

__all__ = [
    "EMBEDDERS",
    "EXTRACTORS",
    "IMAGE_CLASSIFIERS",
    "LLM",
    "LLMS",
    "OCR_ENGINES",
    "RERANKERS",
    "TEXT_CLASSIFIERS",
    "VLMS",
    "Embedder",
    "Extractor",
    "ImageClassifier",
    "OCREngine",
    "Registry",
    "Reranker",
    "TextClassifier",
    "UnknownImplementationError",
    "VisionLanguageModel",
    "build_embedder",
    "build_extractor",
    "build_image_classifier",
    "build_llm",
    "build_ocr",
    "build_reranker",
    "build_text_classifier",
    "build_vlm",
    "registry_snapshot",
]
