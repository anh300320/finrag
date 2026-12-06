"""Data contracts between ingestion and the RAG service.

The chunk payload stored in the vector DB is `Chunk.payload()`; the RAG
service reads it back as `RetrievedChunk`. Changing fields here is a
contract change for both services.
"""

import hashlib
from datetime import date
from enum import StrEnum

from pydantic import BaseModel, Field


class SourceType(StrEnum):
    SEC_EDGAR = "sec_edgar"
    EARNINGS_CALL = "earnings_call"
    NEWS = "news"
    IR_WEBSITE = "ir_website"


class FormType(StrEnum):
    TEN_K = "10-K"
    TEN_Q = "10-Q"
    EIGHT_K = "8-K"
    TRANSCRIPT = "transcript"
    ARTICLE = "article"
    OTHER = "other"


class DocumentMetadata(BaseModel):
    source: SourceType
    source_doc_id: str  # e.g. SEC accession number; unique per source
    ticker: str | None = None
    cik: str | None = None
    company_name: str | None = None
    form_type: FormType = FormType.OTHER
    fiscal_year: int | None = None
    fiscal_period: str | None = None  # "FY", "Q1".."Q4"
    period_of_report: date | None = None
    filing_date: date | None = None  # when the info became public (point-in-time)
    url: str | None = None
    title: str | None = None


class RawDocument(BaseModel):
    metadata: DocumentMetadata
    content: bytes
    content_type: str = "text/html"

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.content).hexdigest()


class Section(BaseModel):
    name: str  # e.g. "Item 1A. Risk Factors"
    text: str
    is_table: bool = False


class ParsedDocument(BaseModel):
    metadata: DocumentMetadata
    sections: list[Section]


class Chunk(BaseModel):
    chunk_id: str
    text: str
    section: str
    chunk_index: int
    is_table: bool = False
    metadata: DocumentMetadata

    def payload(self) -> dict:
        """Flat payload for the vector store (flat = filterable)."""
        m = self.metadata.model_dump(mode="json")
        return {
            "chunk_id": self.chunk_id,
            "text": self.text,
            "section": self.section,
            "chunk_index": self.chunk_index,
            "is_table": self.is_table,
            **m,
        }


class RetrievedChunk(BaseModel):
    chunk_id: str
    text: str
    score: float
    section: str | None = None
    ticker: str | None = None
    company_name: str | None = None
    form_type: str | None = None
    fiscal_year: int | None = None
    fiscal_period: str | None = None
    filing_date: str | None = None
    url: str | None = None
    source: str | None = None


class Citation(BaseModel):
    index: int = Field(description="The [n] marker used in the answer")
    chunk_id: str
    ticker: str | None = None
    form_type: str | None = None
    fiscal_year: int | None = None
    section: str | None = None
    url: str | None = None
    snippet: str
