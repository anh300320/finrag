import io

from finrag_core.schemas import ParsedDocument, RawDocument, Section
from pypdf import PdfReader


def parse_pdf(raw: RawDocument) -> ParsedDocument:
    """Page-level text extraction. For table-heavy PDFs (investor decks),
    consider a layout-aware parser (e.g. docling/unstructured) later."""
    reader = PdfReader(io.BytesIO(raw.content))
    sections = [
        Section(name=f"Page {i + 1}", text=text)
        for i, page in enumerate(reader.pages)
        if (text := (page.extract_text() or "").strip())
    ]
    return ParsedDocument(metadata=raw.metadata, sections=sections)
