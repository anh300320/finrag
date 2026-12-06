from finrag_core.embeddings import Embedder
from finrag_core.schemas import RetrievedChunk
from finrag_core.vectorstore import SearchFilters, VectorStore

from rag_service.retrieval.reranker import Reranker

CANDIDATE_MULTIPLIER = 3


class Retriever:
    def __init__(self, embedder: Embedder, store: VectorStore, reranker: Reranker):
        self.embedder = embedder
        self.store = store
        self.reranker = reranker

    def retrieve(self, query: str, filters: SearchFilters, top_k: int) -> list[RetrievedChunk]:
        vector = self.embedder.embed_query(query)
        candidates = self.store.search(vector, filters, top_k * CANDIDATE_MULTIPLIER)

        # Relax only the time filters if nothing matched (e.g. the user said
        # "2024" but we've indexed the company's FY2024 10-K as fiscal_year 2023).
        # Never relax the ticker filter: wrong-company context is worse than none.
        if not candidates and (filters.fiscal_years or filters.fiscal_period):
            relaxed = filters.model_copy(update={"fiscal_years": None, "fiscal_period": None})
            candidates = self.store.search(vector, relaxed, top_k * CANDIDATE_MULTIPLIER)

        # TODO: hybrid search - add BM25/sparse vectors for exact terms (tickers, GAAP terms).
        return self.reranker.rerank(query, candidates, top_k)
