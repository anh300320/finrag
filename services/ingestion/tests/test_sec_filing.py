"""SEC filing parser: Items from the form's template, statuses, F-pages, notes."""

from datetime import date

import pytest
from finrag_core.schemas import (
    BlockKind,
    DocLayout,
    DocumentMetadata,
    FormType,
    RawDocument,
    SectionStatus,
    SourceType,
)
from ingestion.chunking import SectionChunker
from ingestion.parsers import parse
from ingestion.parsers.blocks import RawBlock
from ingestion.parsers.sec_filing import _ITEM_RE, _to_blocks

LONG = " ".join(["The Company designs, manufactures and markets smartphones."] * 12)

TEN_K = f"""<?xml version='1.0' encoding='ASCII'?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"><body>
<div style="display:none"><ix:header><ix:hidden>
 <ix:nonNumeric name="dei:DocumentFiscalYearFocus" contextRef="c">2025</ix:nonNumeric>
 <ix:nonNumeric name="dei:DocumentFiscalPeriodFocus" contextRef="c">FY</ix:nonNumeric>
 <ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c"
  >September&#160;27, 2025</ix:nonNumeric>
</ix:hidden></ix:header></div>
<div>Apple Inc. Annual Report on Form 10-K</div>
<table>
 <tr><td>Item 1.</td><td>Business</td><td>1</td></tr>
 <tr><td>Item 1A.</td><td>Risk Factors</td><td>5</td></tr>
 <tr><td>Item 7.</td><td>Management's Discussion and Analysis</td><td>20</td></tr>
 <tr><td>Item 8.</td><td>Financial Statements and Supplementary Data</td><td>30</td></tr>
</table>
<div><span style="font-weight:bold">PART I</span></div>
<table><tr><td><b>ITEM 1.</b></td><td><b>BUSINESS</b></td></tr></table>
<div>{LONG}</div>
<div>3</div>
<div><span style="font-weight:700">Item 1A. Risk Factors</span></div>
<div><b>Supply chain risk</b></div>
<div>The Company depends on outsourcing partners located primarily in Asia. {LONG}</div>
<div>Item 7 of this report discusses these risks in more detail and should be read together.</div>
<div><b>PART II</b></div>
<div>Item 6. [Reserved]</div>
<div>Item 7. Management&#8217;s Discussion and Analysis of Financial Condition and Results of
 Operations</div>
<div><b>Net Sales</b></div>
<div>Net sales increased 2% during 2025 compared to 2024. {LONG}</div>
<table>
 <tr><th>Metric</th><th>2025</th><th>2024</th></tr>
 <tr><td>Net sales</td><td>416,161</td><td>391,035</td></tr>
</table>
<div>Item 8. Financial Statements and Supplementary Data</div>
<div>The financial statements begin on page F-1 of this report.</div>
<div><b>PART III</b></div>
<div>Item 10. Directors, Executive Officers and Corporate Governance</div>
<div>The information required by this Item is incorporated by reference to the 2026 Proxy
 Statement.</div>
<div><b>PART IV</b></div>
<div>Item 15. Exhibits and Financial Statement Schedules</div>
<div>Index to Consolidated Financial Statements: see page F-1. Exhibit 31.1 Certification.</div>
<div><b>SIGNATURES</b></div>
<div>Pursuant to the requirements of the Securities Exchange Act of 1934, signed.</div>
<div><b>REPORT OF INDEPENDENT REGISTERED PUBLIC ACCOUNTING FIRM</b></div>
<div>We have audited the accompanying consolidated balance sheets.</div>
<div><b>CONSOLIDATED BALANCE SHEETS</b></div>
<table>
 <tr><th>(in millions)</th><th>2025</th><th>2024</th></tr>
 <tr><td>Total assets</td><td>359,241</td><td>364,980</td></tr>
</table>
<ix:nonNumeric name="us-gaap:DebtDisclosureTextBlock" contextRef="c" continuedAt="k1">
 <div><b>Note 5 &#8212; Debt</b></div><div>The Company has fixed-rate term debt.</div>
</ix:nonNumeric>
<div>F-12</div>
<ix:continuation id="k1"><div>The term debt matures through 2030.</div></ix:continuation>
</body></html>
"""

STATEMENTS = (
    "<div><b>Item 1. Financial Statements</b></div>\n"
    "<table><tr><th>(in millions)</th><th>Q2</th></tr>"
    "<tr><td>Revenue</td><td>100</td></tr></table>\n"
)

TEN_Q = f"""<html><body>
<div><b>PART I &#8212; FINANCIAL INFORMATION</b></div>
{STATEMENTS}<div><b>Item 2. Management's Discussion and Analysis</b></div>
<div>Revenue grew. {LONG}</div>
<div><b>Item 4. Controls and Procedures</b></div>
<div>Our disclosure controls are effective. {LONG}</div>
<div><b>PART II &#8212; OTHER INFORMATION</b></div>
<div><b>Item 1. Legal Proceedings</b></div>
<div>None.</div>
<div><b>Item 1A. Risk Factors</b></div>
<div>There have been no material changes to our risk factors. {LONG}</div>
<div><b>Item 6. Exhibits</b></div>
<div>Exhibit 31.1 Certification of the Chief Executive Officer. {LONG}</div>
</body></html>
"""


def _raw(content: str, form=FormType.TEN_K, ctype="text/html") -> RawDocument:
    meta = DocumentMetadata(
        source=SourceType.SEC_EDGAR,
        source_doc_id="acc-1",
        ticker="AAPL",
        company_name="Apple Inc.",
        form_type=form,
        fiscal_year=2026,  # wrong calendar guess; the filing's XBRL says FY2025
        fiscal_period="FY",
    )
    return RawDocument(metadata=meta, content=content.encode(), content_type=ctype)


@pytest.fixture(scope="module")
def ten_k():
    doc = parse(_raw(TEN_K))
    return doc, {s.code: s for s in doc.sections}


def _text(section) -> str:
    return " ".join(b.text for b in section.blocks)


def test_10k_follows_template(ten_k):
    doc, s = ten_k
    assert doc.layout == DocLayout.SEC_ITEMS
    assert [c for c in s if c and not c.endswith(".note")][:4] == [
        "cover",
        "10K.1",
        "10K.1A",
        "10K.1B",
    ]
    assert s["10K.1"].name == "Item 1. Business"
    assert s["10K.1"].title == "BUSINESS"  # heading laid out as a table row
    assert "smartphones" in _text(s["10K.1"])
    assert s["10K.1B"].status == SectionStatus.MISSING
    assert "missing" not in " ".join(doc.warnings)  # only optional Items are missing


def test_cross_reference_is_not_a_heading(ten_k):
    _, s = ten_k
    assert "should be read together" in _text(s["10K.1A"])
    assert "Net sales increased" in _text(s["10K.7"])


def test_table_of_contents_and_page_numbers_dropped(ten_k):
    _, s = ten_k
    assert all(b.kind == BlockKind.TEXT for b in s["cover"].blocks)
    assert "Risk Factors" not in _text(s["cover"])
    assert not any(b.text == "3" for b in s["10K.1"].blocks)


def test_subheadings(ten_k):
    _, s = ten_k
    risk = s["10K.1A"].blocks[0]
    assert risk.subheading == "Supply chain risk" and risk.text.startswith("The Company depends")
    table = next(b for b in s["10K.7"].blocks if b.kind == BlockKind.TABLE)
    assert table.subheading == "Net Sales"
    assert "| Net sales | 416,161 | 391,035 |" in table.text


def test_paragraphs_under_one_subheading_form_one_block(ten_k):
    _, s = ten_k
    (risk,) = s["10K.1A"].blocks
    first, second = risk.text.split("\n\n")
    assert first.startswith("The Company depends") and second.startswith("Item 7 of this report")


def test_tables_and_new_subheadings_start_new_blocks():
    raw = [
        RawBlock("text", "Intro one."),
        RawBlock("text", "Intro two."),
        RawBlock("text", "Liquidity", bold=True),
        RawBlock("text", "Cash rose."),
        RawBlock("table", "| a | 1 |"),
        RawBlock("text", "Debt fell."),
        RawBlock("text", "Rates rose."),
    ]
    out = [(b.kind.value, b.subheading, b.text) for b in _to_blocks(raw)]
    assert out == [
        ("text", None, "Intro one.\n\nIntro two."),
        ("text", "Liquidity", "Cash rose."),
        ("table", "Liquidity", "| a | 1 |"),
        ("text", "Liquidity", "Debt fell.\n\nRates rose."),
    ]


def test_statuses(ten_k):
    _, s = ten_k
    assert s["10K.6"].status == SectionStatus.NOT_APPLICABLE
    assert s["10K.10"].status == SectionStatus.BY_REFERENCE
    assert s["10K.1A"].status == SectionStatus.PRESENT


def test_f_pages_moved_under_item_8_and_signatures_dropped(ten_k):
    _, s = ten_k
    item8 = s["10K.8"]
    assert item8.status == SectionStatus.PRESENT
    assert "We have audited" in _text(item8)
    assert "| Total assets | 359,241 | 364,980 |" in _text(item8)
    assert "Pursuant to the requirements" not in _text(s["10K.15"])
    assert "Pursuant to the requirements" not in _text(item8)


def test_notes_from_xbrl_text_blocks(ten_k):
    doc, _ = ten_k
    [note] = [x for x in doc.sections if x.code == "10K.8.note"]
    assert note.title == "Note 5 — Debt"
    assert note.name == "Item 8. Financial Statements and Supplementary Data › Note 5 — Debt"
    assert "fixed-rate term debt" in _text(note)
    assert "matures through 2030" in _text(note)  # ix:continuation joins the note
    assert "F-12" not in _text(note)


def test_fiscal_fields_from_xbrl_cover(ten_k):
    doc, _ = ten_k
    m = doc.metadata
    assert (m.fiscal_year, m.fiscal_period, m.period_of_report) == (2025, "FY", date(2025, 9, 27))


def test_10q_parts_disambiguate_repeated_item_numbers():
    doc = parse(_raw(TEN_Q, FormType.TEN_Q))
    s = {x.code: x for x in doc.sections}
    assert "| Revenue | 100 |" in _text(s["10Q.P1.1"])
    assert "Revenue grew" in _text(s["10Q.P1.2"])
    assert s["10Q.P2.1"].name == "Part II, Item 1. Legal Proceedings"
    assert s["10Q.P2.1"].status == SectionStatus.NOT_APPLICABLE
    assert "no material changes" in _text(s["10Q.P2.1A"])
    assert s["10Q.P1.3"].status == SectionStatus.MISSING


def test_10q_statements_after_mdna():
    # Banks print MD&A first and the financial statements after it.
    assert STATEMENTS in TEN_Q
    html = TEN_Q.replace(STATEMENTS, "").replace(
        "<div><b>Item 4. Controls", STATEMENTS + "<div><b>Item 4. Controls"
    )
    s = {x.code: x for x in parse(_raw(html, FormType.TEN_Q)).sections}
    assert "| Revenue | 100 |" in _text(s["10Q.P1.1"])
    assert "Revenue grew" in _text(s["10Q.P1.2"])
    assert "| Revenue |" not in _text(s["10Q.P1.2"])


def test_10q_without_item_1_heading():
    html = TEN_Q.replace("<div><b>Item 1. Financial Statements</b></div>", "")
    assert html != TEN_Q
    s = {x.code: x for x in parse(_raw(html, FormType.TEN_Q)).sections}
    assert s["10Q.P1.1"].status == SectionStatus.PRESENT
    assert "| Revenue | 100 |" in _text(s["10Q.P1.1"])


def test_10q_statements_found_by_title_after_company_name():
    # No "PART I" and no "Item 1" heading; the statements open with their title.
    html = TEN_Q.replace("<div><b>PART I &#8212; FINANCIAL INFORMATION</b></div>", "").replace(
        "<div><b>Item 1. Financial Statements</b></div>",
        "<div>ACME, INC. CONDENSED CONSOLIDATED BALANCE SHEETS (UNAUDITED)</div>",
    )
    assert "PART I &" not in html and "Item 1. Financial" not in html
    doc = parse(_raw("<div>Cover page of the quarterly report.</div>" + html, FormType.TEN_Q))
    s = {x.code: x for x in doc.sections}
    assert s["10Q.P1.1"].status == SectionStatus.PRESENT
    assert "| Revenue | 100 |" in _text(s["10Q.P1.1"])
    assert "Revenue" not in _text(s["cover"])


def test_many_notes_count_toward_the_filing_size():
    # Cover share is measured against all the text, every note included.
    notes = "".join(
        f'<ix:nonNumeric name="us-gaap:Note{i}TextBlock" id="n{i}">'
        f"<div><b>Note {i}</b></div><div>{LONG}</div></ix:nonNumeric>"
        for i in range(8)
    )
    cover = f"<div>Forward-looking statements. {LONG} {LONG} {LONG}</div>"
    html = TEN_Q.replace("<body>", "<body>" + cover).replace(
        "<div><b>Item 2.", notes + "<div><b>Item 2."
    )
    doc = parse(_raw(html, FormType.TEN_Q))
    assert not any("cover" in w for w in doc.warnings)
    assert len([s for s in doc.sections if s.code == "10Q.P1.1.note"]) == 8


def test_asset_backed_issuer_is_unstructured():
    words = " ".join(f"w{i}" for i in range(700))
    html = (
        "<html><body><div>Item 1112(b) of Regulation AB. Item 1117 of Regulation AB.</div>"
        f"<div>{words}</div></body></html>"
    )
    doc = parse(_raw(html))
    assert doc.layout == DocLayout.UNSTRUCTURED
    assert [x.name for x in doc.sections] == ["Full Document"]
    bodies = [c.text for c in SectionChunker(max_chars=1000, overlap=100).chunk(doc)]
    assert len(bodies) > 1 and all(len(b) <= 1000 for b in bodies)
    assert "w699" in bodies[-1]


def test_plain_text_filing():
    text = "<DOCUMENT>\n<TYPE>10-Q\n<TEXT>\n" + "\n\n".join(
        [
            "PART I - FINANCIAL INFORMATION",
            "ITEM 1. FINANCIAL STATEMENTS",
            "Balance sheet " + LONG,
            "ITEM 2. MANAGEMENT'S DISCUSSION AND ANALYSIS",
            "Results " + LONG,
            "PART II - OTHER INFORMATION",
            "ITEM 6. EXHIBITS",
            "Exhibit 31 " + LONG,
        ]
    )
    doc = parse(_raw(text, FormType.TEN_Q, ctype="text/plain"))
    s = {x.code: x for x in doc.sections}
    assert doc.layout == DocLayout.SEC_ITEMS
    assert _text(s["10Q.P1.2"]).startswith("Results")


def test_chunks(ten_k):
    doc, _ = ten_k
    chunks = SectionChunker(max_chars=2000, overlap=200).chunk(doc)
    assert len({c.chunk_id for c in chunks}) == len(chunks)
    assert not any(c.item_code in ("10K.6", "10K.10") for c in chunks)  # no content of their own
    risk = next(c for c in chunks if c.item_code == "10K.1A")
    assert (
        risk.context_header
        == "Apple Inc. | 10-K | FY | 2025 | Item 1A. Risk Factors › Supply chain risk"
    )
    assert risk.text.startswith("The Company depends")
    assert risk.embed_text == f"[{risk.context_header}]\n{risk.text}"
    assert risk.section == "Item 1A. Risk Factors"
    assert risk.metadata.fiscal_year == 2025


@pytest.mark.parametrize(
    "text, number, title",
    [
        ("Item 1A. Risk Factors", "1A", "Risk Factors"),
        ("ITEM 1 A RISK FACTORS", "1A", "RISK FACTORS"),
        ("ITEM 1Financial Statements", "1", "Financial Statements"),
        ("ITEM 1 BUSINESS", "1", "BUSINESS"),
        ("Item 10. Directors", "10", "Directors"),
        ("ITEM 9A CONTROLS", "9A", "CONTROLS"),
    ],
)
def test_item_heading_pattern(text, number, title):
    m = _ITEM_RE.match(text)
    assert m is not None
    assert (m.group(1) + (m.group(2) or ""), m.group(3)) == (number, title)


def test_item_heading_pattern_rejects():
    assert _ITEM_RE.match("Item 123") is None
