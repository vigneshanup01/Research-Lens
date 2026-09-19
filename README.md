# ResearchLens

Multimodal AI research agent that turns a pile of papers into an interactive,
searchable knowledge base.

Upload papers; ResearchLens reads the **text, tables, figures and charts**,
classifies and extracts what matters, and answers questions with citations that
point at the exact page region the answer came from.

```
PDFs → multimodal understanding → ML-powered retrieval → research agent → evidence-backed insights
```

## Quickstart

```bash
docker compose up -d --wait
```

| Service | URL |
|---|---|
| Web | http://localhost:5173 |
| API | http://localhost:8000 · [docs](http://localhost:8000/docs) |
| Liveness | http://localhost:8000/health |
| Readiness | http://localhost:8000/health/ready |
| MinIO console | http://localhost:9001 (`researchlens` / `researchlens`) |

No `.env` is needed — compose supplies working defaults. Copy `.env.example`
to `.env` for secrets or overrides; it is read automatically if present.

**If a port is already taken** by another project, override the host port and
leave everything else alone (the ports inside the compose network never move):

```bash
RL_API_PORT=18000 RL_POSTGRES_PORT=15432 RL_REDIS_PORT=16379 docker compose up -d --wait
```

**If `pgvector/pgvector:pg16` will not pull** (some networks drop its large
Debian layers), build pgvector on the alpine Postgres image instead:

```bash
docker compose -f docker-compose.yml -f docker-compose.pgvector-build.yml up -d --wait
```

## Layout

```
apps/
  web/            React + Vite + TypeScript + Tailwind
  api/            FastAPI  (HTTP, evidence-backed answers)
  worker/         Celery   (ingest, parse, classify, extract, embed)
packages/
  core/           config, logging, evidence model, schema, component registry
  core/migrations Alembic
ml/               training and offline evaluation
eval/             measurement harness for retrieval, extraction, grounding
infra/docker/     images for the Python services and the web dev server
```

`packages/core` is the only thing both services share; `apps/api` and
`apps/worker` do not import each other.

## Two ideas hold the system together

### 1. The evidence model

Every retrievable item carries the same tuple:

```
(doc_id, page, bbox, element_type, element_id)
```

It is defined once in [`evidence.py`](packages/core/researchlens_core/evidence.py)
and mixed into every table that can be retrieved
([`EvidenceMixin`](packages/core/researchlens_core/db/base.py)), so a chunk, a
figure, a table cell and an extracted result all cite the same way, and any
answer can be traced back to a highlighted region of a page. Citations persist
that tuple flat rather than as a foreign key, so they survive re-parsing.

Coordinates are PDF points from the page's top-left, matching the geometry
stored on `pages` — one convention, so the viewer never has to guess.

### 2. Swappable components

Eight interfaces are declared as Python `Protocol`s and resolved from a
registry by config. Application code never names a model:

| Interface | Config key | Phase 0 baseline | Replaced by |
|---|---|---|---|
| `Embedder` | `RL_COMPONENTS__EMBEDDER` | `hash` | sentence-transformers, multimodal towers |
| `Reranker` | `RL_COMPONENTS__RERANKER` | `identity`, `lexical` | cross-encoder |
| `TextClassifier` | `RL_COMPONENTS__TEXT_CLASSIFIER` | `heuristic` | fine-tuned section classifier |
| `ImageClassifier` | `RL_COMPONENTS__IMAGE_CLASSIFIER` | `stub` | figure-type CNN/ViT |
| `Extractor` | `RL_COMPONENTS__EXTRACTOR` | `regex` | trained result extractor |
| `VisionLanguageModel` | `RL_COMPONENTS__VLM` | `stub` | Claude / a served VLM |
| `LLM` | `RL_COMPONENTS__LLM` | `echo` | Claude |
| `OCREngine` | `RL_COMPONENTS__OCR` | `stub` | Tesseract / PaddleOCR |

Adding an implementation is a class plus a `@LLMS.register("anthropic")`
decorator; choosing it is one environment variable. The baselines are
deterministic and dependency-free, which is what lets CI run the whole pipeline
with no weights and no network — and gives `eval/` a floor that a trained model
has to beat on the record.

`GET /health/ready` reports which implementation is live for each slot.

## Schema

16 tables, in pipeline order:

- **People** — `users`, `workspaces`
- **Documents** — `documents`, `pages`, `sections`, `chunks`, `figures`, `tables`
- **Knowledge** — `entities`, `experiment_results`
- **Retrieval** — `embeddings` (pgvector, HNSW/cosine, polymorphic over element type)
- **Answers** — `conversations`, `messages`, `citations`
- **Operations** — `jobs`, `eval_runs`

See [`models.py`](packages/core/researchlens_core/db/models.py). One vector
index holds chunks, figures, tables and pages together — that is what makes
retrieval multimodal rather than text-with-pictures-attached.

## Development

```bash
make up            # start everything, wait for healthy
make logs SERVICE=api
make ci            # ruff + mypy + pytest
make test-web      # vitest
make migration M="add x"   # autogenerate a migration
make migrate               # apply migrations
make psql
make down ARGS=-v  # stop and drop volumes
```

Without `make`:

```bash
pip install -e "./packages/core[dev]" -e ./apps/api -e ./apps/worker
ruff check . && mypy packages/core/researchlens_core apps/api/researchlens_api apps/worker/researchlens_worker && pytest
cd apps/web && npm install && npm run lint && npm run typecheck && npm test
```

Logs are structured JSON (structlog). An inbound `X-Request-ID` is honoured,
generated when absent, echoed back, and stamped on every log line the request
produces — including the Celery tasks it triggers.

## CI

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs four jobs:

- **python** — ruff lint + format check, mypy (strict), pytest
- **web** — eslint, tsc, vitest, vite build
- **migrations** — `upgrade head`, then `alembic check` (fails if a model
  change was never migrated), then `downgrade base`
- **stack** — `docker compose up --wait`, asserts `/health` and
  `/health/ready`, and round-trips a task through the worker

## Status

Phase 0 (foundations) — the stack runs with one command, migrations apply, the
component registry is wired, and the evidence model is fixed. Ingestion,
retrieval and the agent come next.
