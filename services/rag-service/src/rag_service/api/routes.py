import json
from collections.abc import AsyncIterator

import anthropic
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from finrag_core.config import get_settings
from finrag_core.db import DocumentRecord, get_session
from finrag_core.schemas import RetrievedChunk
from finrag_core.vectorstore import SearchFilters
from sqlalchemy import select

from rag_service.api.deps import get_known_tickers, get_llm, get_retriever
from rag_service.api.schemas import QueryRequest, QueryResponse
from rag_service.generation.citations import extract_citations
from rag_service.generation.llm import LLMRefusalError
from rag_service.generation.prompts import SYSTEM_PROMPT, build_user_message
from rag_service.retrieval import parse_query

router = APIRouter()


def _retrieve(req: QueryRequest) -> tuple[SearchFilters, list[RetrievedChunk]]:
    parsed = parse_query(req.question, get_known_tickers())
    filters = req.filters or parsed.filters
    top_k = req.top_k or get_settings().retrieval_top_k
    return filters, get_retriever().retrieve(req.question, filters, top_k)


def _http_error(e: Exception) -> HTTPException:
    if isinstance(e, LLMRefusalError):
        return HTTPException(422, str(e))
    if isinstance(e, anthropic.RateLimitError):
        return HTTPException(429, "LLM rate limited, retry later")
    if isinstance(e, anthropic.AuthenticationError):
        return HTTPException(500, "LLM credentials missing or invalid")
    if isinstance(e, anthropic.APIStatusError):
        return HTTPException(502, f"LLM error: {e.message}")
    if isinstance(e, anthropic.APIConnectionError):
        return HTTPException(503, "Cannot reach LLM API")
    raise e


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.post("/query", response_model=QueryResponse)
async def query(req: QueryRequest) -> QueryResponse:
    filters, chunks = _retrieve(req)
    try:
        parts = [
            t
            async for t in get_llm().stream_answer(
                SYSTEM_PROMPT, build_user_message(req.question, chunks)
            )
        ]
    except Exception as e:
        raise _http_error(e) from e
    answer = "".join(parts)
    return QueryResponse(
        answer=answer, citations=extract_citations(answer, chunks), filters=filters
    )


@router.post("/query/stream")
async def query_stream(req: QueryRequest) -> StreamingResponse:
    """Server-sent events: `filters`, then `token`* , then `citations`, then `done`."""
    filters, chunks = _retrieve(req)

    def sse(event: str, data) -> str:
        return f"event: {event}\ndata: {json.dumps(data)}\n\n"

    async def gen() -> AsyncIterator[str]:
        yield sse("filters", filters.model_dump())
        answer = []
        try:
            async for text in get_llm().stream_answer(
                SYSTEM_PROMPT, build_user_message(req.question, chunks)
            ):
                answer.append(text)
                yield sse("token", text)
        except Exception as e:
            err = _http_error(e)
            yield sse("error", {"status": err.status_code, "detail": err.detail})
            return
        cites = extract_citations("".join(answer), chunks)
        yield sse("citations", [c.model_dump() for c in cites])
        yield sse("done", {})

    return StreamingResponse(gen(), media_type="text/event-stream")


@router.get("/documents")
def list_documents(ticker: str | None = None, limit: int = 50) -> list[dict]:
    with get_session() as s:
        q = select(DocumentRecord).order_by(DocumentRecord.filing_date.desc()).limit(limit)
        if ticker:
            q = q.where(DocumentRecord.ticker == ticker.upper())
        return [
            {
                "ticker": d.ticker,
                "form_type": d.form_type,
                "fiscal_year": d.fiscal_year,
                "fiscal_period": d.fiscal_period,
                "filing_date": d.filing_date.isoformat() if d.filing_date else None,
                "status": d.status,
                "num_chunks": d.num_chunks,
                "url": d.url,
            }
            for d in s.scalars(q)
        ]
