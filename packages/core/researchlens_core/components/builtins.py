"""Baseline implementations of every component interface.

They are deterministic, dependency-free and fast, which makes them the default
in tests and CI: the whole pipeline runs end to end with no model weights and
no network. Real models (sentence-transformers, a cross-encoder, a trained
classifier, Claude) register alongside these under different names and are
selected with ``RL_COMPONENTS__*``.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from typing import Any

from researchlens_core.components.registry import (
    EMBEDDERS,
    EXTRACTORS,
    IMAGE_CLASSIFIERS,
    LLMS,
    OCR_ENGINES,
    RERANKERS,
    TEXT_CLASSIFIERS,
    VLMS,
)
from researchlens_core.components.types import (
    Classification,
    EntityDraft,
    EntityType,
    ExperimentResultDraft,
    ExtractionResult,
    LLMResponse,
    Message,
    OCRSpan,
    Usage,
    Vector,
)
from researchlens_core.evidence import RetrievedItem

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _l2_normalize(vec: list[float]) -> Vector:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0.0:
        return vec
    return [v / norm for v in vec]


@EMBEDDERS.register("hash")
class HashEmbedder:
    """Hashing-trick bag of words. Cheap, deterministic, no weights.

    Good enough to exercise the vector path end to end; it has no semantics,
    so it is a floor for retrieval quality, not a target.
    """

    def __init__(self, dim: int = 768) -> None:
        self.name = "hash"
        self.dim = dim

    def _embed_tokens(self, tokens: Sequence[str]) -> Vector:
        vec = [0.0] * self.dim
        for token in tokens:
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[index] += sign
        return _l2_normalize(vec)

    def embed_texts(self, texts: Sequence[str]) -> list[Vector]:
        return [self._embed_tokens(_tokenize(text)) for text in texts]

    def embed_images(self, images: Sequence[bytes]) -> list[Vector]:
        # No pixels are read: bytes are hashed so the same image maps to the
        # same vector. Replaced by a real image tower (e.g. SigLIP/CLIP).
        out: list[Vector] = []
        for image in images:
            digest = hashlib.blake2b(image, digest_size=32).digest()
            vec = [0.0] * self.dim
            for i, byte in enumerate(digest):
                vec[(i * 7 + byte) % self.dim] += (byte / 255.0) - 0.5
            out.append(_l2_normalize(vec))
        return out


@RERANKERS.register("identity")
class IdentityReranker:
    """Keeps first-stage order. The no-op baseline a cross-encoder must beat."""

    def __init__(self) -> None:
        self.name = "identity"

    def rerank(
        self, query: str, items: Sequence[RetrievedItem], top_k: int | None = None
    ) -> list[RetrievedItem]:
        ranked = sorted(items, key=lambda item: item.score, reverse=True)
        ranked = ranked if top_k is None else ranked[:top_k]
        return [item.model_copy(update={"rank": i + 1}) for i, item in enumerate(ranked)]


@RERANKERS.register("lexical")
class LexicalOverlapReranker:
    """Scores by query-term overlap — a real (if weak) baseline for eval."""

    def __init__(self) -> None:
        self.name = "lexical"

    def rerank(
        self, query: str, items: Sequence[RetrievedItem], top_k: int | None = None
    ) -> list[RetrievedItem]:
        query_terms = set(_tokenize(query))
        scored: list[RetrievedItem] = []
        for item in items:
            terms = set(_tokenize(item.text or ""))
            overlap = len(query_terms & terms) / len(query_terms) if query_terms else 0.0
            scored.append(item.model_copy(update={"score": overlap, "retriever": self.name}))
        scored.sort(key=lambda item: item.score, reverse=True)
        scored = scored if top_k is None else scored[:top_k]
        return [item.model_copy(update={"rank": i + 1}) for i, item in enumerate(scored)]


_SECTION_CUES: dict[str, tuple[str, ...]] = {
    "abstract": ("abstract",),
    "introduction": ("introduction", "motivation"),
    "related_work": ("related work", "prior work", "background"),
    "method": ("method", "approach", "architecture", "we propose", "algorithm"),
    "experiment": ("experimental setup", "we train", "hyperparameter", "dataset", "baseline"),
    "results": ("results", "outperforms", "accuracy", "f1", "bleu", "table"),
    "conclusion": ("conclusion", "future work"),
    "references": ("references", "bibliography", "et al.,"),
    "caption": ("figure", "fig.", "table"),
}


@TEXT_CLASSIFIERS.register("heuristic")
class HeuristicTextClassifier:
    """Keyword-cue section classifier — the baseline the trained model replaces."""

    def __init__(self) -> None:
        self.name = "heuristic"
        self.labels: Sequence[str] = (*_SECTION_CUES.keys(), "other")

    def classify(self, texts: Sequence[str]) -> list[Classification]:
        out: list[Classification] = []
        for text in texts:
            lowered = text.lower()
            scores = {
                label: sum(cue in lowered for cue in cues) / len(cues)
                for label, cues in _SECTION_CUES.items()
            }
            label, score = max(scores.items(), key=lambda kv: kv[1])
            if score == 0.0:
                label = "other"
                score = 1.0
            out.append(Classification(label=label, score=min(score, 1.0), scores=scores))
        return out


@IMAGE_CLASSIFIERS.register("stub")
class StubImageClassifier:
    """Always ``unknown``. Placeholder for the figure-type CNN/ViT."""

    def __init__(self) -> None:
        self.name = "stub"
        self.labels: Sequence[str] = (
            "chart",
            "diagram",
            "table_image",
            "photo",
            "equation",
            "unknown",
        )

    def classify(self, images: Sequence[bytes]) -> list[Classification]:
        return [Classification(label="unknown", score=0.0) for _ in images]


_METRIC_NAMES = r"accuracy|acc|f1|bleu|rouge(?:-[12l])?|em|map|mrr|ndcg|auc|psnr|wer|perplexity|ppl"
# Papers write it both ways: "accuracy of 84.2%" and "84.2% accuracy".
_METRIC_RES = (
    re.compile(
        rf"(?P<metric>{_METRIC_NAMES})\s*(?:score\s*)?(?:of|is|=|:)?\s*"
        r"(?P<value>\d{1,3}(?:\.\d+)?)\s*(?P<unit>%)?",
        re.IGNORECASE,
    ),
    # Value first: the metric must be adjacent (bar a "top-1"-style qualifier),
    # or "SQuAD 2.0 and BLEU 34.1" would read 2.0 as a BLEU score.
    re.compile(
        r"(?<![\w.-])(?P<value>\d{1,3}(?:\.\d+)?)\s*(?P<unit>%)?\s*"
        rf"(?:top-\d\s+)?(?P<metric>{_METRIC_NAMES})\b",
        re.IGNORECASE,
    ),
)
_DATASET_RE = re.compile(
    r"\b(ImageNet|CIFAR-?100|CIFAR-?10|MNIST|COCO|SQuAD(?:\s*2\.0)?|GLUE|SuperGLUE|MMLU|"
    r"WikiText-?103|LibriSpeech|Cityscapes|PubMedQA|HotpotQA|MS\s?MARCO)\b",
    re.IGNORECASE,
)


@EXTRACTORS.register("regex")
class RegexExtractor:
    """Pattern-based entity/result extraction.

    Recall is low by construction — it exists so the extraction path, storage
    and eval harness are exercised before a trained extractor lands.
    """

    def __init__(self) -> None:
        self.name = "regex"

    def extract(self, text: str, *, context: dict[str, Any] | None = None) -> ExtractionResult:
        entities: list[EntityDraft] = []
        results: list[ExperimentResultDraft] = []

        seen: set[str] = set()
        for match in _DATASET_RE.finditer(text):
            name = match.group(0)
            key = name.lower().replace("-", "").replace(" ", "")
            if key in seen:
                continue
            seen.add(key)
            entities.append(
                EntityDraft(
                    type=EntityType.DATASET,
                    name=name,
                    normalized_name=key,
                    confidence=0.6,
                    char_span=(match.start(), match.end()),
                )
            )

        matches = sorted(
            (match for pattern in _METRIC_RES for match in pattern.finditer(text)),
            key=lambda m: m.start(),
        )
        reported: set[tuple[str, float]] = set()
        for match in matches:
            metric = match.group("metric").lower()
            value = float(match.group("value"))
            unit = match.group("unit")
            # Both orderings can match the same claim; report it once.
            if (metric, value) in reported:
                continue
            reported.add((metric, value))
            # A nearby dataset mention is the best guess at what was measured.
            nearby = (
                e.name
                for e in entities
                if e.type is EntityType.DATASET
                and e.char_span
                and abs(e.char_span[0] - match.start()) < 200
            )
            dataset = next(nearby, None)
            results.append(
                ExperimentResultDraft(
                    metric_name=metric,
                    metric_value=value,
                    dataset=dataset,
                    units=unit,
                    confidence=0.5,
                    char_span=(match.start(), match.end()),
                )
            )
            entities.append(
                EntityDraft(
                    type=EntityType.METRIC,
                    name=metric,
                    normalized_name=metric,
                    confidence=0.6,
                    char_span=(match.start("metric"), match.end("metric")),
                )
            )

        return ExtractionResult(entities=entities, results=results)


@VLMS.register("stub")
class StubVisionLanguageModel:
    """Describes an image by its size/hash. Placeholder for a real VLM."""

    def __init__(self) -> None:
        self.name = "stub"

    def describe(self, image: bytes, *, prompt: str | None = None) -> str:
        digest = hashlib.blake2b(image, digest_size=4).hexdigest()
        return f"[stub-vlm] image of {len(image)} bytes (sha={digest})"

    def answer(self, images: Sequence[bytes], question: str) -> str:
        return f"[stub-vlm] cannot answer {question!r} over {len(images)} image(s)"


@LLMS.register("echo")
class EchoLLM:
    """Echoes the last user turn. Deterministic stand-in for tests and CI."""

    def __init__(self) -> None:
        self.name = "echo"

    def complete(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[dict[str, Any]] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> LLMResponse:
        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        text = f"[echo] {last_user}"[:max_tokens]
        return LLMResponse(
            text=text,
            usage=Usage(
                input_tokens=sum(len(m.content.split()) for m in messages),
                output_tokens=len(text.split()),
            ),
            model="echo",
            stop_reason="end_turn",
        )


@OCR_ENGINES.register("stub")
class StubOCREngine:
    """Recognizes nothing. Placeholder for Tesseract/PaddleOCR/a VLM reader."""

    def __init__(self) -> None:
        self.name = "stub"

    def recognize(self, image: bytes) -> list[OCRSpan]:
        return []
