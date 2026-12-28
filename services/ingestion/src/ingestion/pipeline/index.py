"""Step 2: raw storage -> parse -> chunk -> embed -> upsert -> record as "indexed".

The parsed document is also saved as JSON (see pipeline.parse).

Works only from what step 1 left in the DB and raw storage; no network calls
to the source, so it can be re-run (e.g. after a parser change) without
re-downloading anything.
"""

import logging
from dataclasses import dataclass, field
from functools import cached_property

from finrag_core.config import Settings
from finrag_core.db import DocumentRecord, DocumentStatus
from finrag_core.embeddings import Embedder
from finrag_core.embeddings.base import FastEmbedEmbedder
from finrag_core.vectorstore import QdrantVectorStore, VectorStore

from ingestion import records
from ingestion.chunking import SectionChunker
from ingestion.parsers import parse
from ingestion.pipeline.parse import save_parsed

log = logging.getLogger(__name__)
UPSERT_BATCH = 64  # points per Qdrant request


@dataclass
class IndexStats:
    pending: int = 0
    indexed: int = 0
    failed: int = 0
    chunks: int = 0
    errors: list[str] = field(default_factory=list)


class Indexer:
    """Indexes downloaded documents into the vector store `settings` points at."""

    def __init__(self, settings: Settings) -> None:
        self.store: VectorStore = QdrantVectorStore(
            settings.qdrant_url, settings.qdrant_collection, settings.embedding_dim
        )
        self.chunker = SectionChunker(settings.chunk_max_chars, settings.chunk_overlap_chars)
        self._settings = settings

    @cached_property
    def embedder(self) -> Embedder:
        """Loaded on first use: the model is slow to load and not needed when nothing is pending."""
        s = self._settings
        return FastEmbedEmbedder(s.embedding_model, s.embedding_dim, s.embedding_batch_tokens)

    def index_record(self, rec: DocumentRecord) -> int:
        raw = records.load_raw(rec)
        doc = parse(raw)
        save_parsed(doc)
        for warning in doc.warnings:
            log.warning("%s: %s", rec.source_doc_id, warning)
        chunks = self.chunker.chunk(doc)
        # All at once, so the embedder can batch the whole document by length,
        # and before deleting, so a failed embedding never loses the old chunks.
        vectors = self.embedder.embed_documents([c.embed_text for c in chunks])
        self.store.ensure_collection()
        self.store.delete_document(rec.source_doc_id)  # re-index replaces old chunks
        for i in range(0, len(chunks), UPSERT_BATCH):
            self.store.upsert(chunks[i : i + UPSERT_BATCH], vectors[i : i + UPSERT_BATCH])
        records.update_fiscal(rec.id, doc.metadata)  # as the filing's XBRL cover data states them
        return len(chunks)

    def index_pending(
        self,
        ticker: str | None = None,
        form_type: str | None = None,
        retry_failed: bool = False,
        reindex: bool = False,
        limit: int | None = None,
    ) -> IndexStats:
        """Index every downloaded document that isn't indexed yet."""
        statuses = [DocumentStatus.FETCHED]
        if retry_failed:
            statuses.append(DocumentStatus.FAILED)
        if reindex:
            statuses.append(DocumentStatus.INDEXED)

        stats = IndexStats()
        for rec in records.find_to_index(statuses, ticker=ticker, form_type=form_type, limit=limit):
            stats.pending += 1
            try:
                n = self.index_record(rec)
                records.mark(rec.id, DocumentStatus.INDEXED, num_chunks=n)
                stats.indexed += 1
                stats.chunks += n
                log.info("indexed %s: %d chunks", rec.title or rec.source_doc_id, n)
            except Exception as e:
                records.mark(rec.id, DocumentStatus.FAILED, error=repr(e))
                stats.failed += 1
                stats.errors.append(f"{rec.source_doc_id}: {e!r}")
                log.exception("index failed %s", rec.source_doc_id)
        return stats
