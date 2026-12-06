from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import Date, DateTime, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class DocumentStatus(StrEnum):
    FETCHED = "fetched"  # raw data downloaded, waiting for the index step
    INDEXED = "indexed"
    FAILED = "failed"


class DocumentRecord(Base):
    """One row per source document. Enables idempotent re-ingestion."""

    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("source", "source_doc_id", name="uq_source_doc"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    source_doc_id: Mapped[str] = mapped_column(String(128))
    ticker: Mapped[str | None] = mapped_column(String(16), index=True)
    cik: Mapped[str | None] = mapped_column(String(16))
    company_name: Mapped[str | None] = mapped_column(String(256))
    title: Mapped[str | None] = mapped_column(String(512))
    form_type: Mapped[str] = mapped_column(String(16))
    fiscal_year: Mapped[int | None] = mapped_column(Integer)
    fiscal_period: Mapped[str | None] = mapped_column(String(8))
    period_of_report: Mapped[date | None] = mapped_column(Date)
    filing_date: Mapped[date | None] = mapped_column(Date)
    url: Mapped[str | None] = mapped_column(String(512))
    content_hash: Mapped[str] = mapped_column(String(64))
    content_type: Mapped[str] = mapped_column(String(64), server_default="text/html")
    dataset: Mapped[str] = mapped_column(String(64))
    storage_path: Mapped[str] = mapped_column(String(512))  # relative to DATASET_ROOT
    status: Mapped[str] = mapped_column(String(16), default=DocumentStatus.FETCHED)
    num_chunks: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(1024))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


# TODO: XBRL financial facts table (company, concept, period, value, unit)
# so the RAG service can look up exact numbers instead of relying on retrieval.
