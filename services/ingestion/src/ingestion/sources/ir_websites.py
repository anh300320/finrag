"""Investor-relations pages: press releases, presentations (PDF)."""

from collections.abc import Iterator

from finrag_core.schemas import DocumentMetadata, RawDocument

from ingestion.sources.base import BaseSource


class IrWebsiteSource(BaseSource):
    name = "ir_websites"

    def discover(self, **kwargs) -> Iterator[DocumentMetadata]:
        raise NotImplementedError

    def fetch(self, meta: DocumentMetadata) -> RawDocument:
        raise NotImplementedError

    def store(self, raw: RawDocument) -> tuple[str, str]:
        raise NotImplementedError
