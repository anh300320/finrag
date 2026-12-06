from finrag_core.schemas import DocumentMetadata, FormType, RawDocument, SourceType
from ingestion.chunking import chunk_document
from ingestion.parsers.html_filing import parse_html_filing

HTML = b"""
<html><body>
<p>Apple Inc. Form 10-K</p>
<p>Item 1. Business</p><p>Item 1A. Risk Factors</p><p>Item 7. MD&amp;A</p>
<p>Item 1. Business</p>
<p>The Company designs smartphones.</p>
<p>Item 1A. Risk Factors</p>
<p>Supply chain concentration in Asia is a risk.</p>
<p>Item 7. Management's Discussion and Analysis</p>
<p>Net sales increased.</p>
<table>
 <tr><th>Metric</th><th>2024</th><th>2023</th></tr>
 <tr><td>Net sales</td><td>391,035</td><td>383,285</td></tr>
</table>
</body></html>
"""


def _raw() -> RawDocument:
    meta = DocumentMetadata(
        source=SourceType.SEC_EDGAR,
        source_doc_id="acc-1",
        ticker="AAPL",
        company_name="Apple Inc.",
        form_type=FormType.TEN_K,
        fiscal_year=2024,
        fiscal_period="FY",
    )
    return RawDocument(metadata=meta, content=HTML)


def test_splits_items_skipping_table_of_contents():
    doc = parse_html_filing(_raw())
    names = [s.name for s in doc.sections]
    assert any(n.startswith("Item 1A") for n in names)
    risk = next(s for s in doc.sections if s.name.startswith("Item 1A"))
    assert "Supply chain" in risk.text


def test_tables_kept_as_markdown_sections():
    doc = parse_html_filing(_raw())
    tables = [s for s in doc.sections if s.is_table]
    assert len(tables) == 1
    assert "| Net sales | 391,035 | 383,285 |" in tables[0].text
    assert tables[0].name.startswith("Item 7")


def test_chunks_carry_context_header_and_metadata():
    chunks = chunk_document(parse_html_filing(_raw()))
    assert chunks
    assert all(c.text.startswith("[Apple Inc. | 10-K | FY | 2024 |") for c in chunks)
    assert all(c.metadata.ticker == "AAPL" for c in chunks)
    assert len({c.chunk_id for c in chunks}) == len(chunks)
