# eval/

The measurement harness. Retrieval quality, extraction accuracy and answer
faithfulness are claims; this is where they get numbers.

## Layout

```
eval/
  suites/       question sets and gold labels, versioned with the code
  runners/      one runner per suite; writes an eval_runs row
  results/      run output (gitignored)
```

## Suites planned

| Suite | Measures | Metrics |
|---|---|---|
| `retrieval` | does the right evidence come back | recall@k, nDCG@10, MRR |
| `extraction` | result tuples pulled from tables/text | precision, recall, F1 |
| `grounding` | do citations actually support the answer | citation precision, unsupported-claim rate |
| `figures` | figure/chart understanding | exact-match on chart QA |

Each run records `(suite, git_sha, config, metrics)` in the `eval_runs` table,
so component swaps are compared on the record rather than by impression.
