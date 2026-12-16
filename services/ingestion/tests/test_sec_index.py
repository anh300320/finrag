"""Filings with an index of Items and page numbers instead of Item headings."""

from finrag_core.schemas import (
    DocLayout,
    DocumentMetadata,
    FormType,
    RawDocument,
    SectionStatus,
    SourceType,
)
from ingestion.parsers import parse
from ingestion.parsers.blocks import parse_html
from ingestion.parsers.sec_index import read_page_numbers

LONG = " ".join(["Revenue from aircraft engines and services grew in every region."] * 10)
MDNA = "MANAGEMENT'S DISCUSSION AND ANALYSIS"
NOTE = (
    '<ix:nonNumeric name="us-gaap:DebtDisclosureTextBlock" id="n1">'
    "<div><b>NOTE 1. BORROWINGS</b></div><div>Total borrowings were $20 billion. "
    f"{LONG}</div></ix:nonNumeric>"
)

# Printed pages 1..8; page 9 holds the index in the GE layout.
PAGES = {
    1: "<div><b>FORM 10-Q</b></div><div>Acme Corp</div>",
    2: f"<div>FORWARD-LOOKING STATEMENTS. This report has forward-looking statements. {LONG}</div>",
    3: f"<div><b>{MDNA}</b></div><div>Orders grew 20%. {LONG}</div>",
    4: f"<div>Segment results improved. {LONG}</div>"
    f"<div>MARKET RISK. Our exposure to interest rates is limited. {LONG}</div>",
    5: "<table><tr><td>STATEMENT OF OPERATIONS</td><td>2026</td><td>2025</td></tr>"
    f"<tr><td>Revenue</td><td>100</td><td>90</td></tr></table>{NOTE}",
    6: f"<div>Controls and Procedures</div><div>Our disclosure controls are effective. {LONG}</div>"
    f"<div>Other Information</div><div>No director adopted a trading plan. {LONG}</div>",
    7: f"<div>Exhibits</div><div>Exhibit 31.1 Certification of the CEO. {LONG}</div>",
    8: "<div>SIGNATURES</div><div>Pursuant to the requirements of the Exchange Act.</div>",
}

GE_INDEX = """<table>
<tr><td>FORM 10-Q CROSS REFERENCE INDEX</td><td>Page(s)</td></tr>
<tr><td>Part I &#8211; FINANCIAL INFORMATION</td><td></td></tr>
<tr><td>Item 1.</td><td>Financial Statements</td><td>5</td></tr>
<tr><td>Item 2.</td><td>Management's Discussion and Analysis of Financial Condition and Results
 of Operations</td><td>3-4</td></tr>
<tr><td>Item 3.</td><td>Quantitative and Qualitative Disclosures About Market Risk</td>
 <td>4</td></tr>
<tr><td>Item 4.</td><td>Controls and Procedures</td><td>6</td></tr>
<tr><td>Part II &#8211; OTHER INFORMATION</td><td></td></tr>
<tr><td>Item 1A.</td><td>Risk Factors</td><td>Not applicable</td></tr>
<tr><td>Item 5.</td><td>Other Information</td><td>6</td></tr>
<tr><td>Item 6.</td><td>Exhibits</td><td>7</td></tr>
<tr><td>Signatures</td><td>8</td></tr>
</table>"""

# Fifth Third / U.S. Bancorp: the Item in brackets, start pages only, sub-entries.
BANK_INDEX = """<table>
<tr><td>1) Management's Discussion and Analysis of Financial Condition and Results of
 Operations (Item 2)</td><td>3</td></tr>
<tr><td>a) Overview</td><td>3</td></tr>
<tr><td>b) Market Risk (Item 3)</td><td>4</td></tr>
<tr><td>2) Financial Statements (Item 1)</td><td>5</td></tr>
<tr><td>3) Controls and Procedures (Item 4)</td><td>6</td></tr>
<tr><td>4) Other Information (Item 5)</td><td>6</td></tr>
<tr><td>5) Exhibits (Item 6)</td><td>7</td></tr>
<tr><td>6) Signature</td><td>8</td></tr>
</table>"""

# Entergy: no Item numbers at all, only titles.
TITLE_INDEX = """<table>
<tr><td>Management's Financial Discussion and Analysis</td><td>3</td></tr>
<tr><td>Consolidated Statements of Operations</td><td>5</td></tr>
<tr><td>Controls and Procedures</td><td>6</td></tr>
<tr><td>Other Information</td><td>6</td></tr>
<tr><td>Exhibits</td><td>7</td></tr>
</table>"""


def _filing(index: str = "", index_page: int | None = None, pages: dict = PAGES) -> str:
    out = []
    for n, body in pages.items():
        out.append(body)
        if n == index_page:
            out.append(index)
        out.append(f"<div>Acme Q3 2026 Form 10-Q {n}</div>")
        out.append('<div style="page-break-after:always"></div>')
    if index_page is None and index:
        out.append(index)
    xmlns = 'xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"'
    return f"<html {xmlns}><body>{''.join(out)}</body></html>"


def _parse(html: str):
    meta = DocumentMetadata(
        source=SourceType.SEC_EDGAR,
        source_doc_id="acc-1",
        ticker="ACME",
        form_type=FormType.TEN_Q,
    )
    doc = parse(RawDocument(metadata=meta, content=html.encode(), content_type="text/html"))
    return doc, {s.code: s for s in doc.sections}


def _text(section) -> str:
    return " ".join(b.text for b in section.blocks)


def test_page_numbers_from_running_footers():
    blocks = parse_html(_filing(GE_INDEX).encode()).blocks
    assert read_page_numbers(blocks)
    page = {b.text[:20]: b.page for b in blocks}
    assert page["Orders grew 20%. Rev"] == 3
    assert page["MARKET RISK. Our exp"] == 4
    assert page["Exhibit 31.1 Certifi"] == 7


def test_no_page_breaks_no_page_numbers():
    blocks = parse_html(_filing(GE_INDEX).replace("page-break-after", "x").encode()).blocks
    assert not read_page_numbers(blocks)


def test_index_with_page_ranges():
    doc, s = _parse(_filing(GE_INDEX))
    assert doc.layout == DocLayout.SEC_ITEMS
    assert any("index" in w for w in doc.warnings)
    assert "Orders grew" in _text(s["10Q.P1.2"])
    # Item 3 is page 4 inside MD&A's 3-4: it starts at its own run-in heading
    assert "Segment results improved" in _text(s["10Q.P1.2"])
    assert "MARKET RISK" not in _text(s["10Q.P1.2"])
    assert "MARKET RISK. Our exposure" in _text(s["10Q.P1.3"])
    assert "| Revenue | 100 | 90 |" in _text(s["10Q.P1.1"])
    # two Items on page 6, split at their headings
    assert "disclosure controls are effective" in _text(s["10Q.P1.4"])
    assert "trading plan" not in _text(s["10Q.P1.4"])
    assert "trading plan" in _text(s["10Q.P2.5"])
    assert s["10Q.P2.1A"].status == SectionStatus.NOT_APPLICABLE
    assert s["10Q.P2.1"].status == SectionStatus.MISSING
    notes = [x for x in doc.sections if x.code == "10Q.P1.1.note"]
    assert [n.title for n in notes] == ["NOTE 1. BORROWINGS"]
    everything = " ".join(_text(x) for x in doc.sections)
    assert "Pursuant to the requirements" not in everything  # signatures
    assert "CROSS REFERENCE INDEX" not in everything  # the index itself
    assert "FORWARD-LOOKING" in _text(s["cover"])


def test_index_with_start_pages_and_items_in_brackets():
    doc, s = _parse(_filing(BANK_INDEX, index_page=1))
    assert any("index" in w for w in doc.warnings)
    assert "Orders grew" in _text(s["10Q.P1.2"])
    assert "MARKET RISK. Our exposure" in _text(s["10Q.P1.3"])
    assert "MARKET RISK" not in _text(s["10Q.P1.2"])
    assert "| Revenue | 100 | 90 |" in _text(s["10Q.P1.1"])
    assert "trading plan" in _text(s["10Q.P2.5"])
    assert "Exhibit 31.1" in _text(s["10Q.P2.6"])


def test_top_level_entry_without_item_is_not_inherited():
    index = BANK_INDEX.replace("<tr><td>b) Market Risk (Item 3)</td><td>4</td></tr>", "").replace(
        "<tr><td>2) Financial", "<tr><td>2) Segment Review</td><td>4</td></tr><tr><td>3) Financial"
    )
    assert index.count("<tr>") == BANK_INDEX.count("<tr>")
    pages = {**PAGES, 4: "<div>Segment Review</div><div>Each segment grew. " + LONG + "</div>"}
    doc, s = _parse(_filing(index, index_page=1, pages=pages))
    assert "Each segment grew" not in _text(s["10Q.P1.2"])
    assert "Each segment grew" in _text(s["other"])


def test_index_of_titles_only():
    doc, s = _parse(_filing(TITLE_INDEX, index_page=1))
    assert any("index" in w for w in doc.warnings)
    assert "Orders grew" in _text(s["10Q.P1.2"])
    assert "| Revenue | 100 | 90 |" in _text(s["10Q.P1.1"])
    assert "trading plan" in _text(s["10Q.P2.5"])


def test_table_of_numbers_is_not_an_index():
    numbers = """<table>
<tr><td>Provision for credit losses</td><td>571</td></tr>
<tr><td>Consolidated Statements of Operations</td><td>88</td></tr>
<tr><td>Net income</td><td>255</td></tr>
<tr><td>Other Information</td><td>7</td></tr>
</table>"""
    doc, _ = _parse(_filing(numbers))
    assert not any("index" in w for w in doc.warnings)
    assert doc.layout == DocLayout.UNSTRUCTURED
