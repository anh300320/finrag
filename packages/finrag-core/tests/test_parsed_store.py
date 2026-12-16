from datetime import date

from finrag_core.schemas import (
    Block,
    DocLayout,
    DocumentMetadata,
    FormType,
    ParsedDocument,
    Section,
    SourceType,
)
from finrag_core.storage.parsed import ParsedReportStorage


def _doc(ticker: str | None = "AAPL") -> ParsedDocument:
    meta = DocumentMetadata(
        source=SourceType.SEC_EDGAR,
        source_doc_id="0000320193-26-000123",
        ticker=ticker,
        cik="0000320193",
        form_type=FormType.TEN_K,
        filing_date=date(2026, 11, 23),
    )
    sections = [Section(name="Item 7. MD&A", code="10K.7", blocks=[Block(text="Sales grew.")])]
    return ParsedDocument(metadata=meta, layout=DocLayout.SEC_ITEMS, sections=sections)


def test_named_like_the_raw_file(tmp_path):
    storage = ParsedReportStorage(tmp_path, "10-K")
    path = storage.save(storage.file_for(_doc()))
    assert storage.relative(path) == (
        "10K_PARSED/2026/11/23/10k_parsed.20261123.AAPL.0000320193-26-000123.json"
    )
    no_ticker = storage.save(storage.file_for(_doc(ticker=None)))
    assert no_ticker.name == "10k_parsed.20261123.CIK0000320193.0000320193-26-000123.json"


def test_round_trip(tmp_path):
    storage = ParsedReportStorage(tmp_path, "10-K")
    storage.save(storage.file_for(_doc()))
    [f] = storage.load_for_date(date(2026, 11, 23))
    assert (f.ticker, f.accession) == ("AAPL", "0000320193-26-000123")
    assert f.document() == _doc()
