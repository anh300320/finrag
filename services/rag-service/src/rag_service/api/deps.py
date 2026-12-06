from functools import lru_cache

from finrag_core.config import get_settings
from finrag_core.db import DocumentRecord, get_session
from finrag_core.embeddings import get_embedder
from finrag_core.vectorstore import get_vector_store
from sqlalchemy import distinct, select

from rag_service.generation.llm import LLMClient
from rag_service.retrieval import Retriever
from rag_service.retrieval.reranker import PassthroughReranker


@lru_cache
def get_retriever() -> Retriever:
    return Retriever(get_embedder(), get_vector_store(), PassthroughReranker())


@lru_cache
def get_llm() -> LLMClient:
    return LLMClient(get_settings())


def get_known_tickers() -> set[str]:
    # TODO: cache with a TTL once the table grows
    with get_session() as s:
        return {t for t in s.scalars(select(distinct(DocumentRecord.ticker))) if t}
