"""Step 2: raw storage -> parse -> chunk -> embed -> upsert -> record as "indexed".

The parsed document is also saved as JSON (see pipeline.parse).

Works only from what step 1 left in the DB and raw storage; no network calls
to the source, so it can be re-run (e.g. after a parser change) without
re-downloading anything.
"""

import logging
from dataclasses import dataclass, field

from finrag_core.db import DocumentRecord, DocumentStatus
from finrag_core.embeddings import get_embedder
from finrag_core.vectorstore import get_vector_store

from ingestion import records
from ingestion.chunking import get_chunker
from ingestion.parsers import parse
from ingestion.pipeline.parse import save_parsed

log = logging.getLogger(__name__)
EMBED_BATCH = 64


@dataclass
class IndexStats:
    pending: int = 0
    indexed: int = 0
    failed: int = 0
    chunks: int = 0
    errors: list[str] = field(default_factory=list)


def index_record(rec: DocumentRecord) -> int:
    raw = records.load_raw(rec)
    doc = parse(raw)
    save_parsed(doc)
    for warning in doc.warnings:
        log.warning("%s: %s", rec.source_doc_id, warning)
    chunks = get_chunker().chunk(doc)
    embedder = get_embedder()
    store = get_vector_store()
    store.ensure_collection()
    store.delete_document(rec.source_doc_id)  # re-index replaces old chunks
    for i in range(0, len(chunks), EMBED_BATCH):
        batch = chunks[i : i + EMBED_BATCH]
        store.upsert(batch, embedder.embed_documents([c.embed_text for c in batch]))
    records.update_fiscal(rec.id, doc.metadata)  # as the filing's XBRL cover data states them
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
