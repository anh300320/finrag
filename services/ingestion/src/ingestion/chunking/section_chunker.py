"""Chunking.

Structured filings (DocLayout.SEC_ITEMS): never crosses a section (Item or
note) or subheading boundary, keeps tables whole (up to a hard cap), and skips
sections with no content of their own (not applicable, by reference, pointer).

Unstructured documents: fixed windows of WORDS_PER_CHUNK words, overlapping
by OVERLAP_WORDS.

Every chunk starts with a context header so the embedding knows *whose*
filing and *which* section the text came from.
"""

import re

from finrag_core.schemas import (
    Block,
    BlockKind,
    Chunk,
    DocLayout,
    ParsedDocument,
    Section,
    SectionStatus,
)

MAX_CHARS = 2000
OVERLAP_CHARS = 200
MAX_TABLE_CHARS = 6000
WORDS_PER_CHUNK = 300
OVERLAP_WORDS = 50


def _context_header(doc: ParsedDocument, label: str) -> str:
    m = doc.metadata
    bits = [m.company_name or m.ticker, m.form_type.value, m.fiscal_period, m.fiscal_year]
    return " | ".join(str(b) for b in bits if b) + f" | {label}"


def _split_text(text: str, max_chars: int, overlap: int) -> list[str]:
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    buf = ""
    for p in paras:
        if len(p) > max_chars:  # very long paragraph: hard-split on sentences
            sentences = re.split(r"(?<=[.!?])\s+", p)
        else:
            sentences = [p]
        for s in sentences:
            if buf and len(buf) + len(s) + 2 > max_chars:
                chunks.append(buf)
                buf = buf[-overlap:] + "\n\n" + s if overlap else s
            else:
                buf = f"{buf}\n\n{s}" if buf else s
    if buf:
        chunks.append(buf)
    return chunks


def split_words(text: str, size: int = WORDS_PER_CHUNK, overlap: int = OVERLAP_WORDS) -> list[str]:
    words = text.split()
    step = size - overlap
    return [" ".join(words[i : i + size]) for i in range(0, max(len(words) - overlap, 1), step)]


def _runs(blocks: list[Block]) -> list[tuple[str | None, bool, str]]:
    """Group consecutive text blocks under the same subheading; tables stand alone."""
    out: list[tuple[str | None, bool, str]] = []
    for b in blocks:
        is_table = b.kind == BlockKind.TABLE
        if out and not is_table and not out[-1][1] and out[-1][0] == b.subheading:
            out[-1] = (b.subheading, False, out[-1][2] + "\n\n" + b.text)
        else:
            out.append((b.subheading, is_table, b.text))
    return out


def _pieces(doc: ParsedDocument, section: Section) -> list[tuple[str, bool, str]]:
    """(label, is_table, text) for each chunk of one section."""
    if doc.layout == DocLayout.UNSTRUCTURED:
        text = "\n\n".join(b.text for b in section.blocks)
        return [(section.name, False, piece) for piece in split_words(text) if piece]
    out = []
    for sub, is_table, text in _runs(section.blocks):
        label = f"{section.name} › {sub}" if sub else section.name
        if is_table:
            out.append((label, True, text[:MAX_TABLE_CHARS]))
        else:
            out += [(label, False, p) for p in _split_text(text, MAX_CHARS, OVERLAP_CHARS)]
    return out


def chunk_document(doc: ParsedDocument) -> list[Chunk]:
    chunks: list[Chunk] = []
    doc_id = doc.metadata.source_doc_id
    for section in doc.sections:
        if section.status != SectionStatus.PRESENT:
            continue
        for label, is_table, piece in _pieces(doc, section):
            idx = len(chunks)
            chunks.append(
                Chunk(
                    chunk_id=f"{doc_id}:{idx}",
                    text=f"[{_context_header(doc, label)}]\n{piece}",
                    section=section.name,
                    chunk_index=idx,
                    is_table=is_table,
                    item_code=section.code,
                    metadata=doc.metadata,
                )
            )
    return chunks
