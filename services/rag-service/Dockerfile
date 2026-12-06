FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim
WORKDIR /app
COPY pyproject.toml uv.lock* ./
COPY packages ./packages
COPY services ./services
RUN uv sync --package rag-service --no-dev
EXPOSE 8000
CMD ["uv", "run", "--package", "rag-service", "uvicorn", "rag_service.main:app", "--host", "0.0.0.0", "--port", "8000"]
