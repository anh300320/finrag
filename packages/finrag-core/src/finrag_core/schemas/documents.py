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


class BlockKind(StrEnum):
    TEXT = "text"
    TABLE = "table"  # text is markdown


class Block(BaseModel):
    """A table, or the paragraphs under one subheading (separated by blank lines),
    in reading order."""

    kind: BlockKind = BlockKind.TEXT
    text: str
    subheading: str | None = None  # nearest heading above it inside its section


class SectionStatus(StrEnum):
    PRESENT = "present"
    NOT_APPLICABLE = "not_applicable"  # "Not applicable", "None", "[Reserved]"
    BY_REFERENCE = "by_reference"  # "incorporated by reference to our proxy statement"
    POINTER = "pointer"  # "see the financial statements beginning on page F-1"
    MISSING = "missing"  # the form requires this item but no heading was found


class Section(BaseModel):
    name: str  # label used in citations, e.g. "Item 1A. Risk Factors"
    code: str | None = None  # "10K.1A", "10Q.P1.2", "10K.8.note", "cover"; None if no template
    title: str | None = None  # the heading as written in the filing
    status: SectionStatus = SectionStatus.PRESENT
    blocks: list[Block] = []


class DocLayout(StrEnum):
    SEC_ITEMS = "sec_items"  # sections follow the form's Item template
    UNSTRUCTURED = "unstructured"  # no usable structure: chunk by fixed word count


class ParsedDocument(BaseModel):
    metadata: DocumentMetadata  # fiscal fields corrected from the filing's XBRL cover data
    layout: DocLayout
    sections: list[Section]
    warnings: list[str] = []
    parser_version: str | None = None


class Chunk(BaseModel):
    chunk_id: str
    text: str  # the chunk's own text, without the context header
    context_header: str = ""  # e.g. "Apple Inc. | 10-K | FY | 2024 | Item 7 › Liquidity"
    section: str
    chunk_index: int
    is_table: bool = False
    item_code: str | None = None  # Section.code, e.g. "10K.7"
    metadata: DocumentMetadata

    def payload(self) -> dict:
        """Flat payload for the vector store (flat = filterable)."""
        m = self.metadata.model_dump(mode="json")
        return {
            "chunk_id": self.chunk_id,
            "text": self.text,
            "context_header": self.context_header,
            "section": self.section,
            "chunk_index": self.chunk_index,
            "is_table": self.is_table,
            "item_code": self.item_code,
            **m,
        }

    @property
    def embed_text(self) -> str:
        """What gets embedded: the context header, then the text, so the vector
        knows whose filing and which section the text came from."""
        return f"[{self.context_header}]\n{self.text}" if self.context_header else self.text


class RetrievedChunk(BaseModel):
    chunk_id: str
    text: str
    score: float
    context_header: str | None = None
    section: str | None = None
    item_code: str | None = None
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
