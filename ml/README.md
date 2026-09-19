# ml/

Training, fine-tuning and offline evaluation for the models behind the
swappable components. Nothing here is imported by the services at request
time: `ml/` produces artifacts and a registered implementation in
`packages/core/researchlens_core/components/`, and the app selects it by name
through `RL_COMPONENTS__*`.

## Layout

```
ml/
  datasets/     dataset builders and label schemas
  training/     training entry points, one per component
  artifacts/    checkpoints and exported weights (gitignored)
  notebooks/    exploration; nothing here is a dependency
```

## The rule

A model earns its place by beating the baseline in `eval/` on the recorded
suite, not by being newer. The baselines to beat are the builtins:

| Component | Baseline | What a trained model must beat |
|---|---|---|
| `embedder` | `hash` | retrieval recall@k |
| `reranker` | `lexical` | nDCG@10 after rerank |
| `text_classifier` | `heuristic` | macro-F1 over section labels |
| `image_classifier` | `stub` | macro-F1 over figure kinds |
| `extractor` | `regex` | precision/recall on result tuples |

Every run is written to `eval_runs` with its git sha and config, so a claimed
improvement is reproducible.
