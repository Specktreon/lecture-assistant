# Developer commands. Run `make help` for the list.
# Needs: bash, make, uv, pnpm, docker (with compose), supabase CLI. See README.md.

SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

API_DIR  := apps/api
COMPOSE  := docker compose -f infra/docker-compose.yml
SUPABASE := supabase --workdir infra
UV       := uv --directory $(API_DIR)

export NEXT_TELEMETRY_DISABLED := 1

.PHONY: help install dev stop logs test test-api test-web lint lint-api lint-web \
        format typecheck typecheck-api typecheck-web migrate gen-client seed-admin

help: ## List commands
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

.env:
	cp .env.example .env
	@echo "Created .env from .env.example"

install: .env ## Install Python and JS dependencies and git hooks
	$(UV) sync --locked
	pnpm install --frozen-lockfile
	@if [ -d .git ]; then uvx pre-commit install; fi

dev: install ## Start Supabase, Redis, api, ingest, worker and the web app
	infra/supabase/gen-signing-key.sh
	$(SUPABASE) start
	$(MAKE) migrate
	$(COMPOSE) up --build --detach --wait
	@echo "api http://localhost:8000/docs  ingest http://localhost:8001/healthz  studio http://localhost:54323  mail http://localhost:54324"
	pnpm dev

stop: ## Stop the backend containers and Supabase
	$(COMPOSE) down
	$(SUPABASE) stop

logs: ## Follow backend container logs
	$(COMPOSE) logs --follow api ingest worker

test: test-api test-web ## Run all tests

test-api:
	$(UV) run pytest

test-web:
	pnpm test

lint: lint-api lint-web ## Lint and check formatting

lint-api:
	$(UV) run ruff check .
	$(UV) run ruff format --check .

lint-web:
	pnpm lint

format: ## Auto-format all code
	$(UV) run ruff check --fix .
	$(UV) run ruff format .
	pnpm format

typecheck: typecheck-api typecheck-web ## Type-check both apps

typecheck-api:
	$(UV) run mypy

typecheck-web:
	pnpm typecheck

migrate: .env ## Apply Alembic migrations to DATABASE_URL
	$(UV) run alembic upgrade head

gen-client: ## Regenerate packages/api-client from the FastAPI OpenAPI schema
	$(UV) run python scripts/export_openapi.py ../../packages/api-client/openapi.json
	pnpm --filter @lecture-assistant/api-client generate

seed-admin: .env ## Create the first admin: make seed-admin EMAIL=you@example.org
	@test -n "$(EMAIL)" || { echo "usage: make seed-admin EMAIL=you@example.org" >&2; exit 2; }
	$(UV) run python scripts/seed_admin.py --email "$(EMAIL)"
