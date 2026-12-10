.DEFAULT_GOAL := help
COMPOSE := docker compose

.PHONY: help up down logs ps restart rebuild install lint format typecheck test test-web smoke ci migrate migration psql shell-api shell-worker clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

up: ## Start the whole stack and wait for it to be healthy
	$(COMPOSE) up -d --build --wait

down: ## Stop the stack (add ARGS=-v to drop volumes)
	$(COMPOSE) down $(ARGS)

logs: ## Tail logs (SERVICE=api to narrow)
	$(COMPOSE) logs -f $(SERVICE)

ps: ## Show service status
	$(COMPOSE) ps

restart: ## Restart one service (SERVICE=api)
	$(COMPOSE) restart $(SERVICE)

rebuild: ## Rebuild images from scratch
	$(COMPOSE) build --no-cache

install: ## Install the Python packages (editable) on the host
	pip install -e "./packages/core[dev]" -e ./apps/api -e ./apps/worker

lint: ## Ruff lint + format check
	ruff check .
	ruff format --check .

format: ## Apply Ruff formatting and safe fixes
	ruff check --fix .
	ruff format .

typecheck: ## Mypy over all Python source
	mypy packages/core/researchlens_core apps/api/researchlens_api apps/worker/researchlens_worker

test: ## Python tests (DB tests use RL_TEST_DATABASE_URL; they skip without Postgres)
	pytest

smoke: ## End-to-end check against the running stack (make up first)
	python scripts/smoke_e2e.py --api http://localhost:$${RL_API_PORT:-8000}

test-web: ## Web tests
	cd apps/web && npm test

ci: lint typecheck test ## What CI runs for Python

migrate: ## Apply migrations inside the api container
	$(COMPOSE) exec api alembic -c packages/core/alembic.ini upgrade head

migration: ## Autogenerate a migration (M="add x")
	$(COMPOSE) exec api alembic -c packages/core/alembic.ini revision --autogenerate -m "$(M)"

psql: ## Open a psql shell
	$(COMPOSE) exec postgres psql -U researchlens -d researchlens

shell-api: ## Shell into the api container
	$(COMPOSE) exec api bash

shell-worker: ## Shell into the worker container
	$(COMPOSE) exec worker bash

clean: ## Remove caches and build output
	rm -rf .pytest_cache .mypy_cache .ruff_cache apps/web/dist
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
