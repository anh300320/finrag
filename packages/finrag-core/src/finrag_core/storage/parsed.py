"""Parsed SEC filings (ParsedDocument as JSON), stored like the raw files:

    DATASET_ROOT/10K_PARSED/2026/11/23/10k_parsed.20261123.AAPL.0000320193-26-000123.json

One file per filing, written by the parse and index steps, so the parser's
output can be inspected (or diffed between parser versions) without re-parsing.
"""

from datetime import datetime, time
from functools import lru_cache

from finrag_core.config import get_settings
from finrag_core.schemas import DocumentMetadata, ParsedDocument
from finrag_core.storage.raw.sec_report import SecFilingStorage, SecReportFile, sec_dataset_name

_SUFFIX = ".json"


class ParsedReportFile(SecReportFile):
    @property
    def dataset(self) -> str:
        return sec_dataset_name(self.report_type, kind="PARSED")

    def filename(self) -> str:
        return super().filename() + _SUFFIX

    def document(self) -> ParsedDocument:
        return ParsedDocument.model_validate_json(self.content())


class ParsedReportStorage(SecFilingStorage[ParsedReportFile]):
    kind = "PARSED"
    suffix = _SUFFIX

    def _new_file(self, ts: datetime, ticker: str, accession: str, content: bytes):
        return ParsedReportFile(ts, ticker, accession, self._report_type, content)

    def file_for(self, doc: ParsedDocument) -> ParsedReportFile:
        """The file for a parsed document; named like its raw file."""
        m: DocumentMetadata = doc.metadata
        if m.filing_date is None:
            raise ValueError(f"{m.source_doc_id}: no filing date, can't place it in storage")
        return ParsedReportFile(
            ts=datetime.combine(m.filing_date, time()),
            ticker=m.ticker or f"CIK{m.cik}",
            accession=m.source_doc_id,
            report_type=self._report_type,
            content=doc.model_dump_json(indent=2).encode(),
        )


@lru_cache
def get_parsed_report_storage(report_type: str) -> ParsedReportStorage:
    return ParsedReportStorage(get_settings().dataset_root, report_type)
