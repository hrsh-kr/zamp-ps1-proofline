.PHONY: help up down logs dev-engine dev-glass test lint check prove

help: ## List commands
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

up: ## Build and start the full stack (UI at http://localhost:8090)
	docker compose up -d --build
	@echo "→ http://localhost:$${WEB_PORT:-8090}"

down: ## Stop the stack (data kept)
	docker compose down

logs: ## Follow logs
	docker compose logs -f --tail=100

dev-engine: ## Run the engine with hot reload (needs `docker compose up -d db`)
	cd engine && PROOFLINE_DATABASE_URL=postgresql+psycopg://proofline:proofline@localhost:5432/proofline \
		.venv/bin/uvicorn app.main:app --reload --port 8000

dev-glass: ## Run the UI with hot reload at http://localhost:5173
	cd glass && npm run dev

test: ## Engine unit tests
	cd engine && .venv/bin/python -m pytest

lint: ## Lint + format check + types (engine); typecheck + unit tests (UI)
	cd engine && .venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy app
	cd glass && npm run typecheck && npm test

check: lint test ## Everything that must pass before a commit

prove: check ## Release gate (grows into: check + full eval + hard-KPI gate)
	@echo "prove: OK"
