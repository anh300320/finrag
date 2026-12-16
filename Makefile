.PHONY: install infra infra-down init-db ingest-sample serve test lint typecheck check fmt

install:
	uv sync

infra:
	docker compose up -d postgres qdrant

infra-down:
	docker compose down

init-db:
	uv run ingest init-db

ingest-sample:
	uv run ingest download -t AAPL -f 10-K --start-date 2025-10-01 --end-date 2025-12-31 --index

serve:
	uv run uvicorn rag_service.main:app --reload --port 8000

test:
	uv run pytest -q

lint:
	uv run ruff check .

typecheck:
	uv run pyright

check: lint typecheck test

fmt:
	uv run ruff format . && uv run ruff check --fix .
