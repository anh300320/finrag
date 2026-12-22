"""Chunking.

SectionChunker: no chunk's text is longer than max_chars (CHUNK_MAX_CHARS, via
get_chunker), not counting the context header in front of it. Chunks never
cross a section (Item or note) or subheading boundary, and sections with no
content of their own (not applicable, by reference, pointer) are skipped.

- Prose is packed paragraph by paragraph. A paragraph longer than the maximum
  is broken into sentences, a sentence into words. Each chunk repeats the end
  of the previous one (CHUNK_OVERLAP_CHARS).
- A table is one chunk when it fits. Otherwise it is split by rows, and each
  piece repeats the header row.

Unstructured documents have one section with no subheadings, so they are
chunked the same way, as one long run of prose and tables.

Every chunk carries a context header (Chunk.context_header) naming *whose*
filing and *which* section the text came from. It is kept apart from
Chunk.text and put in front of it only for embedding (Chunk.embed_text).
"""

import re

from finrag_core.config import get_settings
from finrag_core.schemas import (
    BlockKind,
    Chunk,
    ParsedDocument,
    Section,
    SectionStatus,
)

_PARAGRAPH = re.compile(r"\n\s*\n")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def _context_header(doc: ParsedDocument, label: str) -> str:
    m = doc.metadata
    bits = [m.company_name or m.ticker, m.form_type.value, m.fiscal_period, m.fiscal_year]
    return " | ".join(str(b) for b in bits if b) + f" | {label}"


# ---------- prose ----------


def _units(text: str, max_chars: int) -> list[tuple[str, str]]:
    """(separator before it, text) pieces no longer than max_chars: paragraphs,
    or the sentences, words or slices of a paragraph that is too long."""
    out: list[tuple[str, str]] = []
    for para in _PARAGRAPH.split(text):
        para = para.strip()
        if not para:
            continue
        if len(para) <= max_chars:
            out.append(("\n\n", para))
            continue
        sep = "\n\n"
        for sentence in _SENTENCE.split(para):
            if len(sentence) <= max_chars:
                out.append((sep, sentence))
            else:
                for k, word in enumerate(sentence.split()):
                    word_sep = sep if k == 0 else " "
                    for i in range(0, len(word), max_chars):  # a "word" longer than a chunk
                        out.append((word_sep if i == 0 else "", word[i : i + max_chars]))
            sep = " "
    return out


def _tail(text: str, size: int) -> str:
    """The last `size` characters of text, starting at a word boundary."""
    if size <= 0 or not text:
        return ""
    if len(text) <= size:
        return text
    tail = text[-size:]
    if not text[-size - 1].isspace():
        cut = re.search(r"\s", tail)
        tail = tail[cut.end() :] if cut else ""
    return tail.strip()


class SectionChunker:
    """Splits a parsed document into chunks of at most max_chars characters
    (not counting the context header); prose chunks repeat the last `overlap`
    characters of the previous one."""

    def __init__(self, max_chars: int, overlap: int) -> None:
        if max_chars < 1 or not 0 <= overlap < max_chars // 2:
            raise ValueError(
                f"need max_chars > 0 and 0 <= overlap < max_chars / 2 (got {max_chars}, {overlap})"
            )
        self.max_chars = max_chars
        self.overlap = overlap

    def chunk(self, doc: ParsedDocument) -> list[Chunk]:
        """Chunks of the document's present sections, numbered in reading order."""
        chunks: list[Chunk] = []
        doc_id = doc.metadata.source_doc_id
        for section in doc.sections:
            if section.status != SectionStatus.PRESENT:
                continue
            for label, is_table, piece in self._pieces(section):
                idx = len(chunks)
                chunks.append(
                    Chunk(
                        chunk_id=f"{doc_id}:{idx}",
                        text=piece,
                        context_header=_context_header(doc, label),
                        section=section.name,
                        chunk_index=idx,
                        is_table=is_table,
                        item_code=section.code,
                        metadata=doc.metadata,
                    )
                )
        return chunks

    def _split_text(self, text: str) -> list[str]:
        """Pack prose into chunks of at most max_chars, each starting with the
        last `overlap` characters of the previous chunk (when they fit)."""
        chunks: list[str] = []
        buf = ""
        for sep, unit in _units(text, self.max_chars):
            if not buf:
                buf = unit
            elif len(buf) + len(sep) + len(unit) <= self.max_chars:
                buf += sep + unit
            else:
                chunks.append(buf)
                tail = _tail(buf, self.overlap)
                joined = tail + (sep or " ") + unit if tail else unit
                buf = joined if len(joined) <= self.max_chars else unit
        if buf:
            chunks.append(buf)
        return chunks

    def _split_table(self, text: str) -> list[str]:
        """A markdown table as one chunk, or split by rows with the header repeated."""
        if len(text) <= self.max_chars:
            return [text]
        lines = text.split("\n")
        has_header = len(lines) > 1 and re.fullmatch(r"\|( --- \|)+", lines[1]) is not None
        header = "\n".join(lines[:2]) if has_header else ""
        if len(header) > self.max_chars // 2:  # too wide to repeat on every piece
            header = ""
        rows = lines[2:] if header else lines
        room = self.max_chars - (len(header) + 1 if header else 0)

        pieces: list[str] = []
        buf: list[str] = []
        size = 0
        for row in rows:
            for part in (row[i : i + room] for i in range(0, len(row), room)):
                if buf and size + 1 + len(part) > room:
                    pieces.append("\n".join(buf))
                    buf, size = [], 0
                size += len(part) + (1 if buf else 0)
                buf.append(part)
        if buf:
            pieces.append("\n".join(buf))
        return [f"{header}\n{p}" if header else p for p in pieces]

    def _pieces(self, section: Section) -> list[tuple[str, bool, str]]:
        """(label, is_table, text) for each chunk of one section."""
        out = []
        for block in section.blocks:
            sub, text = block.subheading, block.text
            label = f"{section.name} › {sub}" if sub else section.name
            if block.kind == BlockKind.TABLE:
                out += [(label, True, p) for p in self._split_table(text)]
            else:
                out += [(label, False, p) for p in self._split_text(text)]
        return out


def get_chunker() -> SectionChunker:
    """The chunker configured by CHUNK_MAX_CHARS and CHUNK_OVERLAP_CHARS."""
    s = get_settings()
    return SectionChunker(max_chars=s.chunk_max_chars, overlap=s.chunk_overlap_chars)
