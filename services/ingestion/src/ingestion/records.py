"""The `documents` table as the hand-off between the download and index steps.

download: saves the metadata + where the raw file is, status "fetched"
index:    picks up "fetched" rows, rebuilds the document, marks "indexed"/"failed"
"""

from pathlib import Path

from finrag_core.config import get_settings
from finrag_core.db import DocumentRecord, DocumentStatus, get_session
from finrag_core.schemas import DocumentMetadata, FormType, RawDocument, SourceType
from sqlalchemy import select
from sqlalchemy.orm import Session


def _find(s: Session, source: str, source_doc_id: str) -> DocumentRecord | None:
    return s.scalar(
        select(DocumentRecord).where(
            DocumentRecord.source == source, DocumentRecord.source_doc_id == source_doc_id
        )
    )


def raw_path(rec: DocumentRecord) -> Path:
    return Path(get_settings().dataset_root).expanduser().resolve() / rec.storage_path


def is_downloaded(meta: DocumentMetadata) -> bool:
    """A row exists and its raw file is still on disk."""
    with get_session() as s:
        rec = _find(s, meta.source.value, meta.source_doc_id)
        return rec is not None and raw_path(rec).is_file()


def save_downloaded(raw: RawDocument, dataset: str, storage_path: str) -> None:
    """Record a downloaded document as ready for indexing."""
    m = raw.metadata
    with get_session() as s:
        rec = _find(s, m.source.value, m.source_doc_id)
        if rec is None:
            rec = DocumentRecord(source=m.source.value, source_doc_id=m.source_doc_id)
            s.add(rec)
        rec.ticker = m.ticker
        rec.cik = m.cik
        rec.company_name = m.company_name
        rec.title = m.title
        rec.form_type = m.form_type.value
        rec.fiscal_year = m.fiscal_year
        rec.fiscal_period = m.fiscal_period
        rec.period_of_report = m.period_of_report
        rec.filing_date = m.filing_date
        rec.url = m.url
        rec.content_hash = raw.content_hash
        rec.content_type = raw.content_type
        rec.dataset = dataset
        rec.storage_path = storage_path
        rec.status = DocumentStatus.FETCHED
        rec.num_chunks = 0
        rec.error = None


def find_to_index(
    statuses: list[DocumentStatus],
    ticker: str | None = None,
    form_type: str | None = None,
    limit: int | None = None,
) -> list[DocumentRecord]:
    with get_session() as s:
        q = select(DocumentRecord).where(DocumentRecord.status.in_(statuses))
        if ticker:
            q = q.where(DocumentRecord.ticker == ticker.upper())
        if form_type:
            q = q.where(DocumentRecord.form_type == form_type)
        q = q.order_by(DocumentRecord.filing_date, DocumentRecord.id).limit(limit)
        return list(s.scalars(q))


def mark(
    rec_id: int, status: DocumentStatus, num_chunks: int = 0, error: str | None = None
) -> None:
    with get_session() as s:
        rec = s.get(DocumentRecord, rec_id)
        rec.status = status
        rec.num_chunks = num_chunks
        rec.error = error[:1000] if error else None


def to_metadata(rec: DocumentRecord) -> DocumentMetadata:
    return DocumentMetadata(
        source=SourceType(rec.source),
        source_doc_id=rec.source_doc_id,
        ticker=rec.ticker,
        cik=rec.cik,
        company_name=rec.company_name,
        form_type=FormType(rec.form_type),
        fiscal_year=rec.fiscal_year,
        fiscal_period=rec.fiscal_period,
        period_of_report=rec.period_of_report,
        filing_date=rec.filing_date,
        url=rec.url,
        title=rec.title,
    )
