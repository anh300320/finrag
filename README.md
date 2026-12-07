# FinRAG: Financial Research Assistant

A two-part RAG system. The parts communicate only through shared storage.

```
ingestion (crawler)                 storage                     rag-service (API)
fetch → parse → chunk → embed  ──►  Dataset dir (raw docs)  ◄──  query → retrieve → rerank
      → upsert                      Postgres (metadata)         → generate → cite
                                    Qdrant (chunk vectors)
```

## Layout

| Path | Purpose |
|---|---|
| `packages/finrag-core` | Code both services share: schemas, config, embedder, vector store, DB models, dataset store |
| `services/ingestion` | Document retrievers: sources (SEC EDGAR, …), parsers, section-aware chunking, pipeline, CLI |
| `services/rag-service` | FastAPI app: query parsing → filtered retrieval → Claude answer with `[n]` citations |
| `evals/` | Golden questions plus a retrieval hit-rate script |

Embedding settings live in `finrag_core.config` so both sides always use the same
model. If you change the model, re-index everything.

## Quickstart

```bash
cp .env.example .env          # set SEC_USER_AGENT to "<App> <your email>"
make install                  # uv sync
make infra                    # postgres, qdrant via docker compose
make init-db
uv run ingest download --start-date 2026-01-01 --end-date 2026-03-31   # step 1: raw data
uv run ingest index                                                    # step 2: index it
ant auth login                # or set ANTHROPIC_API_KEY in .env
make serve
```

```bash
curl -s localhost:8000/query -H 'content-type: application/json' \
  -d '{"question": "What supply chain risks does AAPL describe in its latest 10-K?"}' | jq
# streaming (SSE)
curl -N localhost:8000/query/stream -H 'content-type: application/json' \
  -d '{"question": "Summarize AAPL MD&A for 2024"}'
```

## Raw document storage (datasets)

Raw data is saved under `DATASET_ROOT` (set in `.env`):

```
DATASET_ROOT/<dataset>/<YYYY>/<MM>/<DD>/<file name>
DATASET_ROOT/10K_REPORT/2026/11/23/10k_report.20261123.AAPL.0000320193-26-000123
```

One file per filing: the last part is the SEC accession number, so two filings
by one company on the same day don't overwrite each other.

Each dataset has a `DatasetStorage` subclass (`finrag_core.storage.raw`) that
implements `dataset`, `_resolve_path(file)` and `_load(fp, content)`. The base class
handles the year/month/day folders, atomic writes and `load_for_date`.

```python
from datetime import date, datetime
from finrag_core.storage.raw import SecReportFile, get_sec_report_storage

storage = get_sec_report_storage("10-K")
path = storage.save(
    SecReportFile(
        ts=datetime(2026, 11, 23),
        ticker="AAPL",
        accession="0000320193-26-000123",
        report_type="10-K",
        content=html,
    )
)

for f in storage.load_for_date(date(2026, 11, 23)):
    f.ticker, f.accession, f.ts, f.content()
```

```bash
uv run ingest datasets                          # list dataset folders
uv run ingest datasets 10-K --date 2026-11-23   # files for that day
```

## Database migrations

Schema changes go through Alembic. The scripts live in
`packages/finrag-core/src/finrag_core/db/migrations/versions/`.

```bash
make init-db                                          # apply all migrations
uv run alembic revision --autogenerate -m "add xyz"   # after changing db/models.py
uv run alembic upgrade head
```

A database created before migrations existed (by `create_all`) is at revision
0001. Mark it once with `uv run alembic stamp 0001`, then run `uv run alembic upgrade head`.

## How filings are discovered

`ingest download` reads EDGAR's daily index (`/Archives/edgar/daily-index/`), which
lists every filing made each day across all companies. It keeps the requested forms,
then reads the submissions JSON of each company that filed something, for the
primary document and period of report. A run costs about 1 request per day plus 1
per filing company. Use `-t` to restrict it to specific tickers.

## Ingestion CLI

```bash
# Step 1: download filings filed between two dates (inclusive), all companies.
# Records each filing as "fetched" in Postgres.
uv run ingest download --start-date 2026-01-01 --end-date 2026-03-31
uv run ingest download --start-date 2026-01-01 --end-date 2026-03-31 -f 10-K -f 8-K
uv run ingest download --start-date 2026-01-01 --end-date 2026-03-31 -t AAPL   # one ticker
uv run ingest download --start-date 2026-01-01 --end-date 2026-03-31 --force   # download again

# Step 2: index whatever is downloaded but not indexed yet (no network calls).
uv run ingest index
uv run ingest index -t AAPL -f 10-K --reindex   # e.g. after a parser change
uv run ingest index --retry-failed

# Both steps in one go, e.g. daily from cron for the last 7 days:
uv run ingest download --start-date $(date -v-7d +%F) --end-date $(date +%F) --index
```

## Roadmap

- [ ] XBRL financial facts table + an exact-metrics tool for the LLM
- [ ] Hybrid search (BM25/sparse) and a cross-encoder reranker
- [ ] Earnings call, news, and IR sources (stubs in `ingestion/sources/`)
- [ ] Fiscal-period mapping from XBRL `DocumentFiscalPeriodFocus` (non-calendar FYs)
- [ ] LLM-judged answer evals
