"""Config-driven registry for the swappable components.

One registry per interface. Implementations register themselves by name; the
app asks for whatever name the config holds, so nothing outside this module
knows which model is in use.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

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
from researchlens_core.config import Settings, get_settings

type Factory[T] = Callable[..., T]


class UnknownImplementationError(KeyError):
    """Config named an implementation that nothing registered."""


class Registry[T]:
    def __init__(self, interface: str) -> None:
        self.interface = interface
        self._factories: dict[str, Factory[T]] = {}

    def register(self, name: str) -> Callable[[Factory[T]], Factory[T]]:
        """Decorator: register a class (or factory callable) under ``name``."""

        def decorator(factory: Factory[T]) -> Factory[T]:
            if name in self._factories:
                raise ValueError(f"{self.interface} implementation {name!r} is already registered")
            self._factories[name] = factory
            return factory

        return decorator

    def create(self, name: str, **kwargs: Any) -> T:
        try:
            factory = self._factories[name]
        except KeyError:
            raise UnknownImplementationError(
                f"unknown {self.interface} implementation {name!r}; "
                f"registered: {', '.join(self.names()) or '<none>'}"
            ) from None
        return factory(**kwargs)

    def names(self) -> list[str]:
        return sorted(self._factories)

    def __contains__(self, name: object) -> bool:
        return name in self._factories


EMBEDDERS: Registry[Embedder] = Registry("embedder")
RERANKERS: Registry[Reranker] = Registry("reranker")
TEXT_CLASSIFIERS: Registry[TextClassifier] = Registry("text_classifier")
IMAGE_CLASSIFIERS: Registry[ImageClassifier] = Registry("image_classifier")
EXTRACTORS: Registry[Extractor] = Registry("extractor")
VLMS: Registry[VisionLanguageModel] = Registry("vlm")
LLMS: Registry[LLM] = Registry("llm")
OCR_ENGINES: Registry[OCREngine] = Registry("ocr")


def build_embedder(settings: Settings | None = None, **kwargs: Any) -> Embedder:
    settings = settings or get_settings()
    kwargs.setdefault("dim", settings.embedding_dim)
    return EMBEDDERS.create(settings.components.embedder, **kwargs)


def build_reranker(settings: Settings | None = None, **kwargs: Any) -> Reranker:
    settings = settings or get_settings()
    return RERANKERS.create(settings.components.reranker, **kwargs)


def build_text_classifier(settings: Settings | None = None, **kwargs: Any) -> TextClassifier:
    settings = settings or get_settings()
    return TEXT_CLASSIFIERS.create(settings.components.text_classifier, **kwargs)


def build_image_classifier(settings: Settings | None = None, **kwargs: Any) -> ImageClassifier:
    settings = settings or get_settings()
    return IMAGE_CLASSIFIERS.create(settings.components.image_classifier, **kwargs)


def build_extractor(settings: Settings | None = None, **kwargs: Any) -> Extractor:
    settings = settings or get_settings()
    return EXTRACTORS.create(settings.components.extractor, **kwargs)


def build_vlm(settings: Settings | None = None, **kwargs: Any) -> VisionLanguageModel:
    settings = settings or get_settings()
    return VLMS.create(settings.components.vlm, **kwargs)


def build_llm(settings: Settings | None = None, **kwargs: Any) -> LLM:
    settings = settings or get_settings()
    return LLMS.create(settings.components.llm, **kwargs)


def build_ocr(settings: Settings | None = None, **kwargs: Any) -> OCREngine:
    settings = settings or get_settings()
    return OCR_ENGINES.create(settings.components.ocr, **kwargs)


def registry_snapshot() -> dict[str, list[str]]:
    """What is available per interface — surfaced by /health for debugging."""
    return {
        registry.interface: registry.names()
        for registry in (
            EMBEDDERS,
            RERANKERS,
            TEXT_CLASSIFIERS,
            IMAGE_CLASSIFIERS,
            EXTRACTORS,
            VLMS,
            LLMS,
            OCR_ENGINES,
        )
    }
