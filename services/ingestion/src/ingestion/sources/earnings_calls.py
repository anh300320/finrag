"""Earnings call transcripts (provider TBD: e.g. a licensed API)."""

from collections.abc import Iterator

from finrag_core.schemas import DocumentMetadata, RawDocument

from ingestion.sources.base import BaseSource


class EarningsCallSource(BaseSource):
    name = "earnings_calls"

    def discover(self, **kwargs) -> Iterator[DocumentMetadata]:
        raise NotImplementedError

    def fetch(self, meta: DocumentMetadata) -> RawDocument:
        raise NotImplementedError

    def store(self, raw: RawDocument) -> tuple[str, str]:
        raise NotImplementedError
