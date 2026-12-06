from typing import Protocol

from pydantic import BaseModel

from finrag_core.schemas import Chunk, RetrievedChunk


class SearchFilters(BaseModel):
    tickers: list[str] | None = None
    form_types: list[str] | None = None
    fiscal_years: list[int] | None = None
    fiscal_period: str | None = None
    section_contains: str | None = None

    def is_empty(self) -> bool:
        return not any(self.model_dump().values())


class VectorStore(Protocol):
    def ensure_collection(self) -> None: ...

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]]) -> None: ...

    def search(
        self, vector: list[float], filters: SearchFilters | None, limit: int
    ) -> list[RetrievedChunk]: ...

    def delete_document(self, source_doc_id: str) -> None: ...
