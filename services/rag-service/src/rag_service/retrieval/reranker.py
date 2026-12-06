from typing import Protocol

from finrag_core.schemas import RetrievedChunk


class Reranker(Protocol):
    def rerank(
        self, query: str, chunks: list[RetrievedChunk], top_k: int
    ) -> list[RetrievedChunk]: ...


class PassthroughReranker:
    """Placeholder. Replace with a cross-encoder (e.g. bge-reranker) once
    evals show retrieval precision is the bottleneck."""

    def rerank(self, query: str, chunks: list[RetrievedChunk], top_k: int) -> list[RetrievedChunk]:
        return sorted(chunks, key=lambda c: c.score, reverse=True)[:top_k]
