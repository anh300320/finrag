FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim
WORKDIR /app
COPY pyproject.toml uv.lock* ./
COPY packages ./packages
COPY services ./services
RUN uv sync --package ingestion --no-dev
ENTRYPOINT ["uv", "run", "--package", "ingestion", "ingest"]
CMD ["--help"]
