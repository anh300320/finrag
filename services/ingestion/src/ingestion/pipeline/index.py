"""Step 2: raw storage -> parse -> chunk -> embed -> upsert -> record as "indexed".

Works only from what step 1 left in the DB and raw storage; no network calls
to the source, so it can be re-run (e.g. after a parser change) without
re-downloading anything.
"""

import logging
from dataclasses import dataclass, field

from finrag_core.db import DocumentRecord, DocumentStatus
from finrag_core.embeddings import get_embedder
from finrag_core.schemas import RawDocument
from finrag_core.vectorstore import get_vector_store

from ingestion import records
from ingestion.chunking import chunk_document
from ingestion.parsers import parse

log = logging.getLogger(__name__)
EMBED_BATCH = 64


class RawDataMismatchError(Exception):
    """The raw file no longer holds the bytes this record downloaded."""


@dataclass
class IndexStats:
    pending: int = 0
    indexed: int = 0
    failed: int = 0
    chunks: int = 0
    errors: list[str] = field(default_factory=list)


def load_raw(rec: DocumentRecord) -> RawDocument:
    raw = RawDocument(
        metadata=records.to_metadata(rec),
        content=records.raw_path(rec).read_bytes(),
        content_type=rec.content_type,
    )
    if raw.content_hash != rec.content_hash:
        raise RawDataMismatchError(
            f"{rec.storage_path} changed since {rec.source_doc_id} was downloaded "
            "(another filing for the same ticker and day overwrote it?). Re-download it."
        )
    return raw


def index_record(rec: DocumentRecord) -> int:
    raw = load_raw(rec)
    chunks = chunk_document(parse(raw))
    embedder = get_embedder()
    store = get_vector_store()
    store.ensure_collection()
    store.delete_document(rec.source_doc_id)  # re-index replaces old chunks
    for i in range(0, len(chunks), EMBED_BATCH):
        batch = chunks[i : i + EMBED_BATCH]
        store.upsert(batch, embedder.embed_documents([c.text for c in batch]))
    return len(chunks)


def index_pending(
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
            n = index_record(rec)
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
