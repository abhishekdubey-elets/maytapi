# OpenMaytapi developer tasks. Run `make help` for the list.
.DEFAULT_GOAL := help
COMPOSE := docker compose
BACKEND := $(COMPOSE) exec backend

.PHONY: help
help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | \
	  awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

## ---- Stack ----
.PHONY: up
up: ## Build and start the full stack
	$(COMPOSE) up -d --build

.PHONY: down
down: ## Stop the stack
	$(COMPOSE) down

.PHONY: clean
clean: ## Stop and remove volumes (DESTROYS local data)
	$(COMPOSE) down -v

.PHONY: logs
logs: ## Tail logs (use S=backend to filter)
	$(COMPOSE) logs -f $(S)

.PHONY: ps
ps: ## Show container status
	$(COMPOSE) ps

## ---- Database ----
.PHONY: migrate
migrate: ## Apply DB migrations
	$(BACKEND) alembic upgrade head

.PHONY: makemigration
makemigration: ## Autogenerate a migration (M="message")
	$(BACKEND) alembic revision --autogenerate -m "$(M)"

.PHONY: downgrade
downgrade: ## Roll back one migration
	$(BACKEND) alembic downgrade -1

.PHONY: seed
seed: ## Seed plans + demo org/admin
	$(BACKEND) python -m app.scripts.seed

## ---- Quality ----
.PHONY: fmt
fmt: ## Format (ruff + black)
	cd backend && ruff check --fix . && ruff format .

.PHONY: lint
lint: ## Lint (ruff + mypy)
	cd backend && ruff check . && mypy app

.PHONY: test
test: ## Run backend tests with coverage
	cd backend && pytest --cov=app --cov-report=term-missing --cov-report=xml

.PHONY: test-fast
test-fast: ## Run backend tests (no coverage, fail fast)
	cd backend && pytest -x -q

## ---- Frontend ----
.PHONY: fe-dev
fe-dev: ## Run the dashboard dev server locally
	cd frontend && npm run dev

.PHONY: fe-build
fe-build: ## Production build of the dashboard
	cd frontend && npm run build

## ---- Shells ----
.PHONY: shell
shell: ## Open a shell in the backend container
	$(BACKEND) bash

.PHONY: psql
psql: ## Open psql
	$(COMPOSE) exec postgres psql -U openmaytapi -d openmaytapi

.PHONY: openapi
openapi: ## Export the OpenAPI schema to docs/openapi.json
	$(BACKEND) python -m app.scripts.export_openapi > docs/openapi.json
