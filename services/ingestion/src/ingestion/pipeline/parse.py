"""Parse downloaded filings and save the result as JSON, without indexing.

    raw storage -> parse -> DATASET_ROOT/<FORM>_PARSED/.../<name>.json

For checking the parser on real data: it needs no vector store or embedding
model, and runs in parallel processes. The index step saves the same file.
"""

import logging
import os
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from dataclasses import dataclass, field

from finrag_core.db import DocumentStatus
from finrag_core.schemas import ParsedDocument, RawDocument, SourceType
from finrag_core.storage.parsed import get_parsed_report_storage

from ingestion import records
from ingestion.parsers import parse

log = logging.getLogger(__name__)


@dataclass
class ParseStats:
    parsed: int = 0
    failed: int = 0
    layouts: Counter = field(default_factory=Counter)
    warnings: Counter = field(default_factory=Counter)  # by kind, e.g. "missing: 10K.7"
    errors: list[str] = field(default_factory=list)


def save_parsed(doc: ParsedDocument) -> str | None:
    """Write the parsed document as JSON; return its path relative to DATASET_ROOT."""
    if doc.metadata.source != SourceType.SEC_EDGAR:
        return None  # only SEC filings have a parsed dataset so far
    storage = get_parsed_report_storage(doc.metadata.form_type.value)
    return storage.relative(storage.save(storage.file_for(doc)))


def _warning_kinds(doc: ParsedDocument) -> list[str]:
    kinds = []
    for w in doc.warnings:
        if w.startswith("missing: "):
            kinds += [f"missing: {code}" for code in w.removeprefix("missing: ").split(", ")]
        else:
            kinds.append(w)
    return kinds


def _parse_one(raw: RawDocument) -> tuple[str, list[str]]:
    doc = parse(raw)
    save_parsed(doc)
    return doc.layout.value, _warning_kinds(doc)


def parse_downloaded(
    ticker: str | None = None,
    form_type: str | None = None,
    limit: int | None = None,
    workers: int | None = None,
) -> ParseStats:
    """Parse every downloaded document (whatever its index status)."""
    statuses = [DocumentStatus.FETCHED, DocumentStatus.INDEXED, DocumentStatus.FAILED]
    recs = records.find_to_index(statuses, ticker=ticker, form_type=form_type, limit=limit)
    stats = ParseStats()

    def raws():
        for rec in recs:
            try:
                yield rec.source_doc_id, records.load_raw(rec)
            except Exception as e:
                stats.failed += 1
                stats.errors.append(f"{rec.source_doc_id}: {e!r}")

    workers = workers or min(8, os.cpu_count() or 1)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        pending = {}
        for doc_id, raw in raws():
            pending[pool.submit(_parse_one, raw)] = doc_id
            if len(pending) >= workers * 4:  # keep memory bounded: raw files are big
                _collect(pending, stats)
        while pending:
            _collect(pending, stats)
    return stats


def _collect(pending: dict, stats: ParseStats) -> None:
    """Wait for at least one parse to finish and record the results."""
    done, _ = wait(pending, return_when=FIRST_COMPLETED)
    for fut in done:
        doc_id = pending.pop(fut)
        try:
            layout, warnings = fut.result()
            stats.parsed += 1
            stats.layouts[layout] += 1
            stats.warnings.update(warnings)
            if stats.parsed % 500 == 0:
                log.info("parsed %d", stats.parsed)
        except Exception as e:
            stats.failed += 1
            stats.errors.append(f"{doc_id}: {e!r}")
            log.exception("parse failed %s", doc_id)
