from finrag_core.schemas import ParsedDocument, RawDocument

from ingestion.parsers.html_filing import parse_html_filing
from ingestion.parsers.pdf import parse_pdf


def parse(raw: RawDocument) -> ParsedDocument:
    if raw.content_type == "application/pdf":
        return parse_pdf(raw)
    return parse_html_filing(raw)


__all__ = ["parse", "parse_html_filing", "parse_pdf"]
