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

Open the web app, create an account, make a workspace and drop in a PDF; the
library shows it moving through the pipeline until it is indexed.
`make smoke` does the same from the command line.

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

## Platform core

### Auth

Email + password (Argon2id). Sign-in returns a 15-minute **access token**
(JWT, sent as `Authorization: Bearer`, held in memory by the web app) and sets
a **refresh token** in an httpOnly, `SameSite=Lax` cookie scoped to `/auth`.
Each refresh rotates the cookie; presenting an already-rotated token (outside a
10-second grace window for two tabs racing) is treated as theft and revokes all
of the user's sessions. `RL_JWT_SECRET` must be set in prod — the app refuses
to start with the development default.

### Workspaces and isolation

Membership (`owner` / `editor` / `viewer`) is the only path to a workspace's
contents. Isolation is enforced in the repository layer
([`repositories/`](packages/core/researchlens_core/repositories/)), not in
route handlers: document queries require a `WorkspaceScope`, and a scope can
only be issued by `WorkspaceRepository.resolve_scope` after the membership
check. Another tenant's ids — and nonexistent ones — both answer 404, so
responses never confirm that someone else's data exists.

### Uploads

`POST /workspaces/{id}/documents` (multipart). Checked in order: declared type,
size (refused at the ASGI layer before the body is read when `Content-Length`
is too big), PDF magic bytes, SHA-256 dedupe within the workspace (a repeat
returns the existing document with `200` and `duplicate: true`), then page
count. The file streams to S3/MinIO as a multipart upload.
Limits: `RL_UPLOAD_MAX_BYTES` (50 MB), `RL_UPLOAD_MAX_PAGES` (500).

### The pipeline

```
uploaded → parsing → classifying → extracting → embedding → indexed
                 ╰─────────────┴─────────────┴────────────┴──→ failed
```

Each stage is a Celery task and a row in `jobs`
([`pipeline.py`](apps/worker/researchlens_worker/pipeline.py)). A task first
**claims** its job row under a row lock: a stage already done is skipped, one
held by another task is left alone, so duplicate or redelivered messages are
no-ops. The stage's effects and its "succeeded" flag commit in one
transaction. Failures retry with exponential backoff
(`RL_PIPELINE_MAX_RETRIES`); after the last attempt — or immediately, for a
permanent error like an unreadable PDF — the job and document are marked
failed with the reason. `POST …/documents/{id}/retry` resumes from the failed
stage. Parsing opens the stored PDF and records its page count; the other
three stages are placeholders until their components land.

Progress is shown by polling: the library refreshes every 2 s while anything
is still processing, and stops when everything settles.

## Schema

18 tables, in pipeline order:

- **People** — `users`, `refresh_tokens`, `workspaces`, `workspace_members`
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
produces — including every pipeline stage an upload triggers, so one upload
can be followed from the HTTP request through the worker.

### Tests and the database

Auth, isolation and pipeline tests run against a real Postgres — the guarantees
are SQL guarantees. They use the database named by `RL_TEST_DATABASE_URL`
(default `…@localhost:5432/researchlens_test`), create and migrate it on first
use, and start every test from empty tables. Without a reachable Postgres they
skip locally; CI sets `RL_TEST_REQUIRE_DB=1` so they fail instead.

```bash
docker compose up -d --wait postgres
RL_TEST_DATABASE_URL=postgresql+psycopg://researchlens:researchlens@localhost:5432/researchlens_test pytest
```

## CI

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs four jobs:

- **python** — ruff lint + format check, mypy (strict), pytest against a
  Postgres service (DB tests may not skip)
- **web** — eslint, tsc, vitest, vite build
- **migrations** — `upgrade head`, then `alembic check` (fails if a model
  change was never migrated), then `downgrade base`
- **stack** — `docker compose up --wait`, asserts `/health` and
  `/health/ready`, round-trips a task through the worker, then runs
  [`scripts/smoke_e2e.py`](scripts/smoke_e2e.py): sign up, upload a PDF, wait
  for `indexed`, and check a second user cannot see it

## Status

- **Phase 0 (foundations)** — the stack runs with one command, migrations
  apply, the component registry is wired, and the evidence model is fixed.
- **Phase 1 (platform core)** — accounts, workspaces with membership and
  enforced isolation, validated and deduplicated uploads, and a stage-based
  pipeline with retries, idempotency and per-stage status, visible in the UI.

Real parsing, classification, extraction and embedding come next.
