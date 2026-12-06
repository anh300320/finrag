"""Section-aware chunking: never crosses an Item boundary, keeps tables whole
(up to a hard cap), and prefixes each chunk with a context header so the
embedding knows *whose* 10-K and *which* section the text came from."""

import re

from finrag_core.schemas import Chunk, ParsedDocument

MAX_CHARS = 2000
OVERLAP_CHARS = 200
MAX_TABLE_CHARS = 6000


def _context_header(doc: ParsedDocument, section: str) -> str:
    m = doc.metadata
    bits = [m.company_name or m.ticker, m.form_type.value, m.fiscal_period, m.fiscal_year]
    return " | ".join(str(b) for b in bits if b) + f" | {section}"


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


def chunk_document(doc: ParsedDocument) -> list[Chunk]:
    chunks: list[Chunk] = []
    doc_id = doc.metadata.source_doc_id
    for section in doc.sections:
        header = _context_header(doc, section.name)
        if section.is_table:
            pieces = [section.text[:MAX_TABLE_CHARS]]
        else:
            pieces = _split_text(section.text, MAX_CHARS, OVERLAP_CHARS)
        for piece in pieces:
            idx = len(chunks)
            chunks.append(
                Chunk(
                    chunk_id=f"{doc_id}:{idx}",
                    text=f"[{header}]\n{piece}",
                    section=section.name,
                    chunk_index=idx,
                    is_table=section.is_table,
                    metadata=doc.metadata,
                )
            )
    return chunks
