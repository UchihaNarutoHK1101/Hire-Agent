.PHONY: help install up down logs migrate test lint fmt eval seed web-dev

help:
	@echo "install  uv sync + pnpm install"
	@echo "up       docker compose up --build (postgres, redis, api, worker, mcp-server, web)"
	@echo "down     docker compose down"
	@echo "migrate  alembic upgrade head (local DB)"
	@echo "test     pytest apps/api + apps/mcp-server"
	@echo "lint     ruff + mypy + eslint"
	@echo "fmt      ruff format + ruff check --fix"
	@echo "eval     evals/run_eval.py --config evals/configs/$$CONFIG.yaml (default baseline)"
	@echo "seed     scripts/seed_db.py"

install:
	uv sync --all-packages
	cd apps/web && pnpm install

.env:
	cp .env.example .env

up: .env
	docker compose up --build

down:
	docker compose down

logs:
	docker compose logs -f

migrate:
	cd apps/api && uv run --package hireagent-api alembic upgrade head

test:
	uv run --package hireagent-api pytest apps/api/tests
	uv run --package hireagent-mcp pytest apps/mcp-server/tests

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy apps/api/hireagent
	cd apps/web && pnpm lint

fmt:
	uv run ruff format .
	uv run ruff check --fix .

CONFIG ?= baseline
eval:
	uv run --package hireagent-api python evals/run_eval.py --config evals/configs/$(CONFIG).yaml

seed:
	uv run --package hireagent-api python scripts/seed_db.py

web-dev:
	cd apps/web && pnpm dev
