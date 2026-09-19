"""The registry is the contract that makes components swappable — test it as one."""

import uuid

import pytest
from researchlens_core.components import (
    EMBEDDERS,
    LLMS,
    Embedder,
    Registry,
    UnknownImplementationError,
    build_embedder,
    build_extractor,
    build_llm,
    build_reranker,
    build_text_classifier,
    registry_snapshot,
)
from researchlens_core.components.types import Message
from researchlens_core.config import Settings
from researchlens_core.evidence import ElementType, EvidenceRef, RetrievedItem


def _item(text: str, score: float = 0.0) -> RetrievedItem:
    return RetrievedItem(
        ref=EvidenceRef(
            doc_id=uuid.uuid4(), element_type=ElementType.CHUNK, element_id=uuid.uuid4()
        ),
        text=text,
        score=score,
    )


def test_every_interface_has_at_least_one_implementation():
    for interface, names in registry_snapshot().items():
        assert names, f"no implementation registered for {interface}"


def test_builtin_embedder_satisfies_the_protocol():
    assert isinstance(build_embedder(Settings()), Embedder)


def test_unknown_implementation_names_what_is_available():
    settings = Settings(components={"embedder": "does-not-exist"})
    with pytest.raises(UnknownImplementationError) as excinfo:
        build_embedder(settings)
    assert "hash" in str(excinfo.value)


def test_duplicate_registration_is_rejected():
    registry: Registry[object] = Registry("test")
    registry.register("dup")(object)
    with pytest.raises(ValueError):
        registry.register("dup")(object)


def test_config_selects_the_implementation():
    settings = Settings(components={"llm": "echo"})
    llm = build_llm(settings)
    assert llm.name == "echo"
    assert "echo" in LLMS.names()


def test_hash_embedder_is_deterministic_and_normalized():
    embedder = EMBEDDERS.create("hash", dim=64)
    first, second = embedder.embed_texts(["retrieval augmented generation"] * 2)
    assert first == second
    assert len(first) == 64
    assert sum(v * v for v in first) == pytest.approx(1.0)


def test_embedding_dim_flows_from_settings():
    embedder = build_embedder(Settings(embedding_dim=128))
    assert embedder.dim == 128
    assert len(embedder.embed_texts(["x"])[0]) == 128


def test_lexical_reranker_puts_the_matching_item_first():
    reranker = build_reranker(Settings(components={"reranker": "lexical"}))
    items = [_item("unrelated boilerplate"), _item("vision transformers on ImageNet")]
    ranked = reranker.rerank("imagenet vision transformers", items)
    assert ranked[0].text == "vision transformers on ImageNet"
    assert ranked[0].rank == 1


def test_identity_reranker_orders_by_first_stage_score():
    reranker = build_reranker(Settings())
    ranked = reranker.rerank("q", [_item("a", 0.1), _item("b", 0.9)])
    assert [item.text for item in ranked] == ["b", "a"]


def test_regex_extractor_finds_dataset_and_metric():
    extractor = build_extractor(Settings())
    result = extractor.extract("On ImageNet our model reaches 84.2% accuracy.")

    datasets = [e.name for e in result.entities if e.type == "dataset"]
    assert datasets == ["ImageNet"]

    assert len(result.results) == 1
    metric = result.results[0]
    assert metric.metric_name == "accuracy"
    assert metric.metric_value == pytest.approx(84.2)
    assert metric.dataset == "ImageNet"
    assert metric.units == "%"


def test_regex_extractor_reads_both_metric_orderings():
    extractor = build_extractor(Settings())
    values = {
        (r.metric_name, r.metric_value)
        for r in extractor.extract(
            "We report an accuracy of 91.3 on SQuAD 2.0 and BLEU 34.1."
        ).results
    }
    # "accuracy of 91.3" reads forwards, "BLEU 34.1" backwards, and the 2.0 of
    # "SQuAD 2.0" is not a score.
    assert values == {("accuracy", 91.3), ("bleu", 34.1)}


def test_regex_extractor_ignores_numbers_inside_dataset_names():
    extractor = build_extractor(Settings())
    results = extractor.extract("CIFAR-10 top-1 accuracy is 97.8%").results
    assert [(r.metric_name, r.metric_value) for r in results] == [("accuracy", 97.8)]


def test_regex_extractor_reports_a_claim_once():
    extractor = build_extractor(Settings())
    assert len(extractor.extract("accuracy of 84.2").results) == 1


def test_heuristic_classifier_returns_a_known_label():
    classifier = build_text_classifier(Settings())
    classification = classifier.classify(["Abstract — we present a new method."])[0]
    assert classification.label in classifier.labels


def test_echo_llm_replies_to_the_last_user_turn():
    response = build_llm(Settings()).complete(
        [Message(role="user", content="hello"), Message(role="assistant", content="hi")]
    )
    assert response.text == "[echo] hello"
