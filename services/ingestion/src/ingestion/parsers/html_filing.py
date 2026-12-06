"""Parse SEC HTML filings into Item-level sections, keeping tables intact."""

import re

from bs4 import BeautifulSoup
from finrag_core.schemas import ParsedDocument, RawDocument, Section

from ingestion.parsers.tables import table_to_markdown

# "Item 1A. Risk Factors", "ITEM 7 - MANAGEMENT'S DISCUSSION..."
_ITEM_RE = re.compile(
    r"^\s*item\s+(\d{1,2}[A-C]?)\s*[.:\-–—]?\s*(.{0,120})$",
    re.IGNORECASE | re.MULTILINE,
)
TABLE_MARKER = "␞TABLE␞"  # sentinel lines wrapping tables in flattened text


def html_to_text(html: bytes | str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    # Inline XBRL hidden header
    for tag in soup.find_all(["ix:header"]):
        tag.decompose()
    for table in soup.find_all("table"):
        md = table_to_markdown(table)
        table.replace_with(f"\n{TABLE_MARKER}\n{md}\n{TABLE_MARKER}\n" if md else "\n")
    text = soup.get_text("\n")
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def split_items(text: str) -> list[tuple[str, str]]:
    """Split into (item_heading, body). The table of contents repeats every
    heading, so keep the LAST occurrence of each item (the real section)."""
    matches = list(_ITEM_RE.finditer(text))
    if not matches:
        return [("Full Document", text)]
    last_by_item: dict[str, re.Match] = {}
    for m in matches:
        last_by_item[m.group(1).upper()] = m
    ordered = sorted(last_by_item.values(), key=lambda m: m.start())

    sections = []
    preamble = text[: ordered[0].start()].strip()
    if preamble:
        sections.append(("Cover", preamble))
    for i, m in enumerate(ordered):
        end = ordered[i + 1].start() if i + 1 < len(ordered) else len(text)
        heading = f"Item {m.group(1).upper()}. {m.group(2).strip()}".strip(" .")
        sections.append((heading, text[m.end() : end].strip()))
    return [(h, b) for h, b in sections if b]


def _split_tables(heading: str, body: str) -> list[Section]:
    out: list[Section] = []
    parts = body.split(TABLE_MARKER)
    for idx, part in enumerate(parts):
        part = part.strip()
        if part:
            out.append(Section(name=heading, text=part, is_table=idx % 2 == 1))
    return out


def parse_html_filing(raw: RawDocument) -> ParsedDocument:
    text = html_to_text(raw.content)
    sections: list[Section] = []
    for heading, body in split_items(text):
        sections.extend(_split_tables(heading, body))
    return ParsedDocument(metadata=raw.metadata, sections=sections)
